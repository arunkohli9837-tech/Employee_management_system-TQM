"""
User Account Management Service.

Provides administrative user-management operations:
- Account creation with approved roles (Admin, HR Manager, Employee)
- Duplicate username prevention
- Employee entity linkage validation
- Account activation and deactivation
- Mandatory safeguard: Prevention of deactivating the last active Admin
"""

from pathlib import Path
import re
import secrets
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.core import config
from app.core.security import (
    SecurityError,
    hash_password,
    validate_password_complexity,
    validate_username_format,
    verify_password,
)
from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event, report_application_error
from app.services.rbac import (
    PERM_EMPLOYEE_LOGIN_CREATE,
    PERM_EMPLOYEE_PASSWORD_RESET,
    PERM_PASSWORD_CHANGE_SELF,
    PERM_USER_MANAGE,
    PermissionDeniedError,
    enforce_active_user_account,
    enforce_permission,
    has_permission,
)
from app.services.session import SessionManager, UserSession


class UserServiceError(Exception):
    """Base exception for user account service errors."""
    pass


class UserValidationError(ValueError):
    """Raised when user account creation or password reset validation fails."""
    pass


def create_user(
    actor_session: Optional[UserSession],
    username: str,
    password: str,
    role: str,
    employee_id: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Create a new user account with role-based validation.

    Security & Integrity Guarantees:
    1. Actor must be an authenticated Admin with PERM_USER_MANAGE.
    2. Role must be one of: 'Admin', 'HR Manager', 'Employee'.
    3. Username must adhere to format guidelines and be unique.
    4. Password must meet complexity standards.
    5. If employee_id is provided, verifies employee exists and is not already linked.

    Returns:
        Dict[str, Any]: Newly created user dictionary (excluding password_hash).
    """
    enforce_permission(
        actor_session,
        PERM_USER_MANAGE,
        log_denial=True,
        db_path=db_path,
        module="User & Role Management",
        record_id="CREATE_USER",
    )

    try:
        if role not in config.APPROVED_ROLES:
            raise ValueError(
                f"Invalid role '{role}'. Role must be one of {config.APPROVED_ROLES}."
            )

        valid_user, user_err = validate_username_format(username)
        if not valid_user:
            raise ValueError(user_err or "Invalid username format.")

        valid_pwd, pwd_err = validate_password_complexity(password)
        if not valid_pwd:
            raise ValueError(pwd_err or "Password does not meet complexity requirements.")
    except ValueError as val_exc:
        report_application_error(
            actor_session,
            module="User & Role Management",
            action="USER_VALIDATION_FAILED",
            exc=val_exc,
            entity_type="USER",
            record_id=username.strip() if username else "UNKNOWN",
            db_path=db_path,
        )
        raise

    clean_user = username.strip()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT id FROM users WHERE username = ?;", (clean_user,))
            if cursor.fetchone():
                raise ValueError(f"Username '{clean_user}' is already registered.")

            # If employee_id is provided, verify existence and prevent contradictory assignments
            if employee_id is not None:
                cursor.execute("SELECT id FROM employees WHERE id = ?;", (employee_id,))
                if not cursor.fetchone():
                    raise ValueError(f"Target employee ID {employee_id} does not exist.")

                cursor.execute("SELECT id, username FROM users WHERE employee_id = ?;", (employee_id,))
                existing_link = cursor.fetchone()
                if existing_link:
                    raise ValueError(
                        f"Employee ID {employee_id} is already linked to user account '{existing_link['username']}'."
                    )

            pwd_hash = hash_password(password)
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role, employee_id, is_active)
                VALUES (?, ?, ?, ?, 1);
                """,
                (clean_user, pwd_hash, role, employee_id),
            )
            new_id = cursor.lastrowid

            cursor.execute(
                """
                SELECT id, username, role, employee_id, is_active, created_at, updated_at
                FROM users
                WHERE id = ?;
                """,
                (new_id,),
            )
            row = cursor.fetchone()
            cursor.close()

        log_audit_event(
            actor_session,
            action="USER_CREATED",
            entity_type="USER",
            record_id=new_id,
            details=f"Created user '{clean_user}' with role '{role}' (linked employee_id={employee_id})",
            outcome="SUCCESS",
            module="User & Role Management",
            db_path=db_path,
        )
        return dict(row)
    except Exception as exc:
        report_application_error(
            actor_session,
            module="User & Role Management",
            action="USER_CREATE_FAILED",
            exc=exc,
            entity_type="USER",
            record_id=clean_user,
            db_path=db_path,
        )
        raise


