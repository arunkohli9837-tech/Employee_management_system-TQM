"""
Persistent, Role-Aware In-App Notification Service.

Stores event-driven notifications per authenticated user account in SQLite:
- Deduplicated via (recipient_user_id, event_key) to prevent duplicates on reload
- Strict per-user ownership isolation for reading and mark-as-read operations
- Supports holiday/off-day schedules, working exceptions, and request decisions
"""

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union
import sqlite3
import uuid

from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor
from app.services.rbac import (
    PERM_NOTIFICATION_SEND,
    PERM_NOTIFICATION_VIEW_SELF,
    PermissionDeniedError,
    enforce_active_user_account,
    enforce_permission,
)
from app.services.session import UserSession


class NotificationServiceError(Exception):
    """Base exception for notification operations."""
    pass


class NotificationValidationError(NotificationServiceError):
    """Raised when manual notification input or recipient resolution fails."""
    pass


def _table_exists(conn_or_cur, name: str) -> bool:
    row = conn_or_cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?;",
        (name,),
    ).fetchone()
    return row is not None


def create_notifications_in_cursor(
    cursor: sqlite3.Cursor,
    recipient_user_ids: Iterable[int],
    notification_type: str,
    title: str,
    message: str,
    *,
    related_module: Optional[str] = None,
    related_record_id: Optional[Union[str, int]] = None,
    event_key: Optional[str] = None,
    sender_user_id: Optional[int] = None,
    target_scope: Optional[str] = None,
    batch_key: Optional[str] = None,
) -> int:
    """
    Insert deduplicated notifications inside an open transaction cursor.
    Returns count of inserted notifications.
    """
    if not _table_exists(cursor, "notifications"):
        return 0

    clean_ids = sorted({int(uid) for uid in recipient_user_ids if uid and int(uid) > 0})
    if not clean_ids:
        return 0

    rec_str = str(related_record_id) if related_record_id is not None else None
    key_str = str(event_key).strip() if event_key else None
    n_cols = {r[1] for r in cursor.execute("PRAGMA table_info(notifications);").fetchall()}
    has_sender_cols = {"sender_user_id", "target_scope", "batch_key"}.issubset(n_cols)
    inserted = 0

    for uid in clean_ids:
        if not cursor.execute("SELECT 1 FROM users WHERE id = ? AND is_active = 1;", (uid,)).fetchone():
            continue
        if has_sender_cols:
            cursor.execute(
                """
                INSERT OR IGNORE INTO notifications (
                    recipient_user_id, notification_type, title, message,
                    related_module, related_record_id, is_read, event_key,
                    sender_user_id, target_scope, batch_key
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?);
                """,
                (
                    uid,
                    notification_type,
                    title,
                    message,
                    related_module,
                    rec_str,
                    key_str,
                    sender_user_id,
                    target_scope,
                    batch_key,
                ),
            )
        else:
            cursor.execute(
                """
                INSERT OR IGNORE INTO notifications (
                    recipient_user_id, notification_type, title, message,
                    related_module, related_record_id, is_read, event_key
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?);
                """,
                (uid, notification_type, title, message, related_module, rec_str, key_str),
            )
        if cursor.rowcount == 1:
            inserted += 1
    return inserted


