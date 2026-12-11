"""
Backup & Restore Service for Employee Management System.

Implements Q01 Reliability Feature 1 (Backup & Recovery):
- Live, non-blocking native SQLite backups via sqlite3.Connection.backup()
- Unique timestamped filenames: ems_backup_YYYYMMDD_HHMMSS.db (collision-safe)
- File integrity validation via PRAGMA integrity_check and schema compatibility inspection
- Protected restore workflow with real pre-restore verified safety backup & rollback snapshot
- Role authorization (Admin only with PERM_SYSTEM_BACKUP)
- Centralized audit logging for all backup, verification, and restore events
"""

from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3
from typing import Any, Dict, List, Optional, Tuple, Union

from app.core import config
from app.database.connection import get_connection
from app.database.schema import CORE_TABLES, get_schema_version, init_database, verify_tables_exist
from app.services.audit_service import log_audit_event, report_application_error
from app.services.rbac import PERM_SYSTEM_BACKUP, enforce_permission
from app.services.session import SessionManager, UserSession


class BackupError(Exception):
    """Base exception for backup failures."""
    pass


class RestoreError(Exception):
    """Base exception for restore failures."""
    pass


def _human_backup_type(raw_type: Optional[str]) -> str:
    """Format raw backup type label cleanly without fabricating missing values."""
    if not raw_type or not str(raw_type).strip():
        return "N/A"
    cleaned = str(raw_type).strip().upper()
    mapping = {
        "MANUAL": "Manual",
        "AUTOMATIC": "Automatic",
        "AUTO_LOGOUT": "Auto (Sign Out)",
        "PRE_RESTORE_SAFETY": "Auto (Pre-Restore Safety)",
        "PRE_DEMO_SEED": "Auto (Pre-Demo Seed)",
        "PRE_PROJECT_TASKS_SEED": "Auto (Pre-Project Tasks)",
        "PRE_V4_MIGRATION": "Auto (Pre-Migration v4)",
        "PRE_V5_MIGRATION": "Auto (Pre-Migration v5)",
        "PRE_NOTES_CLEANUP": "Auto (Pre-Notes Cleanup)",
    }
    return mapping.get(cleaned, cleaned.replace("_", " ").title())


def _human_file_size(size_bytes: Optional[int]) -> str:
    if size_bytes is None or size_bytes < 0:
        return "N/A"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def _meta_path_for(backup_file_path: Path) -> Path:
    return Path(f"{backup_file_path}.meta.json")


def _read_sidecar_meta(backup_file_path: Path) -> Dict[str, Any]:
    meta_path = _meta_path_for(backup_file_path)
    if not meta_path.is_file():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_sidecar_meta(backup_file_path: Path, payload: Dict[str, Any]) -> None:
    try:
        _meta_path_for(backup_file_path).write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


def validate_database_integrity(db_file: Union[str, Path]) -> Tuple[bool, str]:
    """
    Execute SQLite PRAGMA integrity_check on target database file.
    Returns (is_valid, message).
    """
    file_path = Path(db_file)
    if not file_path.is_file():
        return False, f"File '{file_path}' does not exist."
    if file_path.stat().st_size == 0:
        return False, f"File '{file_path}' is empty (0 bytes)."

    conn = None
    try:
        conn = sqlite3.connect(str(file_path), timeout=5.0)
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check;")
        result = cursor.fetchone()
        cursor.close()
        if result and result[0] == "ok":
            return True, "Verified: OK"
        return False, f"Integrity check failed: {result}"
    except sqlite3.Error as exc:
        return False, f"SQLite integrity error: {exc}"
    finally:
        if conn:
            conn.close()


