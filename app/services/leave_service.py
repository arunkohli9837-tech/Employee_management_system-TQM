"""
Leave Management Service for Employee Management System.

Implements Module 4:
- Leave application with date range validation and automatic day count
- Overlapping active leave conflict detection
- Decision workflow: Pending -> Approved, Rejected, or Cancelled
- Role-based authorization (Employees apply/cancel own; Admin & HR Manager approve/reject)
- Audit log recording for all state transitions
"""

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor, log_audit_event
from app.services.notification_service import notify_employee, notify_reviewers
from app.services.rbac import (
    PERM_LEAVE_APPLY_SELF,
    PERM_LEAVE_MANAGE_ALL,
    PERM_LEAVE_VIEW_SELF,
    PermissionDeniedError,
    enforce_employee_record_access,
    enforce_permission,
)
from app.services.session import UserSession

LEAVE_TYPES = [
    "Casual Leave",
    "Sick Leave",
    "Earned Leave",
    "Maternity/Paternity Leave",
    "Unpaid Leave",
]

LEAVE_TYPE_DISPLAY_LABELS = {
    "Casual Leave": "Casual Leave",
    "Sick Leave": "Sick Leave",
    "Earned Leave": "Earned Leave (Annual)",
    "Maternity/Paternity Leave": "Maternity/Paternity Leave",
    "Unpaid Leave": "Unpaid Leave",
}


def format_leave_type_label(leave_type: str) -> str:
    """Return user-friendly leave type label preserving canonical storage mapping."""
    return LEAVE_TYPE_DISPLAY_LABELS.get(leave_type, leave_type)


def parse_leave_type_label(label_or_type: str) -> str:
    """Resolve user-facing label back to canonical stored leave_type."""
    cleaned = label_or_type.strip() if label_or_type else ""
    for canonical, label in LEAVE_TYPE_DISPLAY_LABELS.items():
        if cleaned == label or cleaned == canonical:
            return canonical
    return cleaned

DEFAULT_ANNUAL_ENTITLEMENTS = {
    "Casual Leave": 12,
    "Sick Leave": 10,
    "Earned Leave": 15,
    "Maternity/Paternity Leave": 90,
    "Unpaid Leave": 365,
}


class LeaveServiceError(Exception):
    """Base exception for leave operations."""
    pass


class LeaveValidationError(LeaveServiceError):
    """Raised on invalid leave periods, overlaps, or status transitions."""
    pass


def _parse_and_validate_dates(start_date_str: str, end_date_str: str) -> int:
    """Validate calendar dates and return positive day count."""
    try:
        start_d = datetime.strptime(start_date_str.strip(), "%Y-%m-%d").date()
        end_d = datetime.strptime(end_date_str.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError) as exc:
        raise LeaveValidationError("Dates must be valid calendar dates formatted as YYYY-MM-DD.") from exc

    if start_d > end_d:
        raise LeaveValidationError(f"Start date ({start_d}) cannot be after end date ({end_d}).")

    return (end_d - start_d).days + 1


