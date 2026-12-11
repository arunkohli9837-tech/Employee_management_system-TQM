"""
Centralized Audit & Application Error Logging Service for Employee Management System.

Implements Q01 Reliability & Security Feature 2:
- Append-only SQLite-backed audit log capturing all application events & security actions
- Automatic classification (Module, Severity, Error Category, Event Source)
- Secret/password/hash redaction before persistence or export
- Non-recursive fallback logging to bounded rotating local log file when SQLite fails
- Multi-criteria filtering (search, date range, user, module, action, outcome, severity) & CSV export
- Protected against non-admin viewing and application-level mutation
"""

import csv
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple, Union

from app.core.error_logger import (
    classify_error,
    read_fallback_diagnostic_entries,
    sanitize_log_text,
    write_fallback_diagnostic_entry,
)
from app.database.connection import get_connection, transaction
from app.services.rbac import PERM_SYSTEM_AUDIT, enforce_permission
from app.services.session import UserSession

_AUDIT_THREAD_STATE = threading.local()

_ENTITY_TO_MODULE: Dict[str, str] = {
    "AUTH": "Authentication",
    "SESSION": "Authentication",
    "EMPLOYEE": "Employee Management",
    "DEPARTMENT": "Department & Designation",
    "DESIGNATION": "Department & Designation",
    "ATTENDANCE": "Attendance",
    "LEAVE": "Leave Management",
    "PAYROLL": "Payroll Management",
    "PERFORMANCE": "Performance",
    "TASK": "Task Management",
    "USER": "User & Role Management",
    "BACKUP": "Backup & Recovery",
    "RESTORE": "Backup & Recovery",
    "REPORT": "Dashboard & Reporting",
    "SETTING": "Backup & Audit Logs",
    "SYSTEM": "Backup & Recovery",
}

VALID_OUTCOMES = ("SUCCESS", "FAILURE", "DENIED")
VALID_SEVERITIES = ("INFO", "WARNING", "ERROR", "CRITICAL")


def _infer_module(entity_type: str, action: str, explicit_module: Optional[str] = None) -> str:
    if explicit_module and explicit_module.strip():
        return explicit_module.strip()
    act = (action or "").upper()
    if any(k in act for k in ("LOGIN", "LOGOUT", "BOOTSTRAP", "SESSION")):
        return "Authentication"
    if any(k in act for k in ("BACKUP", "RESTORE")):
        return "Backup & Recovery"
    if any(k in act for k in ("REPORT_", "CSV_EXPORT")):
        return "Dashboard & Reporting"
    if "PAYSLIP" in act:
        return "Payroll Management"
    return _ENTITY_TO_MODULE.get((entity_type or "").upper(), "System")


def _infer_severity(outcome: str, action: str, explicit_severity: Optional[str] = None) -> str:
    if explicit_severity and explicit_severity in VALID_SEVERITIES:
        return explicit_severity
    act = (action or "").upper()
    if outcome == "DENIED":
        return "WARNING"
    if outcome == "FAILURE":
        if any(k in act for k in ("VALIDATION", "INVALID", "LOGIN_FAILED", "DUPLICATE")):
            return "WARNING"
        if any(k in act for k in ("RESTORE", "MIGRATION", "STARTUP", "CRITICAL")):
            return "CRITICAL"
        return "ERROR"
    return "INFO"


def _resolve_actor_fields(
    actor_session: Optional[UserSession],
    system_actor: Optional[str] = None,
) -> Tuple[Optional[int], str, Optional[str]]:
    if actor_session is not None:
        return (
            actor_session.user_id,
            sanitize_log_text(actor_session.username or "UNKNOWN", max_length=80) or "UNKNOWN",
            actor_session.role,
        )
    if system_actor and system_actor.strip():
        return (None, sanitize_log_text(system_actor.strip(), max_length=80), "System")
    return (None, "ANONYMOUS", None)


def _table_has_v6_audit_columns(cursor: sqlite3.Cursor) -> bool:
    cursor.execute("PRAGMA table_info(audit_logs);")
    cols = {row[1] for row in cursor.fetchall()}
    return {"actor_role", "module", "severity", "error_category", "event_source"}.issubset(cols)