def set_user_active_status(
    actor_session: Optional[UserSession],
    target_user_id: int,
    is_active: bool,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Activate or deactivate a user account.

    Reliability & Safety Guarantee:
    - Protects the system by preventing deactivation of the last active Admin account.
    - Requires Admin authorization.

    Returns:
        bool: True if status updated successfully.
    """
    enforce_permission(
        actor_session,
        PERM_USER_MANAGE,
        log_denial=True,
        db_path=db_path,
        module="User & Role Management",
        record_id=str(target_user_id),
    )

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT id, username, role, is_active FROM users WHERE id = ?;",
                (target_user_id,),
            )
            target_user = cursor.fetchone()
            if not target_user:
                raise ValueError(f"User with ID {target_user_id} not found.")

            # Critical Safeguard: Prevent deactivation of the last active Admin
            if not is_active and target_user["role"] == config.ROLE_ADMIN:
                cursor.execute(
                    """
                    SELECT COUNT(*) FROM users
                    WHERE role = ? AND is_active = 1 AND id != ?;
                    """,
                    (config.ROLE_ADMIN, target_user_id),
                )
                remaining_active_admins = cursor.fetchone()[0]
                if remaining_active_admins == 0:
                    raise SecurityError(
                        "Operation rejected: Cannot deactivate the last active Admin account."
                    )

            new_status = 1 if is_active else 0
            cursor.execute(
                """
                UPDATE users
                SET is_active = ?, updated_at = datetime('now', 'localtime')
                WHERE id = ?;
                """,
                (new_status, target_user_id),
            )
            cursor.close()

        act_name = "USER_ACTIVATED" if is_active else "USER_DEACTIVATED"
        log_audit_event(
            actor_session,
            action=act_name,
            entity_type="USER",
            record_id=target_user_id,
            details=f"User '{target_user['username']}' ({'activated' if is_active else 'deactivated'})",
            outcome="SUCCESS",
            module="User & Role Management",
            db_path=db_path,
        )

        # Stale session revocation: if the deactivated account holds the active session, clear it immediately
        if not is_active and SessionManager.get_user_id() == target_user_id:
            SessionManager.clear_session()
            log_audit_event(
                actor_session,
                action="SESSION_REVOKED",
                entity_type="AUTH",
                record_id=target_user_id,
                details=f"Revoked active in-memory session for deactivated user '{target_user['username']}'",
                outcome="SUCCESS",
                module="Authentication",
                severity="WARNING",
                db_path=db_path,
            )

        return True
    except SecurityError as sec_exc:
        log_audit_event(
            actor_session,
            action="LAST_ADMIN_PROTECTED",
            entity_type="USER",
            record_id=target_user_id,
            details=str(sec_exc),
            outcome="DENIED",
            module="User & Role Management",
            severity="WARNING",
            error_category="RBAC",
            db_path=db_path,
        )
        raise
    except Exception as exc:
        report_application_error(
            actor_session,
            module="User & Role Management",
            action="USER_STATUS_FAILED",
            exc=exc,
            entity_type="USER",
            record_id=target_user_id,
            db_path=db_path,
        )
        raise


def toggle_user_status(
    actor_session: Optional[UserSession],
    target_user_id: int,
    is_active: bool = True,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Convenience wrapper for set_user_active_status."""
    return set_user_active_status(
        actor_session=actor_session,
        target_user_id=target_user_id,
        is_active=is_active,
        db_path=db_path,
    )


def update_user(
    actor_session: Optional[UserSession],
    target_user_id: int,
    role: Optional[str] = None,
    employee_id: Optional[int] = None,
    update_employee_link: bool = False,
    is_active: Optional[bool] = None,
    new_password: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Update user account role, linked employee, status, or password (Admin only).
    Preserves existing password hash unless new_password is supplied.
    Prevents deactivating or demoting the last active Admin account.
    """
    enforce_permission(
        actor_session,
        PERM_USER_MANAGE,
        log_denial=True,
        db_path=db_path,
        module="User & Role Management",
        record_id=str(target_user_id),
    )

    if role is not None and role not in config.APPROVED_ROLES:
        raise ValueError(f"Invalid role '{role}'. Role must be one of {config.APPROVED_ROLES}.")

    new_hash: Optional[str] = None
    if new_password is not None and new_password != "":
        valid_pwd, pwd_err = validate_password_complexity(new_password)
        if not valid_pwd:
            raise ValueError(pwd_err or "Password does not meet complexity requirements.")
        new_hash = hash_password(new_password)

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, username, role, employee_id, is_active FROM users WHERE id = ?;",
                (target_user_id,),
            )
            target = cursor.fetchone()
            if not target:
                raise ValueError(f"User with ID {target_user_id} not found.")

            next_role = role if role is not None else target["role"]
            next_active = (1 if is_active else 0) if is_active is not None else target["is_active"]

            # Protect last active Admin against deactivation OR role demotion
            if target["role"] == config.ROLE_ADMIN and (next_active == 0 or next_role != config.ROLE_ADMIN):
                cursor.execute(
                    "SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1 AND id != ?;",
                    (config.ROLE_ADMIN, target_user_id),
                )
                if cursor.fetchone()[0] == 0:
                    raise SecurityError(
                        "Operation rejected: Cannot deactivate or demote the last active Admin account."
                    )

            next_emp_id = employee_id if update_employee_link else target["employee_id"]
            if update_employee_link and next_emp_id is not None:
                cursor.execute("SELECT id FROM employees WHERE id = ?;", (next_emp_id,))
                if not cursor.fetchone():
                    raise ValueError(f"Target employee ID {next_emp_id} does not exist.")
                cursor.execute(
                    "SELECT id, username FROM users WHERE employee_id = ? AND id != ?;",
                    (next_emp_id, target_user_id),
                )
                existing_link = cursor.fetchone()
                if existing_link:
                    raise ValueError(
                        f"Employee ID {next_emp_id} is already linked to user account '{existing_link['username']}'."
                    )

            if new_hash is not None:
                cursor.execute(
                    """
                    UPDATE users
                    SET role = ?, employee_id = ?, is_active = ?, password_hash = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE id = ?;
                    """,
                    (next_role, next_emp_id, next_active, new_hash, target_user_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE users
                    SET role = ?, employee_id = ?, is_active = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE id = ?;
                    """,
                    (next_role, next_emp_id, next_active, target_user_id),
                )
            cursor.close()

        changes = []
        primary_action = "USER_UPDATED"
        if next_role != target["role"]:
            changes.append(f"Role: {target['role']} -> {next_role}")
            primary_action = "ROLE_CHANGED"
        if update_employee_link and next_emp_id != target["employee_id"]:
            changes.append(f"Employee Link: {target['employee_id']} -> {next_emp_id}")
            if primary_action == "USER_UPDATED":
                primary_action = "EMPLOYEE_LINKED"
        if next_active != target["is_active"]:
            changes.append("Activated" if next_active == 1 else "Deactivated")
            if primary_action == "USER_UPDATED":
                primary_action = "USER_ACTIVATED" if next_active == 1 else "USER_DEACTIVATED"
        if new_hash is not None:
            changes.append("Password reset completed")

        summary = "; ".join(changes) if changes else "Account reviewed (no field changes)"
        log_audit_event(
            actor_session,
            action=primary_action,
            entity_type="USER",
            record_id=target_user_id,
            details=f"Updated user '{target['username']}': {summary}",
            outcome="SUCCESS",
            module="User & Role Management",
            db_path=db_path,
        )

        if next_active == 0 and SessionManager.get_user_id() == target_user_id:
            SessionManager.clear_session()
            log_audit_event(
                actor_session,
                action="SESSION_REVOKED",
                entity_type="AUTH",
                record_id=target_user_id,
                details=f"Revoked active in-memory session for deactivated user '{target['username']}'",
                outcome="SUCCESS",
                module="Authentication",
                severity="WARNING",
                db_path=db_path,
            )

        return True
    except SecurityError as sec_exc:
        log_audit_event(
            actor_session,
            action="LAST_ADMIN_PROTECTED",
            entity_type="USER",
            record_id=target_user_id,
            details=str(sec_exc),
            outcome="DENIED",
            module="User & Role Management",
            severity="WARNING",
            error_category="RBAC",
            db_path=db_path,
        )
        raise
    except Exception as exc:
        report_application_error(
            actor_session,
            module="User & Role Management",
            action="USER_UPDATE_FAILED",
            exc=exc,
            entity_type="USER",
            record_id=target_user_id,
            db_path=db_path,
        )
        raise


def list_users(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    List registered user accounts (Admin only).
    Omits sensitive password hashes.
    """
    enforce_permission(actor_session, PERM_USER_MANAGE)

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT u.id, u.username, u.role, u.employee_id,
                   e.employee_code, e.full_name AS employee_name,
                   u.is_active, u.created_at, u.updated_at, u.last_login_at
            FROM users u
            LEFT JOIN employees e ON u.employee_id = e.id
            ORDER BY u.id ASC;
            """
        )
        rows = cursor.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_user_by_id(
    actor_session: Optional[UserSession],
    user_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Fetch a user record by ID.
    Allowed for Admin or the user themselves.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    if actor_session.role != config.ROLE_ADMIN and actor_session.user_id != user_id:
        raise PermissionDeniedError("Unauthorized to view other users' accounts.")

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT u.id, u.username, u.role, u.employee_id,
                   e.employee_code, e.full_name AS employee_name,
                   u.is_active, u.created_at, u.updated_at, u.last_login_at
            FROM users u
            LEFT JOIN employees e ON u.employee_id = e.id
            WHERE u.id = ?;
            """,
            (user_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def change_own_password(
    actor_session: Optional[UserSession],
    current_password: str,
    new_password: str,
    confirm_password: str,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Allow any active authenticated user (Admin, HR Manager, or Employee) to securely
    change their own password using current password verification and PBKDF2-HMAC-SHA256.
    Never exposes password hashes or logs plaintext credentials.
    """
    enforce_permission(
        actor_session,
        PERM_PASSWORD_CHANGE_SELF,
        log_denial=True,
        db_path=db_path,
        module="Authentication",
        record_id="CHANGE_OWN_PASSWORD",
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not current_password:
        raise ValueError("Current password is required.")
    if not new_password or not confirm_password:
        raise ValueError("New password and confirmation are required.")
    if new_password != confirm_password:
        raise ValueError("New password and confirmation do not match.")
    if new_password == current_password:
        raise ValueError("New password must differ from current password.")

    valid_pw, pw_msg = validate_password_complexity(new_password)
    if not valid_pw:
        raise ValueError(pw_msg)

    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, is_active FROM users WHERE id = ?;",
            (actor_session.user_id,),
        ).fetchone()
        if not row:
            raise ValueError("User account does not exist.")
        if int(row["is_active"]) != 1:
            raise PermissionDeniedError("Disabled accounts cannot change passwords.")
        if not verify_password(current_password, row["password_hash"]):
            log_audit_event(
                actor_session,
                action="PASSWORD_CHANGE_FAILED",
                entity_type="AUTH",
                record_id=row["id"],
                details=f"Incorrect current password provided by user '{row['username']}'.",
                outcome="FAILURE",
                module="Authentication",
                severity="WARNING",
                error_category="AUTH",
                db_path=db_path,
            )
            raise ValueError("Current password is incorrect.")
    finally:
        conn.close()

    new_hash = hash_password(new_password)
    with transaction(db_path=db_path) as conn:
        user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users);").fetchall()}
        if "must_change_password" in user_cols:
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (new_hash, actor_session.user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (new_hash, actor_session.user_id),
            )

    if getattr(actor_session, "must_change_password", False) and SessionManager.get_current_session() == actor_session:
        SessionManager.set_current_session(
            UserSession(
                user_id=actor_session.user_id,
                username=actor_session.username,
                role=actor_session.role,
                employee_id=actor_session.employee_id,
                is_authenticated=True,
                login_time=actor_session.login_time,
                must_change_password=False,
            )
        )

    log_audit_event(
        actor_session,
        action="PASSWORD_CHANGED",
        entity_type="AUTH",
        record_id=actor_session.user_id,
        details=f"User '{actor_session.username}' ({actor_session.role}) changed own account password.",
        outcome="SUCCESS",
        module="Authentication",
        db_path=db_path,
    )
    return True


# ---------------------------------------------------------------------------
# HR-Controlled Employee Login Provisioning & Password Reset
# ---------------------------------------------------------------------------

def _generate_temp_password(length: int = 12) -> str:
    """
    Generate a cryptographically secure random temporary password meeting
    application complexity rules without ambiguous characters.
    """
    target_len = max(length, config.PASSWORD_MIN_LENGTH, 10)
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    special = "@#$%!&*?"
    pool = upper + lower + digits + special

    rng = secrets.SystemRandom()
    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(special),
    ]
    chars.extend(secrets.choice(pool) for _ in range(target_len - len(chars)))
    rng.shuffle(chars)
    candidate = "".join(chars)
    ok, _ = validate_password_complexity(candidate)
    if not ok:
        raise UserServiceError("Failed to generate compliant temporary password.")
    return candidate