def apply_leave(
    actor_session: Optional[UserSession],
    leave_type: str,
    start_date: str,
    end_date: str,
    reason: str,
    employee_id: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Submit a new leave application.
    Restricted strictly to authenticated Employees for their own linked profile.
    """
    enforce_permission(actor_session, PERM_LEAVE_APPLY_SELF)

    if actor_session.role != "Employee":
        raise PermissionDeniedError(
            "Only Employees may submit leave applications; Admin and HR Manager review and decide requests."
        )

    if not actor_session.employee_id or actor_session.employee_id <= 0:
        raise LeaveValidationError(
            "Your user account is not linked to an employee profile. Contact an Administrator."
        )

    if employee_id is not None and employee_id != actor_session.employee_id:
        raise PermissionDeniedError(
            "Employees may only submit leave applications for their own linked employee profile."
        )

    target_emp_id = actor_session.employee_id

    type_clean = leave_type.strip() if leave_type else ""
    if type_clean not in LEAVE_TYPES:
        raise LeaveValidationError(f"Invalid leave type '{type_clean}'. Choose from: {LEAVE_TYPES}")

    days_count = _parse_and_validate_dates(start_date, end_date)

    reason_clean = reason.strip() if reason else ""
    if len(reason_clean) < 3:
        raise LeaveValidationError("A valid reason for leave must be provided (minimum 3 characters).")

    s_clean = start_date.strip()
    e_clean = end_date.strip()
    leave_year = s_clean[:4]

    # Balance & conflict checks
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM employees WHERE id = ?;",
            (target_emp_id,),
        )
        if not cursor.fetchone():
            cursor.close()
            raise LeaveValidationError("Linked employee profile could not be found.")

        cursor.execute(
            """
            SELECT COALESCE(SUM(days), 0) AS total_used
            FROM leaves
            WHERE employee_id = ?
              AND leave_type = ?
              AND status = 'Approved'
              AND strftime('%Y', start_date) = ?;
            """,
            (target_emp_id, type_clean, leave_year),
        )
        used_days = cursor.fetchone()["total_used"] or 0
        entitled = DEFAULT_ANNUAL_ENTITLEMENTS.get(type_clean, 0)
        if used_days + days_count > entitled:
            cursor.close()
            raise LeaveValidationError(
                f"Insufficient {type_clean} balance: remaining {max(0, entitled - used_days)} days, "
                f"requested {days_count} days."
            )

        cursor.execute(
            """
            SELECT id, leave_type, start_date, end_date, status 
            FROM leaves 
            WHERE employee_id = ? 
              AND status IN ('Pending', 'Approved')
              AND NOT (end_date < ? OR start_date > ?);
            """,
            (target_emp_id, s_clean, e_clean),
        )
        conflict = cursor.fetchone()
        cursor.close()
        if conflict:
            raise LeaveValidationError(
                f"Conflicting leave application exists (ID {conflict['id']}, {conflict['leave_type']}, "
                f"{conflict['start_date']} to {conflict['end_date']}, Status: {conflict['status']})."
            )
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO leaves (employee_id, leave_type, start_date, end_date, days, reason, status)
                VALUES (?, ?, ?, ?, ?, ?, 'Pending');
                """,
                (target_emp_id, type_clean, s_clean, e_clean, days_count, reason_clean),
            )
            leave_id = cursor.lastrowid
            insert_audit_event_in_cursor(
                cursor,
                actor_session,
                action="APPLY",
                entity_type="LEAVE",
                record_id=leave_id,
                details=f"Employee #{target_emp_id} submitted {type_clean} ({s_clean} to {e_clean}, {days_count}d)",
                outcome="SUCCESS",
            )
            emp_row = cursor.execute(
                "SELECT full_name, employee_code FROM employees WHERE id = ?;",
                (target_emp_id,),
            ).fetchone()
            emp_disp = f"{emp_row['full_name']} ({emp_row['employee_code']})" if emp_row else f"Employee #{target_emp_id}"
            notify_reviewers(
                "LEAVE_REQUESTED",
                "New Leave Request",
                f"{emp_disp} applied for {type_clean} ({s_clean} to {e_clean}, {days_count}d).",
                related_module="Attendance & Leave",
                related_record_id=f"LEAVE:{leave_id}",
                event_key=f"leave:req:{leave_id}",
                exclude_user_id=actor_session.user_id if actor_session else None,
                cursor=cursor,
            )
            cursor.close()
        return leave_id
    except sqlite3.IntegrityError as exc:
        raise LeaveValidationError(f"Database error saving leave application: {exc}") from exc