def validate_backup_compatibility(backup_file: Union[str, Path]) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Check schema compatibility and core application structures in a backup file
    before restore or verification without altering the active database.
    """
    file_path = Path(backup_file)
    is_valid, msg = validate_database_integrity(file_path)
    if not is_valid:
        return False, msg, {}

    conn = None
    try:
        conn = sqlite3.connect(str(file_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        schema_ver = get_schema_version(conn)
        if schema_ver is None:
            return False, "Backup database is missing EMS schema_version metadata.", {}
        if schema_ver > config.SCHEMA_VERSION:
            return (
                False,
                f"Incompatible future backup schema version {schema_ver} (supported <= {config.SCHEMA_VERSION}).",
                {"schema_version": schema_ver},
            )

        all_tables_ok, missing = verify_tables_exist(conn)
        if not all_tables_ok:
            return (
                False,
                f"Backup is missing mandatory EMS table(s): {', '.join(missing)}.",
                {"schema_version": schema_ver, "missing_tables": missing},
            )

        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users;")
        user_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1;", (config.ROLE_ADMIN,))
        active_admins = cur.fetchone()[0]
        if user_count > 0 and active_admins == 0:
            cur.close()
            return (
                False,
                "Backup contains zero active Administrator accounts; restoring would lock out administration.",
                {"schema_version": schema_ver, "active_admins": 0},
            )

        cur.execute("SELECT COUNT(*) FROM employees;")
        emp_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM audit_logs;")
        audit_count = cur.fetchone()[0]
        cur.close()

        return (
            True,
            f"Compatible EMS Schema v{schema_ver} ({emp_count} employee(s), {user_count} user(s)).",
            {
                "schema_version": schema_ver,
                "employee_count": emp_count,
                "user_count": user_count,
                "audit_count": audit_count,
                "active_admins": active_admins,
                "core_tables": len(CORE_TABLES),
            },
        )
    except sqlite3.Error as exc:
        return False, f"Backup inspection failed: {exc}", {}
    finally:
        if conn:
            conn.close()


def _unique_backup_path(
    dest_dir: Path,
    prefix: str = "ems_backup_",
    suffix: str = "",
) -> Tuple[str, Path]:
    base_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix_part = f"_{suffix}" if suffix else ""
    filename = f"{prefix}{base_ts}{suffix_part}.db"
    candidate = dest_dir / filename
    counter = 1
    while candidate.exists():
        filename = f"{prefix}{base_ts}{suffix_part}_{counter:02d}.db"
        candidate = dest_dir / filename
        counter += 1
    return filename, candidate


def _execute_sqlite_backup(
    actor_session: Optional[UserSession],
    source_path: Path,
    dest_dir: Path,
    backup_filename: str,
    backup_file_path: Path,
    backup_type: str,
    *,
    audit_action: str = "BACKUP",
    context_note: str = "Database backup creation failed",
    log_started: bool = False,
) -> Dict[str, Any]:
    """Execute verified SQLite backup streaming copy, sidecar metadata write, and audit/error logging."""
    src_conn = None
    dst_conn = None
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        if log_started:
            log_audit_event(
                actor_session,
                action="BACKUP_STARTED",
                entity_type="BACKUP",
                record_id=backup_filename,
                details=f"Started {backup_type.lower()} SQLite backup to '{backup_filename}'",
                outcome="SUCCESS",
                module="Backup & Recovery",
                db_path=source_path,
            )

        if not source_path.is_file():
            raise FileNotFoundError(f"Source database '{source_path}' does not exist.")

        src_conn = sqlite3.connect(str(source_path), timeout=config.DB_TIMEOUT_SECONDS)
        dst_conn = sqlite3.connect(str(backup_file_path), timeout=config.DB_TIMEOUT_SECONDS)

        # Non-blocking page-by-page streaming copy
        src_conn.backup(dst_conn, pages=100)
        schema_ver = get_schema_version(dst_conn)
        dst_conn.close()
        src_conn.close()
        dst_conn = None
        src_conn = None

        # Verify integrity of the created backup file
        is_valid, msg = validate_database_integrity(backup_file_path)
        if not is_valid:
            if backup_file_path.exists():
                backup_file_path.unlink()
            meta_file = _meta_path_for(backup_file_path)
            if meta_file.exists():
                meta_file.unlink()
            fail_action = "BACKUP_INTEGRITY_FAILED" if audit_action == "BACKUP" else audit_action
            log_audit_event(
                actor_session,
                action=fail_action,
                entity_type="BACKUP",
                record_id=backup_filename,
                details=f"{backup_type} backup failed integrity verification: {msg}",
                outcome="FAILURE",
                module="Backup & Recovery",
                severity="CRITICAL",
                error_category="BACKUP_RESTORE",
                db_path=source_path,
            )
            err = BackupError(f"Backup failed integrity verification: {msg}")
            setattr(err, "_already_logged", True)
            raise err

        file_size_bytes = backup_file_path.stat().st_size
        now_dt = datetime.now()
        created_iso = now_dt.isoformat()

        meta_payload = {
            "filename": backup_filename,
            "backup_type": backup_type,
            "created_at": created_iso,
            "size_bytes": file_size_bytes,
            "integrity": "OK",
            "schema_version": schema_ver,
            "created_by": actor_session.username if actor_session else "System",
            "created_by_role": actor_session.role if actor_session else "System",
        }
        _write_sidecar_meta(backup_file_path, meta_payload)

        actor_desc = (
            f" by '{actor_session.username}' ({actor_session.role})"
            if actor_session is not None
            else ""
        )
        log_audit_event(
            actor_session,
            action=audit_action,
            entity_type="BACKUP",
            record_id=backup_filename,
            details=f"{backup_type} backup completed{actor_desc} ({file_size_bytes} bytes). Integrity: OK",
            outcome="SUCCESS",
            module="Backup & Recovery",
            db_path=source_path,
        )

        return {
            "success": True,
            "filename": backup_filename,
            "filepath": str(backup_file_path),
            "size_bytes": file_size_bytes,
            "created_at": created_iso,
            "created_date": now_dt.strftime("%Y-%m-%d"),
            "created_time": now_dt.strftime("%H:%M:%S"),
            "integrity": "OK",
            "integrity_display": "Verified: OK",
            "type": backup_type,
            "type_display": _human_backup_type(backup_type),
            "schema_version": schema_ver,
        }
    except Exception as exc:
        if dst_conn:
            dst_conn.close()
        if src_conn:
            src_conn.close()
        if backup_file_path.exists() and not isinstance(exc, BackupError):
            try:
                backup_file_path.unlink()
            except Exception:
                pass
        if isinstance(exc, BackupError):
            raise
        report_application_error(
            actor_session,
            module="Backup & Recovery",
            action=audit_action,
            exc=exc,
            entity_type="BACKUP",
            record_id=backup_filename,
            severity="ERROR",
            error_category="BACKUP_RESTORE",
            context_note=context_note,
            db_path=source_path,
        )
        err = BackupError(f"Failed to create database backup: {exc}")
        setattr(err, "_already_logged", True)
        raise err from exc


def create_backup(
    actor_session: Optional[UserSession],
    target_dir: Optional[Union[str, Path]] = None,
    db_path: Optional[Union[str, Path]] = None,
    backup_type: str = "MANUAL",
) -> Dict[str, Any]:
    """
    Perform a safe, live SQLite backup into the configured backup folder.
    Unconditionally requires Admin PERM_SYSTEM_BACKUP so non-Admin users cannot
    invoke administrative backups directly.
    """
    source_path = Path(db_path) if db_path else config.DEFAULT_DB_PATH
    enforce_permission(
        actor_session,
        PERM_SYSTEM_BACKUP,
        log_denial=True,
        db_path=source_path,
        module="Backup & Recovery",
        record_id="CREATE_BACKUP",
    )

    dest_dir = Path(target_dir) if target_dir else config.BACKUP_DIR
    backup_filename, backup_file_path = _unique_backup_path(dest_dir)
    return _execute_sqlite_backup(
        actor_session,
        source_path,
        dest_dir,
        backup_filename,
        backup_file_path,
        backup_type,
        audit_action="BACKUP",
        context_note="Database backup creation failed",
        log_started=(backup_type == "MANUAL"),
    )


def create_logout_backup(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
    target_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Internal trusted automatic backup executed whenever any authenticated user signs out.
    Validates authentication cleanly without granting PERM_SYSTEM_BACKUP manual/restore rights.
    """
    source_path = Path(db_path) if db_path else config.DEFAULT_DB_PATH
    if actor_session is None or not actor_session.is_authenticated:
        report_application_error(
            actor_session,
            module="Backup & Recovery",
            action="AUTO_LOGOUT_BACKUP",
            exc="Unauthenticated caller attempted automatic sign-out backup.",
            entity_type="BACKUP",
            record_id="AUTO_LOGOUT",
            severity="WARNING",
            error_category="AUTH",
            db_path=source_path,
        )
        raise BackupError("Authenticated user session required for sign-out backup.")

    dest_dir = Path(target_dir) if target_dir else config.BACKUP_DIR
    uid_tag = f"u{actor_session.user_id}" if actor_session.user_id is not None else "user"
    backup_filename, backup_file_path = _unique_backup_path(
        dest_dir,
        prefix="ems_backup_logout_",
        suffix=uid_tag,
    )
    return _execute_sqlite_backup(
        actor_session,
        source_path,
        dest_dir,
        backup_filename,
        backup_file_path,
        "AUTO_LOGOUT",
        audit_action="AUTO_LOGOUT_BACKUP",
        context_note=f"Automatic sign-out backup failed for '{actor_session.username}' ({actor_session.role})",
        log_started=False,
    )