def _generate_unique_employee_username(
    cursor: sqlite3.Cursor,
    full_name: str,
    employee_code: str,
) -> str:
    """
    Derive a readable, schema-compliant unique username following existing emp_<name> conventions.
    """
    tokens = [re.sub(r"[^a-z0-9]", "", part.lower()) for part in (full_name or "").split()]
    tokens = [t for t in tokens if t]
    first = tokens[0] if tokens else re.sub(r"[^a-z0-9]", "", (employee_code or "user").lower())
    last_init = tokens[-1][0] if len(tokens) > 1 and tokens[-1] else ""
    code_slug = re.sub(r"[^a-z0-9]", "", (employee_code or "").lower())

    candidates: List[str] = []
    if first:
        candidates.append(f"emp_{first}"[:30])
        if last_init:
            candidates.append(f"emp_{first}_{last_init}"[:30])
    if code_slug:
        candidates.append(f"emp_{code_slug}"[:30])
    if first and code_slug:
        candidates.append(f"emp_{first}_{code_slug}"[:30])

    existing_rows = cursor.execute("SELECT LOWER(username) AS uname FROM users;").fetchall()
    existing = {r["uname"] for r in existing_rows if r["uname"]}

    for cand in candidates:
        ok, _ = validate_username_format(cand)
        if ok and cand.lower() not in existing:
            return cand

    base = f"emp_{first or 'user'}"[:24]
    for idx in range(2, 1000):
        cand = f"{base}{idx}"[:30]
        ok, _ = validate_username_format(cand)
        if ok and cand.lower() not in existing:
            return cand
    raise UserServiceError("Unable to generate a unique username for this employee.")