def approve_leave(
    actor_session: Optional[UserSession],
    leave_id: int,
    remarks: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Approve a pending leave request atomically. Requires PERM_LEAVE_MANAGE_ALL."""
    enforce_permission(actor_session, PERM_LEAVE_MANAGE_ALL)

    remarks_clean = "Approved" if remarks is None else remarks.strip()
    if not remarks_clean:
        raise LeaveValidationError("Approval remarks cannot be blank when provided.")

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, status, employee_id, leave_type, start_date, end_date, days FROM leaves WHERE id = ?;",
            (leave_id,),
        )
        leave = cursor.fetchone()
        if not leave:
            cursor.close()
            raise LeaveServiceError(f"Leave application ID {leave_id} not found.")
        if leave["status"] != "Pending":
            cursor.close()
            raise LeaveValidationError(
                f"Cannot approve leave with status '{leave['status']}'. Must be 'Pending'."
            )

        # Balance check prior to approval
        cursor.execute(
            """
            SELECT COALESCE(SUM(days), 0) AS total_used
            FROM leaves
            WHERE employee_id = ?
              AND leave_type = ?
              AND status = 'Approved'
              AND strftime('%Y', start_date) = ?;
            """,
            (leave["employee_id"], leave["leave_type"], leave["start_date"][:4]),
        )
        used_days = cursor.fetchone()["total_used"] or 0
        entitled = DEFAULT_ANNUAL_ENTITLEMENTS.get(leave["leave_type"], 0)
        if used_days + leave["days"] > entitled:
            cursor.close()
            raise LeaveValidationError(
                f"Cannot approve: requested {leave['days']}d exceeds remaining {max(0, entitled - used_days)}d {leave['leave_type']} balance."
            )

        # Overlap check against other Approved leaves
        cursor.execute(
            """
            SELECT id FROM leaves
            WHERE employee_id = ? AND id != ? AND status = 'Approved'
              AND NOT (end_date < ? OR start_date > ?);
            """,
            (leave["employee_id"], leave_id, leave["start_date"], leave["end_date"]),
        )
        if cursor.fetchone():
            cursor.close()
            raise LeaveValidationError("Cannot approve: dates overlap with an already Approved leave.")

        approver_id = actor_session.user_id if actor_session else None
        if approver_id is not None:
            cursor.execute("SELECT id FROM users WHERE id = ?;", (approver_id,))
            if not cursor.fetchone():
                approver_id = None

        cursor.execute(
            """
            UPDATE leaves 
            SET status = 'Approved', approved_by = ?, rejection_reason = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'Pending';
            """,
            (approver_id, remarks_clean, leave_id),
        )
        if cursor.rowcount != 1:
            cursor.close()
            raise LeaveValidationError("Leave request was already processed concurrently.")

        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="APPROVE",
            entity_type="LEAVE",
            record_id=leave_id,
            details=f"Approved leave #{leave_id} for employee #{leave['employee_id']}: {remarks_clean}",
            outcome="SUCCESS",
        )
        notify_employee(
            leave["employee_id"],
            "LEAVE_APPROVED",
            "Leave Request Approved",
            f"Your {leave['leave_type']} ({leave['start_date']} to {leave['end_date']}) was Approved. Remarks: {remarks_clean}",
            related_module="Attendance & Leave",
            related_record_id=f"LEAVE:{leave_id}",
            event_key=f"leave:dec:{leave_id}:Approved",
            cursor=cursor,
        )
        cursor.close()
    return True


def reject_leave(
    actor_session: Optional[UserSession],
    leave_id: int,
    rejection_reason: str,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Reject a pending leave request atomically with mandatory remarks."""
    enforce_permission(
        actor_session,
        PERM_LEAVE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Leave Management",
        record_id=str(leave_id),
    )

    reason_clean = rejection_reason.strip() if rejection_reason else ""
    if len(reason_clean) < 3:
        raise LeaveValidationError("A meaningful rejection reason is required (minimum 3 characters).")

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, status, employee_id, leave_type, start_date, end_date FROM leaves WHERE id = ?;", (leave_id,))
        leave = cursor.fetchone()
        if not leave:
            cursor.close()
            raise LeaveServiceError(f"Leave application ID {leave_id} not found.")
        if leave["status"] != "Pending":
            cursor.close()
            raise LeaveValidationError(
                f"Cannot reject leave with status '{leave['status']}'. Must be 'Pending'."
            )

        rejecter_id = actor_session.user_id if actor_session else None
        if rejecter_id is not None:
            cursor.execute("SELECT id FROM users WHERE id = ?;", (rejecter_id,))
            if not cursor.fetchone():
                rejecter_id = None

        cursor.execute(
            """
            UPDATE leaves 
            SET status = 'Rejected', approved_by = ?, rejection_reason = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'Pending';
            """,
            (rejecter_id, reason_clean, leave_id),
        )
        if cursor.rowcount != 1:
            cursor.close()
            raise LeaveValidationError("Leave request was already processed concurrently.")

        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="REJECT",
            entity_type="LEAVE",
            record_id=leave_id,
            details=f"Rejected leave #{leave_id} for employee #{leave['employee_id']}: {reason_clean}",
            outcome="SUCCESS",
        )
        notify_employee(
            leave["employee_id"],
            "LEAVE_REJECTED",
            "Leave Request Rejected",
            f"Your {leave['leave_type']} ({leave['start_date']} to {leave['end_date']}) was Rejected. Reason: {reason_clean}",
            related_module="Attendance & Leave",
            related_record_id=f"LEAVE:{leave_id}",
            event_key=f"leave:dec:{leave_id}:Rejected",
            cursor=cursor,
        )
        cursor.close()
    return True


def cancel_leave(
    actor_session: Optional[UserSession],
    leave_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Cancel an Employee's own Pending leave application. Admin/HR cannot cancel via this workflow."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    if actor_session.role != "Employee":
        msg = "Only the owning Employee may cancel their own Pending leave application."
        log_audit_event(
            actor_session,
            action="PERMISSION_DENIED",
            entity_type="LEAVE",
            record_id=leave_id,
            details=msg,
            outcome="DENIED",
            module="Leave Management",
            severity="WARNING",
            error_category="RBAC",
            db_path=db_path,
        )
        raise PermissionDeniedError(msg)
    if not actor_session.employee_id:
        raise LeaveValidationError("Active user account is not linked to an employee profile.")

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, employee_id, status FROM leaves WHERE id = ?;", (leave_id,))
        leave = cursor.fetchone()
        if not leave:
            cursor.close()
            raise LeaveServiceError(f"Leave application ID {leave_id} not found.")
        if actor_session.employee_id != leave["employee_id"]:
            cursor.close()
            raise PermissionDeniedError("Cannot cancel another employee's leave application.")
        if leave["status"] != "Pending":
            cursor.close()
            raise LeaveValidationError(
                f"Cannot cancel leave with status '{leave['status']}'. Only 'Pending' leaves can be cancelled."
            )

        cursor.execute(
            "UPDATE leaves SET status = 'Cancelled', updated_at = datetime('now', 'localtime') WHERE id = ? AND status = 'Pending';",
            (leave_id,),
        )
        if cursor.rowcount != 1:
            cursor.close()
            raise LeaveValidationError("Leave application status changed concurrently.")

        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="CANCEL",
            entity_type="LEAVE",
            record_id=leave_id,
            details=f"Employee #{actor_session.employee_id} cancelled pending leave #{leave_id}",
            outcome="SUCCESS",
        )
        cursor.close()
    return True