def notify_user_ids(
    recipient_user_ids: Iterable[int],
    notification_type: str,
    title: str,
    message: str,
    *,
    related_module: Optional[str] = None,
    related_record_id: Optional[Union[str, int]] = None,
    event_key: Optional[str] = None,
    cursor: Optional[sqlite3.Cursor] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Create notifications using an existing cursor or a new transaction."""
    if cursor is not None:
        return create_notifications_in_cursor(
            cursor,
            recipient_user_ids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        count = create_notifications_in_cursor(
            cur,
            recipient_user_ids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
        cur.close()
        return count


def get_employee_user_ids(
    conn_or_cur,
    employee_ids: Optional[Iterable[int]] = None,
) -> List[int]:
    """Resolve active user account IDs linked to active employees."""
    if employee_ids is not None:
        ids = [int(e) for e in employee_ids if e]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        rows = conn_or_cur.execute(
            f"""
            SELECT u.id
            FROM users u
            JOIN employees e ON u.employee_id = e.id
            WHERE u.is_active = 1
              AND e.employment_status = 'Active'
              AND e.id IN ({placeholders});
            """,
            tuple(ids),
        ).fetchall()
        return [int(r[0]) for r in rows]

    rows = conn_or_cur.execute(
        """
        SELECT u.id
        FROM users u
        JOIN employees e ON u.employee_id = e.id
        WHERE u.is_active = 1
          AND e.employment_status = 'Active';
        """
    ).fetchall()
    return [int(r[0]) for r in rows]


def get_reviewer_user_ids(conn_or_cur, exclude_user_id: Optional[int] = None) -> List[int]:
    """Resolve active Admin and HR Manager user IDs for request notifications."""
    rows = conn_or_cur.execute(
        "SELECT id FROM users WHERE is_active = 1 AND role IN ('Admin', 'HR Manager');"
    ).fetchall()
    return [int(r[0]) for r in rows if int(r[0]) != exclude_user_id]


def notify_employee(
    employee_id: int,
    notification_type: str,
    title: str,
    message: str,
    *,
    related_module: Optional[str] = None,
    related_record_id: Optional[Union[str, int]] = None,
    event_key: Optional[str] = None,
    cursor: Optional[sqlite3.Cursor] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Notify the active user account linked to a specific employee_id."""
    if cursor is not None:
        uids = get_employee_user_ids(cursor, [employee_id])
        return create_notifications_in_cursor(
            cursor,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        uids = get_employee_user_ids(cur, [employee_id])
        cnt = create_notifications_in_cursor(
            cur,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
        cur.close()
        return cnt


def notify_all_active_employees(
    notification_type: str,
    title: str,
    message: str,
    *,
    related_module: Optional[str] = None,
    related_record_id: Optional[Union[str, int]] = None,
    event_key: Optional[str] = None,
    cursor: Optional[sqlite3.Cursor] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Notify all active employees holding active user accounts."""
    if cursor is not None:
        uids = get_employee_user_ids(cursor, None)
        return create_notifications_in_cursor(
            cursor,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        uids = get_employee_user_ids(cur, None)
        cnt = create_notifications_in_cursor(
            cur,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
        cur.close()
        return cnt


def notify_reviewers(
    notification_type: str,
    title: str,
    message: str,
    *,
    related_module: Optional[str] = None,
    related_record_id: Optional[Union[str, int]] = None,
    event_key: Optional[str] = None,
    exclude_user_id: Optional[int] = None,
    cursor: Optional[sqlite3.Cursor] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Notify active Admin and HR Manager reviewers on new employee requests."""
    if cursor is not None:
        uids = get_reviewer_user_ids(cursor, exclude_user_id=exclude_user_id)
        return create_notifications_in_cursor(
            cursor,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        uids = get_reviewer_user_ids(cur, exclude_user_id=exclude_user_id)
        cnt = create_notifications_in_cursor(
            cur,
            uids,
            notification_type,
            title,
            message,
            related_module=related_module,
            related_record_id=related_record_id,
            event_key=event_key,
        )
        cur.close()
        return cnt


def list_notifications(
    actor_session: Optional[UserSession],
    unread_only: bool = False,
    read_filter: Optional[str] = None,
    search_query: Optional[str] = None,
    limit: int = 120,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List persistent notifications isolated strictly to actor_session.user_id."""
    if actor_session is None or not actor_session.is_authenticated or not actor_session.user_id:
        raise PermissionDeniedError("Authentication required.")
    enforce_permission(actor_session, PERM_NOTIFICATION_VIEW_SELF)

    conn = get_connection(db_path=db_path)
    try:
        if not _table_exists(conn, "notifications"):
            return []
        query = """
            SELECT id, recipient_user_id, notification_type, title, message,
                   related_module, related_record_id, is_read, created_at, read_at
            FROM notifications
            WHERE recipient_user_id = ?
        """
        params: List[Any] = [actor_session.user_id]
        rf = (read_filter or "").strip().lower()
        if unread_only or rf == "unread":
            query += " AND is_read = 0"
        elif rf == "read":
            query += " AND is_read = 1"

        if search_query and search_query.strip():
            like = f"%{search_query.strip().lower()}%"
            query += " AND (LOWER(title) LIKE ? OR LOWER(message) LIKE ? OR LOWER(notification_type) LIKE ?)"
            params.extend([like, like, like])

        query += " ORDER BY is_read ASC, id DESC LIMIT ?;"
        params.append(max(1, min(int(limit), 300)))
        rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_sent_notifications(
    actor_session: Optional[UserSession],
    search_query: Optional[str] = None,
    limit: int = 120,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    List sent/created manual announcement batches for Admin & HR Manager in table format,
    grouped cleanly by batch_key (or row ID for legacy rows) with recipient & read counts.
    """
    enforce_permission(actor_session, PERM_NOTIFICATION_SEND)

    conn = get_connection(db_path=db_path)
    try:
        if not _table_exists(conn, "notifications"):
            return []
        cols = {r[1] for r in conn.execute("PRAGMA table_info(notifications);").fetchall()}
        has_v11 = {"sender_user_id", "target_scope", "batch_key"}.issubset(cols)

        if has_v11:
            query = """
                SELECT
                    MIN(n.id) AS id,
                    MAX(n.id) AS latest_id,
                    COALESCE(n.batch_key, 'ROW-' || n.id) AS batch_key,
                    MIN(n.created_at) AS sent_at,
                    MAX(n.title) AS title,
                    MAX(n.message) AS message,
                    COALESCE(MAX(n.target_scope), 'MANUAL') AS target_scope,
                    MAX(n.sender_user_id) AS sender_user_id,
                    COALESCE(MAX(su.username), 'Admin / HR') AS sender_username,
                    COALESCE(MAX(su.role), '') AS sender_role,
                    COUNT(*) AS recipient_count,
                    SUM(CASE WHEN n.is_read = 1 THEN 1 ELSE 0 END) AS read_count,
                    GROUP_CONCAT(
                        COALESCE(e.employee_code || ' ' || e.full_name, ru.username),
                        ', '
                    ) AS recipient_names
                FROM notifications n
                LEFT JOIN users su ON n.sender_user_id = su.id
                LEFT JOIN users ru ON n.recipient_user_id = ru.id
                LEFT JOIN employees e ON ru.employee_id = e.id
                WHERE (n.notification_type = 'MANUAL_ANNOUNCEMENT' OR n.sender_user_id IS NOT NULL)
                GROUP BY COALESCE(n.batch_key, 'ROW-' || n.id)
            """
        else:
            query = """
                SELECT
                    MIN(n.id) AS id,
                    MAX(n.id) AS latest_id,
                    'ROW-' || MIN(n.id) AS batch_key,
                    MIN(n.created_at) AS sent_at,
                    MAX(n.title) AS title,
                    MAX(n.message) AS message,
                    'MANUAL' AS target_scope,
                    NULL AS sender_user_id,
                    'Admin / HR' AS sender_username,
                    '' AS sender_role,
                    COUNT(*) AS recipient_count,
                    SUM(CASE WHEN n.is_read = 1 THEN 1 ELSE 0 END) AS read_count,
                    GROUP_CONCAT(
                        COALESCE(e.employee_code || ' ' || e.full_name, ru.username),
                        ', '
                    ) AS recipient_names
                FROM notifications n
                LEFT JOIN users ru ON n.recipient_user_id = ru.id
                LEFT JOIN employees e ON ru.employee_id = e.id
                WHERE n.notification_type = 'MANUAL_ANNOUNCEMENT'
                GROUP BY COALESCE(n.related_record_id, 'ROW-' || n.id)
            """

        rows = [dict(r) for r in conn.execute(query + " ORDER BY latest_id DESC LIMIT ?;", (max(1, min(int(limit), 300)),)).fetchall()]
        if search_query and search_query.strip():
            q = search_query.strip().lower()
            rows = [
                r for r in rows
                if q in f"{r.get('title', '')} {r.get('message', '')} {r.get('sender_username', '')} {r.get('recipient_names', '')}".lower()
            ]
        return rows
    finally:
        conn.close()


def list_deliverable_employees_for_notifications(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """Return active employees holding active login accounts eligible for manual announcements."""
    enforce_permission(actor_session, PERM_NOTIFICATION_SEND)
    conn = get_connection(db_path=db_path)
    try:
        rows = conn.execute(
            """
            SELECT e.id AS employee_id, e.employee_code, e.full_name,
                   COALESCE(d.name, '') AS department_name,
                   COALESCE(des.name, '') AS designation_name,
                   u.id AS user_id, u.username, u.role
            FROM employees e
            JOIN users u ON u.employee_id = e.id
            LEFT JOIN designations des ON e.designation_id = des.id
            LEFT JOIN departments d ON des.department_id = d.id
            WHERE e.employment_status = 'Active'
              AND u.is_active = 1
            ORDER BY e.employee_code ASC, e.full_name ASC;
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def preview_manual_notification_recipients(
    actor_session: Optional[UserSession],
    target_mode: str,
    employee_ids: Optional[Iterable[int]] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """Resolve exact intended deliverable active user accounts before sending."""
    enforce_permission(actor_session, PERM_NOTIFICATION_SEND)
    mode_clean = (target_mode or "").strip().upper()
    if mode_clean not in ("ALL_ACTIVE", "SELECTED"):
        raise NotificationValidationError("Recipient mode must be ALL_ACTIVE or SELECTED.")

    all_deliverable = list_deliverable_employees_for_notifications(actor_session, db_path=db_path)
    if mode_clean == "ALL_ACTIVE":
        return all_deliverable

    wanted = {int(eid) for eid in (employee_ids or []) if eid and int(eid) > 0}
    if not wanted:
        return []
    return [row for row in all_deliverable if int(row["employee_id"]) in wanted]


def send_manual_notification(
    actor_session: Optional[UserSession],
    title: str,
    message: str,
    target_mode: str = "SELECTED",
    employee_ids: Optional[Iterable[int]] = None,
    submission_token: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Create and persist targeted notifications sent manually by an Admin or HR Manager.
    Strictly enforces role permissions, validates input & recipient accounts, prevents duplicates
    on repeated clicks via event_key, and records an Audit Log entry atomically.
    """
    enforce_permission(
        actor_session,
        PERM_NOTIFICATION_SEND,
        log_denial=True,
        db_path=db_path,
        module="Notifications",
        record_id="SEND_MANUAL_NOTIFICATION",
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    title_clean = title.strip() if isinstance(title, str) else ""
    if len(title_clean) < 2:
        raise NotificationValidationError("Notification title must be at least 2 characters.")
    if len(title_clean) > 120:
        raise NotificationValidationError("Notification title cannot exceed 120 characters.")

    msg_clean = message.strip() if isinstance(message, str) else ""
    if len(msg_clean) < 3:
        raise NotificationValidationError("Notification message must be at least 3 characters.")
    if len(msg_clean) > 1000:
        raise NotificationValidationError("Notification message cannot exceed 1000 characters.")

    mode_clean = (target_mode or "").strip().upper()
    if mode_clean not in ("ALL_ACTIVE", "SELECTED"):
        raise NotificationValidationError("Recipient mode must be 'All Active Employees' or 'Selected Employees'.")

    selected_emp_ids = sorted({int(e) for e in (employee_ids or []) if e and int(e) > 0})
    if mode_clean == "SELECTED" and not selected_emp_ids:
        raise NotificationValidationError("Select at least one active employee to send this notification.")

    tok = (submission_token or "").strip() or uuid.uuid4().hex
    sender_label = f"{actor_session.username} ({actor_session.role})"
    formatted_msg = f"[From {sender_label}] {msg_clean}"

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        if mode_clean == "ALL_ACTIVE":
            rows = cur.execute(
                """
                SELECT u.id AS user_id, e.id AS employee_id, e.full_name, e.employee_code
                FROM employees e
                JOIN users u ON u.employee_id = e.id
                WHERE e.employment_status = 'Active'
                  AND u.is_active = 1
                ORDER BY e.employee_code ASC;
                """
            ).fetchall()
        else:
            placeholders = ",".join("?" for _ in selected_emp_ids)
            rows = cur.execute(
                f"""
                SELECT u.id AS user_id, e.id AS employee_id, e.full_name, e.employee_code
                FROM employees e
                JOIN users u ON u.employee_id = e.id
                WHERE e.employment_status = 'Active'
                  AND u.is_active = 1
                  AND e.id IN ({placeholders})
                ORDER BY e.employee_code ASC;
                """,
                tuple(selected_emp_ids),
            ).fetchall()

        if not rows:
            raise NotificationValidationError(
                "No deliverable active employee user accounts matched the selected recipients."
            )

        user_ids = [int(r["user_id"]) for r in rows]
        inserted = create_notifications_in_cursor(
            cur,
            user_ids,
            "MANUAL_ANNOUNCEMENT",
            title_clean,
            formatted_msg,
            related_module="Notifications",
            related_record_id=f"MANUAL:{tok[:12]}",
            event_key=f"manual:{actor_session.user_id}:{tok}",
            sender_user_id=actor_session.user_id,
            target_scope=mode_clean,
            batch_key=tok,
        )

        target_summary = (
            f"All Active Employees ({len(rows)} accounts)"
            if mode_clean == "ALL_ACTIVE"
            else f"{len(rows)} Selected Employee(s): " + ", ".join(r["employee_code"] for r in rows[:6]) + ("..." if len(rows) > 6 else "")
        )
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action="NOTIFICATION_SENT",
            entity_type="NOTIFICATION",
            record_id=f"MANUAL:{tok[:12]}",
            details=f"Sent notification '{title_clean}' to {target_summary} (inserted={inserted}).",
            outcome="SUCCESS",
            module="Notifications",
        )
        cur.close()

    return {
        "sent_count": inserted,
        "recipient_count": len(rows),
        "recipients": [dict(r) for r in rows],
        "target_mode": mode_clean,
    }


def get_unread_count(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Return actual unread notification count for actor_session.user_id."""
    if actor_session is None or not actor_session.is_authenticated or not actor_session.user_id:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        if not _table_exists(conn, "notifications"):
            return 0
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE recipient_user_id = ? AND is_read = 0;",
            (actor_session.user_id,),
        ).fetchone()
        return int(row["cnt"] or 0) if row else 0
    finally:
        conn.close()


def mark_notification_read(
    actor_session: Optional[UserSession],
    notification_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Mark a single notification as read after strict recipient ownership check."""
    if actor_session is None or not actor_session.is_authenticated or not actor_session.user_id:
        raise PermissionDeniedError("Authentication required.")

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id, recipient_user_id, is_read FROM notifications WHERE id = ?;",
            (notification_id,),
        ).fetchone()
        if not row:
            raise NotificationServiceError(f"Notification #{notification_id} not found.")
        if int(row["recipient_user_id"]) != int(actor_session.user_id):
            raise PermissionDeniedError("Cannot access or modify another user's notifications.")
        if int(row["is_read"]) == 0:
            cur.execute(
                """
                UPDATE notifications
                SET is_read = 1, read_at = datetime('now', 'localtime')
                WHERE id = ? AND recipient_user_id = ?;
                """,
                (notification_id, actor_session.user_id),
            )
        cur.close()
    return True


def mark_all_notifications_read(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Mark all unread notifications for the authenticated user as read."""
    if actor_session is None or not actor_session.is_authenticated or not actor_session.user_id:
        raise PermissionDeniedError("Authentication required.")

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        if not _table_exists(cur, "notifications"):
            return 0
        cur.execute(
            """
            UPDATE notifications
            SET is_read = 1, read_at = datetime('now', 'localtime')
            WHERE recipient_user_id = ? AND is_read = 0;
            """,
            (actor_session.user_id,),
        )
        updated = cur.rowcount
        cur.close()
    return int(updated or 0)