def get_employee_account_statuses(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[int, Dict[str, Any]]:
    """
    Return linked user account status keyed by employee_id for HR/Admin views.
    Never exposes password hashes or plaintext secrets.
    """
    if not (
        has_permission(actor_session, PERM_EMPLOYEE_LOGIN_CREATE)
        or has_permission(actor_session, PERM_USER_MANAGE)
    ):
        raise PermissionDeniedError("Not authorized to view employee login account states.")

    conn = get_connection(db_path)
    try:
        user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users);").fetchall()}
        mcp_expr = (
            "COALESCE(must_change_password, 0) AS must_change_password"
            if "must_change_password" in user_cols
            else "0 AS must_change_password"
        )
        rows = conn.execute(
            f"""
            SELECT id AS user_id, username, role, employee_id, is_active,
                   {mcp_expr}, last_login_at
            FROM users
            WHERE employee_id IS NOT NULL;
            """
        ).fetchall()
        return {
            int(r["employee_id"]): {
                "user_id": int(r["user_id"]),
                "username": r["username"],
                "role": r["role"],
                "employee_id": int(r["employee_id"]),
                "is_active": bool(r["is_active"]),
                "must_change_password": bool(r["must_change_password"]),
                "last_login_at": r["last_login_at"],
            }
            for r in rows
            if r["employee_id"] is not None
        }
    finally:
        conn.close()