def insert_audit_event_in_cursor(
    cursor: sqlite3.Cursor,
    actor_session: Optional[UserSession],
    action: str,
    entity_type: str,
    record_id: Optional[Union[str, int]] = None,
    details: Optional[str] = None,
    outcome: str = "SUCCESS",
    *,
    module: Optional[str] = None,
    severity: Optional[str] = None,
    error_category: Optional[str] = None,
    actor_role: Optional[str] = None,
    system_actor: Optional[str] = None,
) -> None:
    """
    Insert an audit log record using an active transactional cursor so business
    state changes and audit history commit or roll back atomically together.
    """
    actor_id, username, resolved_role = _resolve_actor_fields(actor_session, system_actor=system_actor)
    role_val = actor_role or resolved_role
    rec_str = sanitize_log_text(str(record_id), max_length=120) if record_id is not None else None
    safe_details = sanitize_log_text(details)

    if actor_id is not None:
        cursor.execute("SELECT id, role FROM users WHERE id = ?;", (actor_id,))
        u_row = cursor.fetchone()
        if not u_row:
            actor_id = None
        elif not role_val:
            role_val = u_row["role"]

    valid_outcome = outcome if outcome in VALID_OUTCOMES else "SUCCESS"
    resolved_module = _infer_module(entity_type, action, explicit_module=module)
    resolved_sev = _infer_severity(valid_outcome, action, explicit_severity=severity)

    if _table_has_v6_audit_columns(cursor):
        cursor.execute(
            """
            INSERT INTO audit_logs (
                actor_user_id, username, actor_role, module, action, entity_type,
                record_id, details, outcome, severity, error_category, event_source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SQLITE');
            """,
            (
                actor_id,
                username,
                role_val,
                resolved_module,
                action,
                entity_type,
                rec_str,
                safe_details,
                valid_outcome,
                resolved_sev,
                error_category,
            ),
        )
    else:
        cursor.execute(
            """
            INSERT INTO audit_logs (actor_user_id, username, action, entity_type, record_id, details, outcome)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (actor_id, username, action, entity_type, rec_str, safe_details, valid_outcome),
        )


def log_audit_event(
    actor_session: Optional[UserSession],
    action: str,
    entity_type: str,
    record_id: Optional[Union[str, int]] = None,
    details: Optional[str] = None,
    outcome: str = "SUCCESS",
    db_path: Optional[Union[str, Path]] = None,
    *,
    module: Optional[str] = None,
    severity: Optional[str] = None,
    error_category: Optional[str] = None,
    actor_role: Optional[str] = None,
    system_actor: Optional[str] = None,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Append an audit log record to SQLite, automatically falling back to a bounded
    local rotating diagnostic log file when SQLite is unavailable or fails.
    Protected by thread-local recursion guard.
    """
    if getattr(_AUDIT_THREAD_STATE, "in_progress", False):
        return False

    _AUDIT_THREAD_STATE.in_progress = True
    try:
        actor_id, username, resolved_role = _resolve_actor_fields(actor_session, system_actor=system_actor)
        role_val = actor_role or resolved_role
        rec_str = sanitize_log_text(str(record_id), max_length=120) if record_id is not None else None
        safe_details = sanitize_log_text(details)
        valid_outcome = outcome if outcome in VALID_OUTCOMES else "SUCCESS"
        resolved_module = _infer_module(entity_type, action, explicit_module=module)
        resolved_sev = _infer_severity(valid_outcome, action, explicit_severity=severity)

        try:
            with transaction(db_path=db_path) as conn:
                cursor = conn.cursor()
                if actor_id is not None:
                    cursor.execute("SELECT id, role FROM users WHERE id = ?;", (actor_id,))
                    u_row = cursor.fetchone()
                    if not u_row:
                        actor_id = None
                    elif not role_val:
                        role_val = u_row["role"]

                if _table_has_v6_audit_columns(cursor):
                    cursor.execute(
                        """
                        INSERT INTO audit_logs (
                            actor_user_id, username, actor_role, module, action, entity_type,
                            record_id, details, outcome, severity, error_category, event_source
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SQLITE');
                        """,
                        (
                            actor_id,
                            username,
                            role_val,
                            resolved_module,
                            action,
                            entity_type,
                            rec_str,
                            safe_details,
                            valid_outcome,
                            resolved_sev,
                            error_category,
                        ),
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO audit_logs (actor_user_id, username, action, entity_type, record_id, details, outcome)
                        VALUES (?, ?, ?, ?, ?, ?, ?);
                        """,
                        (actor_id, username, action, entity_type, rec_str, safe_details, valid_outcome),
                    )
                cursor.close()
            return True
        except Exception as db_exc:
            # Database unavailable or write failed: write sanitized entry to bounded local fallback log cleanly
            fb_details = safe_details
            if db_exc:
                fb_details = f"{safe_details} | SQLiteFallbackReason={sanitize_log_text(str(db_exc), max_length=250)}"
            write_fallback_diagnostic_entry(
                actor_user_id=actor_id,
                username=username,
                actor_role=role_val,
                module=resolved_module,
                action=action,
                entity_type=entity_type,
                record_id=rec_str,
                outcome=valid_outcome,
                severity=resolved_sev,
                error_category=error_category or "DATABASE",
                details=fb_details,
                db_path=db_path,
                fallback_log_path=fallback_log_path,
            )
            return False
    finally:
        _AUDIT_THREAD_STATE.in_progress = False


def report_application_error(
    actor_session: Optional[UserSession],
    module: str,
    action: str,
    exc: Union[Exception, str],
    *,
    entity_type: str = "SYSTEM",
    record_id: Optional[Union[str, int]] = None,
    severity: Optional[str] = None,
    error_category: Optional[str] = None,
    context_note: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Centralized exception reporting hook for service, database, I/O, migration, and GUI errors.
    Classifies severity/category safely, sanitizes credentials, and uses fallback logging if SQLite fails.
    """
    if isinstance(exc, Exception):
        inferred_outcome, inferred_sev, inferred_cat = classify_error(exc)
        err_text = f"{type(exc).__name__}: {exc}"
    else:
        inferred_outcome, inferred_sev, inferred_cat = ("FAILURE", "ERROR", "SYSTEM")
        err_text = str(exc)

    final_sev = severity if severity in VALID_SEVERITIES else inferred_sev
    final_cat = error_category or inferred_cat
    msg = f"{context_note} — {err_text}" if context_note else err_text

    return log_audit_event(
        actor_session,
        action=action,
        entity_type=entity_type,
        record_id=record_id,
        details=msg,
        outcome=inferred_outcome,
        db_path=db_path,
        module=module,
        severity=final_sev,
        error_category=final_cat,
        system_actor="System" if actor_session is None else None,
        fallback_log_path=fallback_log_path,
    )


def _matches_filters(
    row: Dict[str, Any],
    search: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    username: Optional[str],
    module: Optional[str],
    action: Optional[str],
    outcome: Optional[str],
    severity: Optional[str],
    entity_type: Optional[str],
) -> bool:
    ts_date = (row.get("timestamp") or "")[:10]
    if date_from and ts_date and ts_date < date_from:
        return False
    if date_to and ts_date and ts_date > date_to:
        return False
    if username and (row.get("username") or "").lower() != username.lower():
        return False
    if module and (row.get("module") or "").lower() != module.lower():
        return False
    if action and (row.get("action") or "").upper() != action.upper():
        return False
    if outcome and (row.get("outcome") or "").upper() != outcome.upper():
        return False
    if severity and (row.get("severity") or "").upper() != severity.upper():
        return False
    if entity_type and (row.get("entity_type") or "").upper() != entity_type.upper():
        return False
    if search:
        needle = search.strip().lower()
        haystack = " ".join(
            str(row.get(k) or "")
            for k in ("username", "actor_role", "module", "action", "entity_type", "record_id", "details", "error_category", "event_source")
        ).lower()
        if needle not in haystack:
            return False
    return True


def list_audit_logs(
    actor_session: Optional[UserSession],
    limit: int = 300,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    outcome: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
    *,
    search: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    username: Optional[str] = None,
    module: Optional[str] = None,
    severity: Optional[str] = None,
    include_fallback: bool = True,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieve audit log entries in reverse chronological order with combined filtering.
    Requires PERM_SYSTEM_AUDIT (Admin only).
    """
    enforce_permission(actor_session, PERM_SYSTEM_AUDIT)
    capped_limit = max(1, min(int(limit), 2000))

    results: List[Dict[str, Any]] = []
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        has_v6 = _table_has_v6_audit_columns(cursor)
        if has_v6:
            query = (
                "SELECT id, actor_user_id, username, actor_role, module, action, entity_type, "
                "record_id, details, outcome, severity, error_category, event_source, timestamp "
                "FROM audit_logs WHERE 1=1"
            )
        else:
            query = (
                "SELECT id, actor_user_id, username, NULL AS actor_role, 'System' AS module, action, entity_type, "
                "record_id, details, outcome, 'INFO' AS severity, NULL AS error_category, 'SQLITE' AS event_source, timestamp "
                "FROM audit_logs WHERE 1=1"
            )
        params: List[Any] = []

        if entity_type and entity_type.strip():
            query += " AND entity_type = ?"
            params.append(entity_type.strip())
        if action and action.strip():
            query += " AND action = ?"
            params.append(action.strip())
        if outcome and outcome.strip():
            query += " AND outcome = ?"
            params.append(outcome.strip())
        if username and username.strip():
            query += " AND LOWER(username) = LOWER(?)"
            params.append(username.strip())
        if has_v6 and module and module.strip():
            query += " AND module = ?"
            params.append(module.strip())
        if has_v6 and severity and severity.strip():
            query += " AND severity = ?"
            params.append(severity.strip())
        if date_from and date_from.strip():
            query += " AND substr(timestamp, 1, 10) >= ?"
            params.append(date_from.strip())
        if date_to and date_to.strip():
            query += " AND substr(timestamp, 1, 10) <= ?"
            params.append(date_to.strip())
        if search and search.strip():
            like_term = f"%{search.strip()}%"
            if has_v6:
                query += (
                    " AND (LOWER(username) LIKE LOWER(?) OR LOWER(module) LIKE LOWER(?) "
                    "OR LOWER(action) LIKE LOWER(?) OR LOWER(COALESCE(record_id, '')) LIKE LOWER(?) "
                    "OR LOWER(COALESCE(details, '')) LIKE LOWER(?) OR LOWER(COALESCE(error_category, '')) LIKE LOWER(?))"
                )
                params.extend([like_term] * 6)
            else:
                query += (
                    " AND (LOWER(username) LIKE LOWER(?) OR LOWER(action) LIKE LOWER(?) "
                    "OR LOWER(COALESCE(record_id, '')) LIKE LOWER(?) OR LOWER(COALESCE(details, '')) LIKE LOWER(?))"
                )
                params.extend([like_term] * 4)

        query += " ORDER BY timestamp DESC, id DESC LIMIT ?"
        params.append(capped_limit)

        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        for row in rows:
            results.append(
                {
                    "id": row["id"],
                    "actor_user_id": row["actor_user_id"],
                    "username": row["username"],
                    "actor_role": row["actor_role"] or ("System" if row["username"] == "System" else "N/A"),
                    "module": row["module"] or _infer_module(row["entity_type"], row["action"]),
                    "action": row["action"],
                    "entity_type": row["entity_type"],
                    "record_id": row["record_id"],
                    "details": row["details"],
                    "outcome": row["outcome"],
                    "severity": row["severity"] or _infer_severity(row["outcome"], row["action"]),
                    "error_category": row["error_category"],
                    "event_source": row["event_source"] or "SQLITE",
                    "timestamp": row["timestamp"],
                }
            )
    finally:
        conn.close()

    if include_fallback:
        fb_rows = read_fallback_diagnostic_entries(
            db_path=db_path,
            fallback_log_path=fallback_log_path,
            limit=capped_limit,
        )
        for fb in fb_rows:
            if _matches_filters(
                fb,
                search=search.strip() if search else None,
                date_from=date_from.strip() if date_from else None,
                date_to=date_to.strip() if date_to else None,
                username=username.strip() if username else None,
                module=module.strip() if module else None,
                action=action.strip() if action else None,
                outcome=outcome.strip() if outcome else None,
                severity=severity.strip() if severity else None,
                entity_type=entity_type.strip() if entity_type else None,
            ):
                results.append(fb)
        results.sort(key=lambda r: (str(r.get("timestamp") or ""), str(r.get("id") or "")), reverse=True)
        results = results[:capped_limit]

    return results


def count_total_audit_events(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
    *,
    include_fallback: bool = True,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> int:
    """Return total unfiltered audit + fallback event count for accurate UI summaries."""
    enforce_permission(actor_session, PERM_SYSTEM_AUDIT)
    total = 0
    conn = get_connection(db_path=db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM audit_logs;")
        total = int(cur.fetchone()[0] or 0)
        cur.close()
    finally:
        conn.close()
    if include_fallback:
        total += len(
            read_fallback_diagnostic_entries(
                db_path=db_path,
                fallback_log_path=fallback_log_path,
                limit=2000,
            )
        )
    return total


def get_audit_filter_options(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, List[str]]:
    """Retrieve distinct filter values present in SQLite audit records for UI dropdowns."""
    enforce_permission(actor_session, PERM_SYSTEM_AUDIT)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        has_v6 = _table_has_v6_audit_columns(cursor)
        cursor.execute("SELECT DISTINCT username FROM audit_logs ORDER BY username ASC;")
        usernames = [r[0] for r in cursor.fetchall() if r[0]]
        cursor.execute("SELECT DISTINCT action FROM audit_logs ORDER BY action ASC;")
        actions = [r[0] for r in cursor.fetchall() if r[0]]
        modules: List[str] = []
        if has_v6:
            cursor.execute("SELECT DISTINCT module FROM audit_logs ORDER BY module ASC;")
            modules = [r[0] for r in cursor.fetchall() if r[0]]
        cursor.close()
        return {
            "usernames": usernames,
            "actions": actions,
            "modules": modules,
            "outcomes": list(VALID_OUTCOMES),
            "severities": list(VALID_SEVERITIES),
        }
    finally:
        conn.close()


def export_audit_logs_csv(
    actor_session: Optional[UserSession],
    rows: List[Dict[str, Any]],
    output_path: Union[str, Path],
    db_path: Optional[Union[str, Path]] = None,
    excel_bom: bool = True,
) -> str:
    """
    Export the Admin's currently filtered, non-sensitive audit rows to CSV safely,
    using UTF-8 with BOM for Excel compatibility and logging the export event.
    """
    enforce_permission(actor_session, PERM_SYSTEM_AUDIT)
    out_obj = Path(output_path)
    enc = "utf-8-sig" if excel_bom else "utf-8"

    headers = [
        "Log ID",
        "Timestamp",
        "User",
        "Role",
        "Module",
        "Action",
        "Entity Type",
        "Record ID",
        "Result",
        "Severity",
        "Error Category",
        "Source",
        "Details",
    ]

    try:
        out_obj.parent.mkdir(parents=True, exist_ok=True)
        with open(out_obj, "w", newline="", encoding=enc) as fh:
            writer = csv.writer(fh)
            writer.writerow(headers)
            for row in rows:
                writer.writerow(
                    [
                        row.get("id"),
                        row.get("timestamp"),
                        row.get("username"),
                        row.get("actor_role") or "N/A",
                        row.get("module") or "System",
                        row.get("action"),
                        row.get("entity_type"),
                        row.get("record_id") or "",
                        row.get("outcome"),
                        row.get("severity") or "INFO",
                        row.get("error_category") or "",
                        row.get("event_source") or "SQLITE",
                        sanitize_log_text(row.get("details")),
                    ]
                )

        log_audit_event(
            actor_session,
            action="REPORT_EXPORTED",
            entity_type="REPORT",
            record_id="AUDIT_LOGS_CSV",
            details=f"Exported {len(rows)} filtered audit log row(s) to '{out_obj.name}'",
            outcome="SUCCESS",
            module="Backup & Audit Logs",
            db_path=db_path,
        )
        return str(out_obj)
    except Exception as exc:
        log_audit_event(
            actor_session,
            action="CSV_EXPORT_FAILED",
            entity_type="REPORT",
            record_id="AUDIT_LOGS_CSV",
            details=f"Audit log CSV export failed: {exc}",
            outcome="FAILURE",
            module="Backup & Audit Logs",
            severity="ERROR",
            error_category="FILE_IO",
            db_path=db_path,
        )
        raise
