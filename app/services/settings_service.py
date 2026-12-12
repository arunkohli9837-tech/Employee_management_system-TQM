"""
Settings & Security Service for Employee Management System.

Implements Module 10:
- Persistent key-value configuration storage in system_settings
- System diagnostic metadata (schema version, database size, table counts)
- Security parameters verification (OWASP work factor, lockouts, RBAC)
- Role-based authorization (Admin only with PERM_SYSTEM_SETTINGS)
"""

from pathlib import Path
from typing import Any, Dict, Optional, Union
import sqlite3

from app.core import config
from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event
from app.services.rbac import PERM_SYSTEM_SETTINGS, PermissionDeniedError, enforce_permission
from app.services.session import UserSession


def get_setting(
    key: str,
    default: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[str]:
    """Retrieve a configuration value from system_settings."""
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM system_settings WHERE key = ?;", (key.strip(),))
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return default
        return row["value"]
    except Exception:
        return default
    finally:
        conn.close()


def set_setting(
    actor_session: Optional[UserSession],
    key: str,
    value: str,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Save or update a configuration value in system_settings. Requires PERM_SYSTEM_SETTINGS."""
    enforce_permission(actor_session, PERM_SYSTEM_SETTINGS)

    k_clean = key.strip()
    v_clean = str(value).strip()

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO system_settings (key, value, updated_at)
            VALUES (?, ?, datetime('now', 'localtime'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
            """,
            (k_clean, v_clean),
        )
        cursor.close()

    log_audit_event(
        actor_session,
        action="UPDATE_SETTING",
        entity_type="SETTING",
        record_id=k_clean,
        details=f"Updated setting '{k_clean}'",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def get_system_diagnostic_info(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Retrieve system diagnostics, database statistics, and security configuration."""
    enforce_permission(actor_session, PERM_SYSTEM_SETTINGS)

    target_path = Path(db_path) if db_path else config.DEFAULT_DB_PATH
    db_size_bytes = target_path.stat().st_size if target_path.is_file() else 0

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()

        cursor.execute("SELECT MAX(version) AS ver FROM schema_version;")
        schema_ver = cursor.fetchone()["ver"]

        cursor.execute("SELECT COUNT(*) AS tbl_cnt FROM sqlite_master WHERE type='table';")
        total_tables = cursor.fetchone()["tbl_cnt"]

        cursor.execute("SELECT COUNT(*) AS total_users, SUM(is_active) AS active_users FROM users;")
        u_row = cursor.fetchone()

        cursor.close()

        return {
            "app_title": config.APP_TITLE,
            "app_version": config.APP_VERSION,
            "academic_subject": config.ACADEMIC_SUBJECT,
            "academic_session": config.ACADEMIC_SESSION,
            "quality_goal": config.QUALITY_GOAL,
            "schema_version": schema_ver,
            "database_file": str(target_path),
            "database_size_bytes": db_size_bytes,
            "database_size_kb": round(db_size_bytes / 1024, 2),
            "total_tables": total_tables,
            "total_users": u_row["total_users"] or 0,
            "active_users": u_row["active_users"] or 0,
            "pbkdf2_iterations": config.PBKDF2_ITERATIONS,
            "max_login_attempts": config.MAX_LOGIN_ATTEMPTS,
            "login_cooldown_seconds": config.LOGIN_COOLDOWN_SECONDS,
        }
    finally:
        conn.close()