def create_employee_login(
    actor_session: Optional[UserSession],
    employee_id: int,
    username: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Allow HR Manager or Admin to create a new Employee-role login linked to an
    unlinked active employee with a CSPRNG temporary password and mandatory
    first-login password change. Never stores or logs plaintext passwords.
    """
    enforce_permission(
        actor_session,
        PERM_EMPLOYEE_LOGIN_CREATE,
        log_denial=True,
        db_path=db_path,
        module="Employee Management",
        record_id=f"EMP:{employee_id}",
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not isinstance(employee_id, int) or employee_id <= 0:
        raise UserValidationError("Valid employee ID is required.")

    conn = get_connection(db_path)
    try:
        emp = conn.execute(
            "SELECT id, employee_code, full_name, employment_status FROM employees WHERE id = ?;",
            (employee_id,),
        ).fetchone()
        if not emp:
            raise UserValidationError(f"Employee ID {employee_id} does not exist.")
        if emp["employment_status"] != "Active":
            raise UserValidationError(
                f"Cannot create login for {emp['full_name']} ({emp['employee_code']}): "
                f"Employment status is '{emp['employment_status']}', expected 'Active'."
            )

        existing = conn.execute(
            "SELECT id, username FROM users WHERE employee_id = ?;",
            (employee_id,),
        ).fetchone()
        if existing:
            raise UserValidationError(
                f"Employee {emp['full_name']} ({emp['employee_code']}) already has login account '{existing['username']}'."
            )

        cursor = conn.cursor()
        if username is not None and username.strip():
            clean_username = username.strip()
            valid_u, u_msg = validate_username_format(clean_username)
            if not valid_u:
                raise UserValidationError(u_msg or "Invalid username format.")
            dup = cursor.execute(
                "SELECT id FROM users WHERE LOWER(username) = LOWER(?);",
                (clean_username,),
            ).fetchone()
            if dup:
                raise UserValidationError(f"Username '{clean_username}' already exists.")
        else:
            clean_username = _generate_unique_employee_username(
                cursor,
                emp["full_name"],
                emp["employee_code"],
            )
    finally:
        conn.close()

    temp_password = _generate_temp_password()
    pw_hash = hash_password(temp_password)

    try:
        with transaction(db_path=db_path) as tx:
            user_cols = {r[1] for r in tx.execute("PRAGMA table_info(users);").fetchall()}
            cur = tx.cursor()
            if "must_change_password" in user_cols:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role, employee_id, is_active, must_change_password)
                    VALUES (?, ?, ?, ?, 1, 1);
                    """,
                    (clean_username, pw_hash, config.ROLE_EMPLOYEE, employee_id),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role, employee_id, is_active)
                    VALUES (?, ?, ?, ?, 1);
                    """,
                    (clean_username, pw_hash, config.ROLE_EMPLOYEE, employee_id),
                )
            new_user_id = cur.lastrowid

        log_audit_event(
            actor_session,
            action="EMPLOYEE_LOGIN_CREATED",
            entity_type="USER",
            record_id=new_user_id,
            details=(
                f"Created Employee login '{clean_username}' for {emp['full_name']} "
                f"({emp['employee_code']}, emp_id={employee_id}) with mandatory first-login password change."
            ),
            outcome="SUCCESS",
            module="Employee Management",
            db_path=db_path,
        )
        return {
            "user_id": int(new_user_id),
            "employee_id": employee_id,
            "employee_code": emp["employee_code"],
            "employee_name": emp["full_name"],
            "username": clean_username,
            "role": config.ROLE_EMPLOYEE,
            "temporary_password": temp_password,
            "must_change_password": True,
        }
    except sqlite3.IntegrityError as exc:
        report_application_error(
            actor_session,
            module="Employee Management",
            action="EMPLOYEE_LOGIN_CREATED",
            exc=exc,
            entity_type="USER",
            record_id=f"EMP:{employee_id}",
            error_category="VALIDATION",
            db_path=db_path,
        )
        raise UserValidationError("Failed to create employee login due to username or linkage conflict.") from exc


def reset_employee_password(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Allow HR Manager or Admin to issue a new CSPRNG temporary password for a linked
    active Employee-role account and force password change on next sign-in.
    Strictly rejects resetting Admin or HR Manager accounts from this workflow.
    """
    enforce_permission(
        actor_session,
        PERM_EMPLOYEE_PASSWORD_RESET,
        log_denial=True,
        db_path=db_path,
        module="Employee Management",
        record_id=f"EMP:{employee_id}",
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not isinstance(employee_id, int) or employee_id <= 0:
        raise UserValidationError("Valid employee ID is required.")

    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT u.id AS user_id, u.username, u.role, u.employee_id, u.is_active,
                   e.employee_code, e.full_name
            FROM users u
            JOIN employees e ON e.id = u.employee_id
            WHERE u.employee_id = ?;
            """,
            (employee_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise UserValidationError("Selected employee does not have a linked login account.")

    if row["role"] != config.ROLE_EMPLOYEE:
        msg = (
            f"Access Denied: Password reset for '{row['role']}' accounts "
            "is not permitted through Employee Login Management."
        )
        log_audit_event(
            actor_session,
            action="PERMISSION_DENIED",
            entity_type="USER",
            record_id=row["user_id"],
            details=msg,
            outcome="DENIED",
            module="Employee Management",
            severity="WARNING",
            error_category="RBAC",
            db_path=db_path,
        )
        raise PermissionDeniedError(msg)

    if int(row["is_active"]) != 1:
        raise UserValidationError(
            f"Login account '{row['username']}' is currently disabled. "
            "Contact an Administrator to reactivate it before resetting the password."
        )

    temp_password = _generate_temp_password()
    pw_hash = hash_password(temp_password)

    with transaction(db_path=db_path) as tx:
        user_cols = {r[1] for r in tx.execute("PRAGMA table_info(users);").fetchall()}
        if "must_change_password" in user_cols:
            tx.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = 1, updated_at = datetime('now', 'localtime')
                WHERE id = ?;
                """,
                (pw_hash, row["user_id"]),
            )
        else:
            tx.execute(
                """
                UPDATE users
                SET password_hash = ?, updated_at = datetime('now', 'localtime')
                WHERE id = ?;
                """,
                (pw_hash, row["user_id"]),
            )

    current = SessionManager.get_current_session()
    if current is not None and current.user_id == row["user_id"]:
        SessionManager.clear_session()

    log_audit_event(
        actor_session,
        action="EMPLOYEE_PASSWORD_RESET",
        entity_type="USER",
        record_id=row["user_id"],
        details=(
            f"Issued temporary password reset for Employee '{row['username']}' "
            f"({row['full_name']}, {row['employee_code']}) with mandatory next-login password change."
        ),
        outcome="SUCCESS",
        module="Employee Management",
        db_path=db_path,
    )
    return {
        "user_id": int(row["user_id"]),
        "employee_id": int(row["employee_id"]),
        "employee_code": row["employee_code"],
        "employee_name": row["full_name"],
        "username": row["username"],
        "role": row["role"],
        "temporary_password": temp_password,
        "must_change_password": True,
    }
