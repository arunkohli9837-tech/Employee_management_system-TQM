"""
Authentication and Initial Administrator Provisioning Service.

Implements:
- First Admin bootstrapping (strictly allowed only when zero user accounts exist)
- Secure credential authentication using PBKDF2-HMAC-SHA256
- Constant-time verification
- Failed attempt rate limiting
- UserSession generation
"""

from datetime import datetime
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import sqlite3

from app.core import config
from app.core.security import (
    hash_password,
    needs_rehash,
    validate_password_complexity,
    validate_username_format,
    verify_password,
)
from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event, report_application_error
from app.services.backup_service import BackupError, create_logout_backup
from app.services.session import SessionManager, UserSession

# In-memory failed login tracking for brute-force mitigation {username: [timestamp, ...]}
_failed_login_attempts: Dict[str, List[float]] = {}


def has_any_users(db_path: Optional[Union[str, Path]] = None) -> bool:
    """Check if any user accounts exist in the database."""
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users;")
        row = cursor.fetchone()
        return bool(row and row[0] > 0)
    finally:
        conn.close()


def _is_rate_limited(username: str) -> bool:
    """Check if a username has exceeded maximum failed attempts within the cooldown window."""
    now = time.time()
    attempts = _failed_login_attempts.get(username, [])
    # Filter attempts within cooldown window
    recent = [t for t in attempts if now - t < config.LOGIN_COOLDOWN_SECONDS]
    _failed_login_attempts[username] = recent
    return len(recent) >= config.MAX_LOGIN_ATTEMPTS


def _record_failed_attempt(username: str) -> None:
    """Record a failed login timestamp for rate limiting."""
    now = time.time()
    if username not in _failed_login_attempts:
        _failed_login_attempts[username] = []
    _failed_login_attempts[username].append(now)


def _clear_failed_attempts(username: str) -> None:
    """Clear failed attempts upon successful login."""
    if username in _failed_login_attempts:
        del _failed_login_attempts[username]