def _lookup_audit_backup_metadata(db_path: Optional[Union[str, Path]]) -> Dict[str, Dict[str, Any]]:
    """
    Read historical genuine backup metadata recorded in audit_logs for legacy backups
    that predate sidecar .meta.json files. Returns {} cleanly on unavailable DB.
    """
    target_db = Path(db_path) if db_path else config.DEFAULT_DB_PATH
    if not target_db.is_file():
        return {}
    meta_map: Dict[str, Dict[str, Any]] = {}
    conn = None
    try:
        conn = get_connection(db_path=target_db)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT record_id, details, outcome, timestamp
            FROM audit_logs
            WHERE action = 'BACKUP' AND record_id IS NOT NULL
            ORDER BY id DESC;
            """
        )
        for row in cur.fetchall():
            rec_id = row["record_id"]
            if rec_id in meta_map:
                continue
            details = row["details"] or ""
            inferred_type = None
            first_word = details.split(" ", 1)[0].strip() if details else ""
            if first_word and first_word.isupper():
                inferred_type = first_word
            integrity_disp = "Verified: OK" if ("Integrity: OK" in details and row["outcome"] == "SUCCESS") else "Not Verified"
            meta_map[rec_id] = {
                "backup_type": inferred_type,
                "integrity_display": integrity_disp,
                "recorded_at": row["timestamp"],
            }
        cur.close()
        return meta_map
    except Exception:
        return {}
    finally:
        if conn:
            conn.close()


def list_backups(
    actor_session: Optional[UserSession],
    backup_dir: Optional[Union[str, Path]] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    List available database backups with genuine metadata from filesystem,
    sidecar metadata, and historical SQLite audit logs (never fabricated).
    """
    enforce_permission(
        actor_session,
        PERM_SYSTEM_BACKUP,
        log_denial=True,
        db_path=db_path,
        module="Backup & Recovery",
        record_id="LIST_BACKUPS",
    )

    dir_path = Path(backup_dir) if backup_dir else config.BACKUP_DIR
    if not dir_path.is_dir():
        return []

    audit_meta = _lookup_audit_backup_metadata(db_path)
    backups: List[Dict[str, Any]] = []

    for f in dir_path.glob("ems_backup_*.db"):
        if not f.is_file():
            continue
        stat = f.stat()
        mtime_dt = datetime.fromtimestamp(stat.st_mtime)
        sidecar = _read_sidecar_meta(f)
        hist = audit_meta.get(f.name, {})

        raw_type = sidecar.get("backup_type") or hist.get("backup_type")
        if sidecar.get("integrity") == "OK":
            integrity_disp = "Verified: OK"
        elif sidecar.get("integrity"):
            integrity_disp = str(sidecar.get("integrity"))
        elif hist.get("integrity_display"):
            integrity_disp = hist["integrity_display"]
        else:
            integrity_disp = "Not Verified"

        created_ts = sidecar.get("created_at") or mtime_dt.isoformat()
        try:
            parsed_dt = datetime.fromisoformat(created_ts)
        except ValueError:
            parsed_dt = mtime_dt

        backups.append(
            {
                "filename": f.name,
                "filepath": str(f),
                "size_bytes": stat.st_size,
                "size_display": _human_file_size(stat.st_size),
                "created_at": created_ts,
                "created_date": parsed_dt.strftime("%Y-%m-%d"),
                "created_time": parsed_dt.strftime("%H:%M:%S"),
                "backup_type": raw_type or "N/A",
                "backup_type_display": _human_backup_type(raw_type),
                "integrity": sidecar.get("integrity") or ("OK" if integrity_disp == "Verified: OK" else "Unknown"),
                "integrity_display": integrity_disp,
                "schema_version": sidecar.get("schema_version"),
            }
        )

    backups.sort(key=lambda x: x["created_at"], reverse=True)
    return backups