def list_leaves(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    leave_type: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List leave records according to role permissions."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    clean_from = date_from.strip() if isinstance(date_from, str) and date_from.strip() else None
    clean_to = date_to.strip() if isinstance(date_to, str) and date_to.strip() else None
    from_dt = None
    to_dt = None
    if clean_from:
        try:
            from_dt = datetime.strptime(clean_from, "%Y-%m-%d").date()
        except ValueError as exc:
            raise LeaveValidationError("From Date filter must be in YYYY-MM-DD format.") from exc
    if clean_to:
        try:
            to_dt = datetime.strptime(clean_to, "%Y-%m-%d").date()
        except ValueError as exc:
            raise LeaveValidationError("To Date filter must be in YYYY-MM-DD format.") from exc
    if from_dt is not None and to_dt is not None and from_dt > to_dt:
        raise LeaveValidationError("From Date cannot be later than To Date.")

    clean_type = parse_leave_type_label(leave_type) if isinstance(leave_type, str) and leave_type.strip() else None
    if clean_type and clean_type.lower() in ("all", "all types", "all leave types"):
        clean_type = None

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                l.id, l.employee_id, e.employee_code, e.full_name,
                l.leave_type, l.start_date, l.end_date, l.days, l.reason,
                l.status, l.approved_by, u.username AS approved_by_name,
                l.rejection_reason, l.created_at, l.updated_at
            FROM leaves l
            JOIN employees e ON l.employee_id = e.id
            LEFT JOIN users u ON l.approved_by = u.id
            WHERE 1=1
        """
        params: List[Any] = []

        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND l.employee_id = ?"
            params.append(actor_session.employee_id)
        elif employee_id is not None:
            query += " AND l.employee_id = ?"
            params.append(employee_id)

        if status and status.strip():
            query += " AND l.status = ?"
            params.append(status.strip().title())
        if clean_type:
            query += " AND l.leave_type = ?"
            params.append(clean_type)
        if clean_from:
            query += " AND l.end_date >= ?"
            params.append(clean_from)
        if clean_to:
            query += " AND l.start_date <= ?"
            params.append(clean_to)

        query += " ORDER BY CASE l.status WHEN 'Pending' THEN 0 ELSE 1 END, l.id DESC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        results = []
        for r in rows:
            results.append({
                "id": r["id"],
                "employee_id": r["employee_id"],
                "employee_code": r["employee_code"],
                "full_name": r["full_name"],
                "leave_type": r["leave_type"],
                "leave_type_label": format_leave_type_label(r["leave_type"]),
                "start_date": r["start_date"],
                "end_date": r["end_date"],
                "days": r["days"],
                "reason": r["reason"],
                "status": r["status"],
                "approved_by": r["approved_by"],
                "approved_by_name": r["approved_by_name"],
                "rejection_reason": r["rejection_reason"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return results
    finally:
        conn.close()


def get_leave_balances(
    actor_session: Optional[UserSession],
    employee_id: int,
    year: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Dict[str, int]]:
    """Compute leave entitlements, used days, and remaining balances for an employee."""
    enforce_employee_record_access(actor_session, employee_id)
    target_year = year if year else date.today().year

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT leave_type, SUM(days) AS total_used
            FROM leaves
            WHERE employee_id = ?
              AND status = 'Approved'
              AND strftime('%Y', start_date) = ?
            GROUP BY leave_type;
            """,
            (employee_id, str(target_year)),
        )
        used_map = {r["leave_type"]: r["total_used"] for r in cursor.fetchall()}
        cursor.close()

        balances = {}
        for l_type, total_entitled in DEFAULT_ANNUAL_ENTITLEMENTS.items():
            used = used_map.get(l_type, 0)
            balances[l_type] = {
                "entitled": total_entitled,
                "used": used,
                "remaining": max(0, total_entitled - used),
            }
        return balances
    finally:
        conn.close()