def bootstrap_first_admin(
    username: str,
    password: str,
    db_path: Optional[Union[str, Path]] = None,
) -> Tuple[bool, str]:
    """
    Provision the initial Admin account.

    Strict Security Guarantees:
    1. Operates only if zero accounts exist in the users table.
    2. Runs inside an atomic transaction; race conditions between concurrent requests fail safely.
    3. Requires password complexity validation.
    4. Hashes password using PBKDF2-HMAC-SHA256 with salt (no default/plaintext passwords).

    Returns:
        Tuple[bool, str]: (success, message)
    """
    # Validate format and complexity before opening database
    valid_user, user_err = validate_username_format(username)
    if not valid_user:
        return (False, user_err or "Invalid username format.")

    valid_pwd, pwd_err = validate_password_complexity(password)
    if not valid_pwd:
        return (False, pwd_err or "Password does not meet complexity requirements.")

    clean_user = username.strip()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()

            # Atomic check: guarantee no users exist
            cursor.execute("SELECT COUNT(*) FROM users;")
            count = cursor.fetchone()[0]
            if count > 0:
                return (
                    False,
                    "First Admin bootstrap rejected: One or more user accounts already exist."
                )

            pwd_hash = hash_password(password)
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role, is_active)
                VALUES (?, ?, ?, 1);
                """,
                (clean_user, pwd_hash, config.ROLE_ADMIN),
            )
            cursor.close()

        log_audit_event(
            None,
            action="BOOTSTRAP_ADMIN",
            entity_type="AUTH",
            record_id=clean_user,
            details=f"Initial Administrator account '{clean_user}' provisioned via bootstrap.",
            outcome="SUCCESS",
            module="Authentication",
            actor_role=config.ROLE_ADMIN,
            system_actor=clean_user,
            db_path=db_path,
        )
        return (True, f"First Admin account '{clean_user}' successfully provisioned.")

    except sqlite3.IntegrityError:
        log_audit_event(
            None,
            action="BOOTSTRAP_ADMIN",
            entity_type="AUTH",
            record_id=clean_user,
            details=f"Admin bootstrap rejected: duplicate username '{clean_user}'.",
            outcome="FAILURE",
            module="Authentication",
            severity="WARNING",
            error_category="AUTH",
            system_actor=clean_user,
            db_path=db_path,
        )
        return (False, f"Username '{clean_user}' already exists.")
    except Exception as exc:
        report_application_error(
            None,
            module="Authentication",
            action="BOOTSTRAP_ADMIN",
            exc=exc,
            entity_type="AUTH",
            record_id=clean_user,
            error_category="AUTH",
            db_path=db_path,
        )
        return (False, f"Database error during first admin bootstrap: {exc}")


def authenticate_user(
    username: str,
    password: str,
    db_path: Optional[Union[str, Path]] = None,
) -> Tuple[bool, Optional[UserSession], str]:
    """
    Authenticate a user against stored password hashes.

    Security Guarantees:
    - Input validation.
    - Rate limiting against brute-force attacks.
    - Rejection of disabled accounts.
    - Constant-time password verification via hmac.compare_digest.
    - Updates last_login_at timestamp on success.

    Returns:
        Tuple[bool, Optional[UserSession], str]: (success, user_session, message)
    """
    if not username or not password:
        return (False, None, "Please enter both username and password.")

    clean_user = username.strip()

    # Rate limiting check
    if _is_rate_limited(clean_user):
        log_audit_event(
            None,
            action="LOGIN_BLOCKED",
            entity_type="AUTH",
            record_id=clean_user,
            details=f"Login blocked due to rate limit cooldown for username '{clean_user}'.",
            outcome="DENIED",
            module="Authentication",
            severity="WARNING",
            error_category="AUTH",
            system_actor=clean_user,
            db_path=db_path,
        )
        return (
            False,
            None,
            f"Too many failed login attempts. Please wait {config.LOGIN_COOLDOWN_SECONDS} seconds before retrying.",
        )

    conn = None
    try:
        conn = get_connection(db_path)
        cursor = conn.cursor()
        user_cols = {r[1] for r in cursor.execute("PRAGMA table_info(users);").fetchall()}
        has_mcp = "must_change_password" in user_cols
        mcp_expr = "COALESCE(must_change_password, 0) AS must_change_password" if has_mcp else "0 AS must_change_password"
        cursor.execute(
            f"""
            SELECT id, username, password_hash, role, employee_id, is_active,
                   {mcp_expr}
            FROM users
            WHERE username = ?;
            """,
            (clean_user,),
        )
        user_row = cursor.fetchone()

        if user_row is None:
            # Constant-time dummy check with identical work factor to prevent timing attack enumeration
            dummy_salt = "0" * 32
            dummy_digest = "0" * 64
            dummy_hash = f"pbkdf2_sha256${config.PBKDF2_ITERATIONS}${dummy_salt}${dummy_digest}"
            verify_password(password, dummy_hash)
            _record_failed_attempt(clean_user)
            log_audit_event(
                None,
                action="LOGIN_FAILED",
                entity_type="AUTH",
                record_id=clean_user,
                details=f"Failed login attempt for username '{clean_user}'.",
                outcome="FAILURE",
                module="Authentication",
                severity="WARNING",
                error_category="AUTH",
                system_actor=clean_user or "ANONYMOUS",
                db_path=db_path,
            )
            return (False, None, "Invalid username or password.")

        # Verify password using constant-time comparison
        if not verify_password(password, user_row["password_hash"]):
            _record_failed_attempt(clean_user)
            log_audit_event(
                None,
                action="LOGIN_FAILED",
                entity_type="AUTH",
                record_id=clean_user,
                details=f"Failed login attempt for username '{clean_user}'.",
                outcome="FAILURE",
                module="Authentication",
                severity="WARNING",
                error_category="AUTH",
                system_actor=clean_user,
                db_path=db_path,
            )
            return (False, None, "Invalid username or password.")

        # Check account active status (evaluated only after password verification to prevent enumeration)
        if user_row["is_active"] != 1:
            log_audit_event(
                None,
                action="LOGIN_BLOCKED",
                entity_type="AUTH",
                record_id=clean_user,
                details=f"Rejected login attempt for disabled account '{clean_user}'.",
                outcome="DENIED",
                module="Authentication",
                severity="WARNING",
                error_category="AUTH",
                actor_role=user_row["role"],
                system_actor=clean_user,
                db_path=db_path,
            )
            return (False, None, "Account is disabled. Please contact your system administrator.")

        # Success: reset rate limiting tracker
        _clear_failed_attempts(clean_user)

        # Transparent rehash: upgrade older hashes to current OWASP iteration count
        if needs_rehash(user_row["password_hash"]):
            try:
                upgraded_hash = hash_password(password)
                cursor.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?;",
                    (upgraded_hash, user_row["id"]),
                )
                conn.commit()
            except Exception:
                pass  # Non-fatal; user authentication still completes

        try:
            cursor.execute(
                "UPDATE users SET last_login_at = datetime('now', 'localtime') WHERE id = ?;",
                (user_row["id"],),
            )
            conn.commit()
        except Exception:
            pass  # Non-fatal update failure

        session = UserSession(
            user_id=user_row["id"],
            username=user_row["username"],
            role=user_row["role"],
            employee_id=user_row["employee_id"],
            is_authenticated=True,
            login_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            must_change_password=bool(user_row["must_change_password"]),
        )

        log_audit_event(
            session,
            action="LOGIN",
            entity_type="AUTH",
            record_id=session.user_id,
            details=(
                f"User '{session.username}' ({session.role}) logged in successfully"
                + (" (temporary password change required)." if session.must_change_password else ".")
            ),
            outcome="SUCCESS",
            module="Authentication",
            db_path=db_path,
        )

        return (True, session, "Authentication successful.")

    except Exception as exc:
        report_application_error(
            None,
            module="Authentication",
            action="LOGIN_ERROR",
            exc=exc,
            entity_type="AUTH",
            record_id=clean_user,
            error_category="AUTH",
            db_path=db_path,
        )
        raise
    finally:
        if conn is not None:
            conn.close()


def logout_user(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
    backup_dir: Optional[Union[str, Path]] = None,
    create_backup_on_logout: bool = True,
) -> Dict[str, Any]:
    """
    Automatically create and verify a SQLite backup (when enabled) for authenticated users,
    record the explicit session sign-out audit event, and guarantee in-memory SessionManager clearing.
    Backup failures are safely logged/reported and never trap the user inside an active session.
    """
    result: Dict[str, Any] = {
        "logout_logged": False,
        "backup_attempted": False,
        "backup_succeeded": False,
        "backup_filename": None,
        "backup_filepath": None,
        "backup_error": None,
    }
    try:
        if actor_session is not None and actor_session.is_authenticated:
            if create_backup_on_logout:
                result["backup_attempted"] = True
                try:
                    b_res = create_logout_backup(
                        actor_session,
                        db_path=db_path,
                        target_dir=backup_dir,
                    )
                    result["backup_succeeded"] = bool(b_res.get("success"))
                    result["backup_filename"] = b_res.get("filename")
                    result["backup_filepath"] = b_res.get("filepath")
                except Exception as exc:
                    result["backup_succeeded"] = False
                    result["backup_error"] = str(exc)
                    # _execute_sqlite_backup marks already-logged BackupError failures; report any
                    # failure raised prior to or outside _execute_sqlite_backup cleanly.
                    if not getattr(exc, "_already_logged", False):
                        try:
                            report_application_error(
                                actor_session,
                                module="Backup & Recovery",
                                action="AUTO_LOGOUT_BACKUP",
                                exc=exc,
                                entity_type="BACKUP",
                                record_id="AUTO_LOGOUT",
                                severity="ERROR",
                                error_category="BACKUP_RESTORE",
                                context_note=f"Sign-out backup failed for '{actor_session.username}' ({actor_session.role})",
                                db_path=db_path,
                            )
                        except Exception:
                            pass

            try:
                log_audit_event(
                    actor_session,
                    action="LOGOUT",
                    entity_type="AUTH",
                    record_id=actor_session.user_id,
                    details=f"User '{actor_session.username}' ({actor_session.role}) signed out.",
                    outcome="SUCCESS",
                    module="Authentication",
                    db_path=db_path,
                )
                result["logout_logged"] = True
            except Exception:
                pass
    finally:
        SessionManager.clear_session()
    return result


def complete_first_login_password_change(
    actor_session: Optional[UserSession],
    new_password: str,
    confirm_password: str,
    db_path: Optional[Union[str, Path]] = None,
) -> UserSession:
    """
    Complete mandatory password replacement when signing in with a temporary password
    or HR-reset credential. Clears users.must_change_password and returns an updated
    UserSession without exposing passwords or hashes anywhere in audit logs.
    """
    if actor_session is None or not actor_session.is_authenticated or not actor_session.user_id:
        raise ValueError("An active authenticated session is required to change your password.")

    if not new_password or not confirm_password:
        raise ValueError("New password and confirmation are required.")
    if new_password != confirm_password:
        raise ValueError("New password and confirmation do not match.")

    valid_pw, pw_msg = validate_password_complexity(new_password)
    if not valid_pw:
        raise ValueError(pw_msg or "Password does not meet complexity requirements.")

    conn = get_connection(db_path)
    try:
        user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users);").fetchall()}
        row = conn.execute(
            "SELECT id, username, password_hash, role, employee_id, is_active FROM users WHERE id = ?;",
            (actor_session.user_id,),
        ).fetchone()
        if not row:
            raise ValueError("User account no longer exists.")
        if int(row["is_active"]) != 1:
            raise PermissionError("Account is disabled and cannot update password.")
        if verify_password(new_password, row["password_hash"]):
            raise ValueError("New password must differ from the temporary password.")
    finally:
        conn.close()

    new_hash = hash_password(new_password)
    with transaction(db_path=db_path) as tx:
        if "must_change_password" in user_cols:
            tx.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (new_hash, actor_session.user_id),
            )
        else:
            tx.execute(
                "UPDATE users SET password_hash = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (new_hash, actor_session.user_id),
            )

    updated_session = UserSession(
        user_id=actor_session.user_id,
        username=row["username"],
        role=row["role"],
        employee_id=row["employee_id"],
        is_authenticated=True,
        login_time=actor_session.login_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        must_change_password=False,
    )
    if SessionManager.get_current_session() == actor_session:
        SessionManager.set_current_session(updated_session)

    log_audit_event(
        updated_session,
        action="FIRST_LOGIN_PASSWORD_CHANGED",
        entity_type="AUTH",
        record_id=updated_session.user_id,
        details=f"User '{updated_session.username}' ({updated_session.role}) completed mandatory password change.",
        outcome="SUCCESS",
        module="Authentication",
        db_path=db_path,
    )
    return updated_session