def verify_backup_file(
    actor_session: Optional[UserSession],
    backup_file_path: Union[str, Path],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Run explicit PRAGMA integrity_check & EMS compatibility verification on a backup."""
    source_db = Path(db_path) if db_path else config.DEFAULT_DB_PATH
    enforce_permission(
        actor_session,
        PERM_SYSTEM_BACKUP,
        log_denial=True,
        db_path=source_db,
        module="Backup & Recovery",
        record_id=Path(backup_file_path).name,
    )

    b_path = Path(backup_file_path)
    ok, msg, details = validate_backup_compatibility(b_path)
    if not ok:
        log_audit_event(
            actor_session,
            action="BACKUP_INTEGRITY_FAILED",
            entity_type="BACKUP",
            record_id=b_path.name,
            details=f"Verification failed for '{b_path.name}': {msg}",
            outcome="FAILURE",
            module="Backup & Recovery",
            severity="WARNING",
            error_category="BACKUP_RESTORE",
            db_path=source_db,
        )
        return {"valid": False, "message": msg, "filename": b_path.name, **details}

    existing_meta = _read_sidecar_meta(b_path)
    existing_meta.update(
        {
            "filename": b_path.name,
            "integrity": "OK",
            "schema_version": details.get("schema_version"),
            "last_verified_at": datetime.now().isoformat(),
        }
    )
    _write_sidecar_meta(b_path, existing_meta)

    log_audit_event(
        actor_session,
        action="BACKUP_VERIFIED",
        entity_type="BACKUP",
        record_id=b_path.name,
        details=f"Verified backup integrity & schema for '{b_path.name}': {msg}",
        outcome="SUCCESS",
        module="Backup & Recovery",
        db_path=source_db,
    )
    return {"valid": True, "message": msg, "filename": b_path.name, **details}


def inspect_backup_details(
    actor_session: Optional[UserSession],
    backup_file_path: Union[str, Path],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Retrieve complete non-sensitive inspection details for a selected backup snapshot."""
    enforce_permission(
        actor_session,
        PERM_SYSTEM_BACKUP,
        log_denial=True,
        db_path=db_path,
        module="Backup & Recovery",
        record_id=Path(backup_file_path).name,
    )

    b_path = Path(backup_file_path)
    if not b_path.is_file():
        raise BackupError(f"Backup file '{b_path}' does not exist.")

    stat = b_path.stat()
    mtime_dt = datetime.fromtimestamp(stat.st_mtime)
    sidecar = _read_sidecar_meta(b_path)
    audit_meta = _lookup_audit_backup_metadata(db_path).get(b_path.name, {})

    ok, msg, details = validate_backup_compatibility(b_path)
    raw_type = sidecar.get("backup_type") or audit_meta.get("backup_type")

    return {
        "filename": b_path.name,
        "filepath": str(b_path),
        "size_bytes": stat.st_size,
        "size_display": _human_file_size(stat.st_size),
        "created_date": mtime_dt.strftime("%Y-%m-%d"),
        "created_time": mtime_dt.strftime("%H:%M:%S"),
        "backup_type": _human_backup_type(raw_type),
        "integrity_valid": ok,
        "integrity_message": "Verified: OK" if ok else msg,
        "schema_version": details.get("schema_version") or sidecar.get("schema_version") or "N/A",
        "employee_count": details.get("employee_count", "N/A"),
        "user_count": details.get("user_count", "N/A"),
        "audit_count": details.get("audit_count", "N/A"),
        "created_by": sidecar.get("created_by") or "N/A",
    }


def _session_still_valid_after_restore(
    actor_session: Optional[UserSession],
    target_db: Path,
) -> bool:
    """Revalidate the currently authenticated user against the restored users table."""
    if actor_session is None or not actor_session.username:
        return True
    conn = None
    try:
        conn = get_connection(db_path=target_db)
        cur = conn.cursor()
        cur.execute(
            "SELECT id, role, is_active FROM users WHERE username = ?;",
            (actor_session.username,),
        )
        row = cur.fetchone()
        cur.close()
        if not row:
            return False
        if row["is_active"] != 1 or row["role"] != config.ROLE_ADMIN:
            return False
        return True
    except Exception:
        return False
    finally:
        if conn:
            conn.close()


def restore_backup_detailed(
    actor_session: Optional[UserSession],
    backup_file_path: Union[str, Path],
    target_db_path: Optional[Union[str, Path]] = None,
    backup_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Restore database from an existing verified backup file with comprehensive safeguards:
    1. Admin authorization enforcement
    2. File existence, PRAGMA integrity_check, schema/application compatibility validation
    3. Verified persistent pre-restore safety backup + fast rollback snapshot
    4. Safe atomic replacement, integrity re-check, compatible schema initialization
    5. Stale session verification & centralized audit logging
    """
    backup_src = Path(backup_file_path)
    target_dest = Path(target_db_path) if target_db_path else config.DEFAULT_DB_PATH
    safety_dir = Path(backup_dir) if backup_dir else (
        backup_src.parent if backup_src.parent.is_dir() else config.BACKUP_DIR
    )

    enforce_permission(
        actor_session,
        PERM_SYSTEM_BACKUP,
        log_denial=True,
        db_path=target_dest,
        module="Backup & Recovery",
        record_id=backup_src.name,
    )

    if not backup_src.is_file():
        err_msg = f"Selected backup file '{backup_src}' does not exist."
        log_audit_event(
            actor_session,
            action="RESTORE",
            entity_type="RESTORE",
            record_id=backup_src.name,
            details=err_msg,
            outcome="FAILURE",
            module="Backup & Recovery",
            severity="ERROR",
            error_category="BACKUP_RESTORE",
            db_path=target_dest,
        )
        raise RestoreError(err_msg)

    is_compat, compat_msg, _details = validate_backup_compatibility(backup_src)
    if not is_compat:
        log_audit_event(
            actor_session,
            action="RESTORE",
            entity_type="RESTORE",
            record_id=backup_src.name,
            details=f"Restore rejected before write: {compat_msg}",
            outcome="FAILURE",
            module="Backup & Recovery",
            severity="CRITICAL",
            error_category="BACKUP_RESTORE",
            db_path=target_dest,
        )
        raise RestoreError(f"Selected backup file failed validation: {compat_msg}")

    log_audit_event(
        actor_session,
        action="RESTORE_ATTEMPT",
        entity_type="RESTORE",
        record_id=backup_src.name,
        details=f"Initiated validated restore from '{backup_src.name}' ({compat_msg})",
        outcome="SUCCESS",
        module="Backup & Recovery",
        severity="WARNING",
        db_path=target_dest,
    )

    safety_backup_file: Optional[str] = None
    rollback_snapshot = target_dest.with_suffix(".rollback_snapshot")
    has_existing = target_dest.is_file()

    if has_existing:
        try:
            safety_res = create_backup(
                actor_session,
                target_dir=safety_dir,
                db_path=target_dest,
                backup_type="PRE_RESTORE_SAFETY",
            )
            safety_backup_file = safety_res.get("filepath")
            shutil.copy2(target_dest, rollback_snapshot)
        except Exception as exc:
            report_application_error(
                actor_session,
                module="Backup & Recovery",
                action="RESTORE",
                exc=exc,
                entity_type="RESTORE",
                record_id=backup_src.name,
                severity="CRITICAL",
                error_category="BACKUP_RESTORE",
                context_note="Pre-restore safety backup failed; active database untouched",
                db_path=target_dest,
            )
            raise RestoreError(f"Failed to create pre-restore safety backup: {exc}") from exc

    try:
        shutil.copy2(backup_src, target_dest)

        is_restored_valid, r_msg = validate_database_integrity(target_dest)
        all_ok, missing = verify_tables_exist(target_dest)
        if not is_restored_valid or not all_ok:
            if has_existing and rollback_snapshot.is_file():
                shutil.copy2(rollback_snapshot, target_dest)
            reason = r_msg if not is_restored_valid else f"Missing core tables: {', '.join(missing)}"
            raise RestoreError(f"Restored database failed post-restore validation: {reason}. Reverted safely.")

        # Safely initialize/upgrade older compatible backup schema without dropping user data
        restored_ver = get_schema_version(target_dest) or 0
        if restored_ver < config.SCHEMA_VERSION:
            init_database(target_dest)

        if rollback_snapshot.is_file():
            rollback_snapshot.unlink()

        session_valid = _session_still_valid_after_restore(actor_session, target_dest)
        if not session_valid and SessionManager.get_current_session() is not None:
            if SessionManager.get_current_session().username == (actor_session.username if actor_session else None):
                SessionManager.clear_session()

        log_audit_event(
            actor_session,
            action="RESTORE",
            entity_type="RESTORE",
            record_id=backup_src.name,
            details=(
                f"Restored database from '{backup_src.name}' (Post-check: OK"
                f"{f', SafetyBackup={Path(safety_backup_file).name}' if safety_backup_file else ''})"
            ),
            outcome="SUCCESS",
            module="Backup & Recovery",
            severity="WARNING",
            db_path=target_dest,
        )

        return {
            "success": True,
            "restored_from": backup_src.name,
            "safety_backup_file": safety_backup_file,
            "session_valid": session_valid,
            "schema_version": get_schema_version(target_dest),
        }
    except Exception as exc:
        if has_existing and rollback_snapshot.is_file():
            try:
                shutil.copy2(rollback_snapshot, target_dest)
            except Exception:
                pass
            try:
                rollback_snapshot.unlink()
            except Exception:
                pass
        if isinstance(exc, RestoreError):
            log_audit_event(
                actor_session,
                action="RESTORE",
                entity_type="RESTORE",
                record_id=backup_src.name,
                details=f"Restore operation failed: {exc}",
                outcome="FAILURE",
                module="Backup & Recovery",
                severity="CRITICAL",
                error_category="BACKUP_RESTORE",
                db_path=target_dest,
            )
            raise
        report_application_error(
            actor_session,
            module="Backup & Recovery",
            action="RESTORE",
            exc=exc,
            entity_type="RESTORE",
            record_id=backup_src.name,
            severity="CRITICAL",
            error_category="BACKUP_RESTORE",
            context_note="Restore operation failed and was rolled back",
            db_path=target_dest,
        )
        raise RestoreError(f"Database restore failed: {exc}") from exc


def restore_backup(
    actor_session: Optional[UserSession],
    backup_file_path: Union[str, Path],
    target_db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Backwards-compatible wrapper performing full safe verified restore."""
    res = restore_backup_detailed(
        actor_session=actor_session,
        backup_file_path=backup_file_path,
        target_db_path=target_db_path,
    )
    return bool(res.get("success"))
