"""
Attendance Management Service for Employee Management System.

Implements Module 3:
- Daily employee check-in and check-out tracking
- Duplicate check-in prevention and valid check-out sequence verification
- Administrative corrections with audit recording
- Real daily attendance summaries (Present, Absent, Half Day, On Leave)
- Role-based authorization (Employees clock/view own; Admin & HR manage all)
"""

from datetime import date, datetime, time
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor, log_audit_event, report_application_error
from app.services.notification_service import notify_employee, notify_reviewers
from app.services.rbac import (
    PERM_ATTENDANCE_CLOCK_SELF,
    PERM_ATTENDANCE_MANAGE_ALL,
    PERM_ATTENDANCE_REQUEST_CORRECTION,
    PERM_ATTENDANCE_VIEW_SELF,
    PermissionDeniedError,
    can_access_employee_record,
    enforce_active_user_account,
    enforce_employee_record_access,
    enforce_permission,
)
from app.services.session import UserSession


class AttendanceServiceError(Exception):
    """Base exception for attendance service errors."""
    pass


class AttendanceValidationError(AttendanceServiceError):
    """Raised on invalid clock actions, transitions, or corrections."""
    pass


def _compute_total_hours(check_in_str: Optional[str], check_out_str: Optional[str]) -> Optional[float]:
    """Calculate rounded work duration in hours when both timestamps exist."""
    if not check_in_str or not check_out_str:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t_in = datetime.strptime(check_in_str.strip(), fmt)
            t_out = datetime.strptime(check_out_str.strip(), fmt)
            if t_out < t_in:
                return None
            return round((t_out - t_in).total_seconds() / 3600.0, 2)
        except ValueError:
            continue
    return None


def compute_elapsed_hms(
    check_in_str: Optional[str],
    check_out_str: Optional[str] = None,
    now_dt: Optional[datetime] = None,
    record_date_str: Optional[str] = None,
) -> str:
    """
    Compute live or final HH:MM:SS elapsed working duration directly from saved Clock-In
    and current time / Clock-Out timestamps (zero separate counter state).
    """
    if not check_in_str or not str(check_in_str).strip():
        return "00:00:00"

    parsed_in = None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            parsed_in = datetime.strptime(str(check_in_str).strip(), fmt).time()
            break
        except ValueError:
            continue
    if parsed_in is None:
        return "00:00:00"

    try:
        base_date = datetime.strptime(record_date_str.strip(), "%Y-%m-%d").date() if record_date_str else date.today()
    except ValueError:
        base_date = date.today()

    start_dt = datetime.combine(base_date, parsed_in)

    if check_out_str and str(check_out_str).strip():
        parsed_out = None
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                parsed_out = datetime.strptime(str(check_out_str).strip(), fmt).time()
                break
            except ValueError:
                continue
        if parsed_out is None:
            return "00:00:00"
        end_dt = datetime.combine(base_date, parsed_out)
    else:
        end_dt = now_dt or datetime.now()

    secs = max(0, int((end_dt - start_dt).total_seconds()))
    hrs, rem = divmod(secs, 3600)
    mins, s = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{s:02d}"


def _resolve_target_employee_id(actor_session: Optional[UserSession], employee_id: Optional[int]) -> int:
    """Resolve and enforce target employee ID depending on role."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    if actor_session.role == "Employee":
        if not actor_session.employee_id:
            raise AttendanceValidationError("Current employee user account is not linked to an employee profile.")
        return actor_session.employee_id

    if employee_id is None or employee_id <= 0:
        raise AttendanceValidationError("Valid target employee ID is required for administrative operations.")
    return employee_id


def check_in(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    clock_time: Optional[str] = None,
    notes: Optional[str] = None,
    target_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Record an employee check-in for the specified date.
    Defaults to today's local date and current time.
    """
    enforce_permission(actor_session, PERM_ATTENDANCE_CLOCK_SELF)
    enforce_active_user_account(actor_session, db_path=db_path)
    target_emp_id = _resolve_target_employee_id(actor_session, employee_id)
    enforce_employee_record_access(actor_session, target_emp_id)

    today_str = target_date.strip() if target_date else date.today().isoformat()
    now_time_str = clock_time.strip() if clock_time else datetime.now().strftime("%H:%M:%S")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        emp_row = cursor.execute(
            "SELECT employment_status FROM employees WHERE id = ?;",
            (target_emp_id,),
        ).fetchone()
        if not emp_row or emp_row["employment_status"] != "Active":
            cursor.close()
            raise AttendanceValidationError("Only active employees may Clock In.")

        leave_row = cursor.execute(
            """
            SELECT id FROM leaves
            WHERE employee_id = ? AND status = 'Approved'
              AND start_date <= ? AND end_date >= ?
            LIMIT 1;
            """,
            (target_emp_id, today_str, today_str),
        ).fetchone()
        if leave_row:
            cursor.close()
            raise AttendanceValidationError("You have approved leave for today.")

        cursor.execute(
            "SELECT id, check_in, check_out, status FROM attendance WHERE employee_id = ? AND date = ?;",
            (target_emp_id, today_str),
        )
        existing = cursor.fetchone()
        cursor.close()
        if existing:
            if existing["check_in"]:
                raise AttendanceValidationError(
                    f"Employee already checked in today ({today_str}) at {existing['check_in']}."
                )
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            if existing:
                cursor.execute(
                    """
                    UPDATE attendance 
                    SET check_in = ?, status = 'Present', notes = ?, updated_at = datetime('now', 'localtime')
                    WHERE id = ?;
                    """,
                    (now_time_str, notes, existing["id"]),
                )
                record_id = existing["id"]
            else:
                cursor.execute(
                    """
                    INSERT INTO attendance (employee_id, date, check_in, status, notes)
                    VALUES (?, ?, ?, 'Present', ?);
                    """,
                    (target_emp_id, today_str, now_time_str, notes),
                )
                record_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CHECK_IN",
            entity_type="ATTENDANCE",
            record_id=record_id,
            details=f"Employee {target_emp_id} checked in at {now_time_str} on {today_str}",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return record_id
    except sqlite3.IntegrityError as exc:
        raise AttendanceValidationError(f"Could not record check-in: {exc}") from exc


def check_out(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    clock_time: Optional[str] = None,
    notes: Optional[str] = None,
    target_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Record an employee check-out for today."""
    enforce_permission(actor_session, PERM_ATTENDANCE_CLOCK_SELF)
    target_emp_id = _resolve_target_employee_id(actor_session, employee_id)
    enforce_employee_record_access(actor_session, target_emp_id)

    today_str = target_date.strip() if target_date else date.today().isoformat()
    now_time_str = clock_time.strip() if clock_time else datetime.now().strftime("%H:%M:%S")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, check_in, check_out FROM attendance WHERE employee_id = ? AND date = ?;",
            (target_emp_id, today_str),
        )
        existing = cursor.fetchone()
        cursor.close()

        if not existing or not existing["check_in"]:
            raise AttendanceValidationError("Cannot check out without an active check-in record for today.")
        if existing["check_out"]:
            raise AttendanceValidationError(f"Employee already checked out today at {existing['check_out']}.")
        
        # Verify check_out >= check_in
        if now_time_str < existing["check_in"]:
            raise AttendanceValidationError(
                f"Check-out time ({now_time_str}) cannot be earlier than check-in time ({existing['check_in']})."
            )
        rec_id = existing["id"]
    finally:
        conn.close()

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE attendance 
            SET check_out = ?, notes = COALESCE(?, notes), updated_at = datetime('now', 'localtime')
            WHERE id = ?;
            """,
            (now_time_str, notes, rec_id),
        )
        cursor.close()

    log_audit_event(
        actor_session,
        action="CHECK_OUT",
        entity_type="ATTENDANCE",
        record_id=rec_id,
        details=f"Employee {target_emp_id} checked out at {now_time_str}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def get_attendance_today(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve today's attendance record for an employee."""
    enforce_employee_record_access(actor_session, employee_id)

    today_str = date.today().isoformat()
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, employee_id, date, check_in, check_out, status, notes FROM attendance WHERE employee_id = ? AND date = ?;",
            (employee_id, today_str),
        )
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None
        return {
            "id": row["id"],
            "employee_id": row["employee_id"],
            "date": row["date"],
            "check_in": row["check_in"],
            "check_out": row["check_out"],
            "total_hours": _compute_total_hours(row["check_in"], row["check_out"]),
            "status": row["status"],
            "notes": row["notes"],
        }
    finally:
        conn.close()


def list_attendance(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List attendance history according to role boundaries."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                a.id, a.employee_id, e.employee_code, e.full_name,
                d.name AS department_name, des.name AS designation_name,
                a.date, a.check_in, a.check_out, a.status, a.notes, a.created_at
            FROM attendance a
            JOIN employees e ON a.employee_id = e.id
            JOIN designations des ON e.designation_id = des.id
            JOIN departments d ON des.department_id = d.id
            WHERE 1=1
        """
        params: List[Any] = []

        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND a.employee_id = ?"
            params.append(actor_session.employee_id)
        elif employee_id is not None:
            query += " AND a.employee_id = ?"
            params.append(employee_id)

        if date_from:
            query += " AND a.date >= ?"
            params.append(date_from.strip())
        if date_to:
            query += " AND a.date <= ?"
            params.append(date_to.strip())
        if status:
            query += " AND a.status = ?"
            params.append(status.strip())

        query += " ORDER BY a.date DESC, a.employee_id ASC"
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
                "department_name": r["department_name"],
                "designation_name": r["designation_name"],
                "date": r["date"],
                "check_in": r["check_in"],
                "check_out": r["check_out"],
                "total_hours": _compute_total_hours(r["check_in"], r["check_out"]),
                "status": r["status"],
                "notes": r["notes"],
            })
        return results
    finally:
        conn.close()


TIME_HHMMSS_REGEX = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d$")


def validate_time_hhmmss(time_str: Optional[str], field_name: str = "Time") -> Optional[str]:
    """Validate optional 24-hour HH:MM:SS timestamp string; returns stripped value or None if blank."""
    cleaned = time_str.strip() if time_str else ""
    if not cleaned:
        return None
    if not TIME_HHMMSS_REGEX.match(cleaned):
        raise AttendanceValidationError(
            f"{field_name} must be in valid 24-hour HH:MM:SS format (e.g. 09:00:00)."
        )
    try:
        datetime.strptime(cleaned, "%H:%M:%S")
    except ValueError as exc:
        raise AttendanceValidationError(
            f"{field_name} '{cleaned}' is not a valid calendar time."
        ) from exc
    return cleaned


def correct_attendance(
    actor_session: Optional[UserSession],
    record_id: int,
    check_in_time: Optional[str],
    check_out_time: Optional[str],
    status: str,
    notes: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Administrative correction of attendance record. Requires PERM_ATTENDANCE_MANAGE_ALL."""
    enforce_permission(
        actor_session,
        PERM_ATTENDANCE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Attendance",
        record_id=str(record_id),
    )

    try:
        status_clean = status.strip() if status else ""
        valid_statuses = ("Present", "Absent", "Half Day", "On Leave")
        if status_clean not in valid_statuses:
            raise AttendanceValidationError(f"Invalid status '{status_clean}'. Must be one of {valid_statuses}.")

        in_clean = validate_time_hhmmss(check_in_time, "Check-In Time")
        out_clean = validate_time_hhmmss(check_out_time, "Check-Out Time")

        if out_clean and not in_clean:
            raise AttendanceValidationError("Check-In time is required when Check-Out time is specified.")
        if in_clean and out_clean and out_clean < in_clean:
            raise AttendanceValidationError("Check-Out time cannot precede Check-In time.")

        notes_clean = notes.strip() if notes else ""
        if len(notes_clean) < 3 or not re.search(r"[A-Za-z0-9]", notes_clean):
            raise AttendanceValidationError(
                "Meaningful correction reason is required (minimum 3 alphanumeric characters)."
            )
        if len(notes_clean) > 250:
            raise AttendanceValidationError("Correction reason cannot exceed 250 characters.")

        if status_clean in ("Present", "Half Day") and not in_clean:
            raise AttendanceValidationError(f"Check-In time is required when status is '{status_clean}'.")
        if status_clean in ("Absent", "On Leave") and (in_clean or out_clean):
            raise AttendanceValidationError(
                f"Check-In and Check-Out times must be empty when status is '{status_clean}'."
            )
    except AttendanceValidationError as val_exc:
        log_audit_event(
            actor_session,
            action="ATTENDANCE_INVALID_OP",
            entity_type="ATTENDANCE",
            record_id=record_id,
            details=str(val_exc),
            outcome="FAILURE",
            module="Attendance",
            severity="WARNING",
            error_category="VALIDATION",
            db_path=db_path,
        )
        raise

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, status, check_in, check_out, notes FROM attendance WHERE id = ?;",
            (record_id,),
        )
        existing = cursor.fetchone()
        if not existing:
            cursor.close()
            raise AttendanceServiceError(f"Attendance record ID {record_id} not found.")

        cursor.execute(
            """
            UPDATE attendance 
            SET check_in = ?, check_out = ?, status = ?, notes = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ?;
            """,
            (in_clean, out_clean, status_clean, notes_clean, record_id),
        )
        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="CORRECTION",
            entity_type="ATTENDANCE",
            record_id=record_id,
            details=(
                f"Corrected attendance #{record_id}: "
                f"status {existing['status']}->{status_clean}, "
                f"in {existing['check_in'] or '-'}->{in_clean or '-'}, "
                f"out {existing['check_out'] or '-'}->{out_clean or '-'}, "
                f"reason={notes_clean}"
            ),
            outcome="SUCCESS",
        )
        cursor.close()

    return True


def get_daily_summary(
    actor_session: Optional[UserSession],
    target_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, int]:
    """Calculate daily attendance statistics. Accessible to Admin & HR Manager."""
    enforce_permission(actor_session, PERM_ATTENDANCE_MANAGE_ALL)
    day = target_date.strip() if target_date else date.today().isoformat()

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS total FROM employees WHERE employment_status = 'Active';")
        total_active = cursor.fetchone()["total"]

        cursor.execute(
            """
            SELECT status, COUNT(*) AS cnt 
            FROM attendance 
            WHERE date = ? 
            GROUP BY status;
            """,
            (day,),
        )
        status_counts = {r["status"]: r["cnt"] for r in cursor.fetchall()}
        cursor.close()

        present_count = status_counts.get("Present", 0)
        half_day_count = status_counts.get("Half Day", 0)
        on_leave_count = status_counts.get("On Leave", 0)
        recorded_absent = status_counts.get("Absent", 0)
        unrecorded = max(0, total_active - (present_count + half_day_count + on_leave_count + recorded_absent))

        return {
            "total_active_employees": total_active,
            "present": present_count,
            "half_day": half_day_count,
            "on_leave": on_leave_count,
            "recorded_absent": recorded_absent,
            "unrecorded": unrecorded,
        }
    finally:
        conn.close()


def _validate_correction_payload(
    status: str,
    check_in_time: Optional[str],
    check_out_time: Optional[str],
    reason: Optional[str],
):
    status_clean = status.strip() if status else ""
    valid_statuses = ("Present", "Absent", "Half Day", "On Leave")
    if status_clean not in valid_statuses:
        raise AttendanceValidationError(f"Invalid status '{status_clean}'. Must be one of {valid_statuses}.")

    in_clean = validate_time_hhmmss(check_in_time, "Check-In Time")
    out_clean = validate_time_hhmmss(check_out_time, "Check-Out Time")
    if out_clean and not in_clean:
        raise AttendanceValidationError("Check-In time is required when Check-Out time is specified.")
    if in_clean and out_clean and out_clean < in_clean:
        raise AttendanceValidationError("Check-Out time cannot precede Check-In time.")

    reason_clean = reason.strip() if reason else ""
    if len(reason_clean) < 3 or not re.search(r"[A-Za-z0-9]", reason_clean):
        raise AttendanceValidationError(
            "Meaningful explanation is required (minimum 3 alphanumeric characters)."
        )
    if len(reason_clean) > 250:
        raise AttendanceValidationError("Explanation cannot exceed 250 characters.")

    if status_clean in ("Present", "Half Day") and not in_clean:
        raise AttendanceValidationError(f"Check-In time is required when status is '{status_clean}'.")
    if status_clean in ("Absent", "On Leave") and (in_clean or out_clean):
        raise AttendanceValidationError(
            f"Check-In and Check-Out times must be empty when status is '{status_clean}'."
        )
    return status_clean, in_clean, out_clean, reason_clean


def submit_attendance_correction_request(
    actor_session: Optional[UserSession],
    attendance_id: int,
    requested_status: str,
    requested_check_in: Optional[str],
    requested_check_out: Optional[str],
    reason: str,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Allow an authenticated Employee to submit a Pending correction request for their own
    attendance record without mutating attendance directly.
    """
    enforce_permission(
        actor_session,
        PERM_ATTENDANCE_REQUEST_CORRECTION,
        log_denial=True,
        db_path=db_path,
        module="Attendance",
        record_id=str(attendance_id),
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not actor_session or not actor_session.employee_id:
        raise AttendanceValidationError("User account is not linked to an active employee profile.")

    status_clean, in_clean, out_clean, reason_clean = _validate_correction_payload(
        requested_status, requested_check_in, requested_check_out, reason
    )

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, employee_id, date FROM attendance WHERE id = ?;", (attendance_id,))
        att = cur.fetchone()
        if not att:
            raise AttendanceServiceError(f"Attendance record #{attendance_id} not found.")
        if int(att["employee_id"]) != int(actor_session.employee_id):
            raise PermissionDeniedError("Cannot request attendance corrections for another employee.")

        cur.execute(
            "SELECT id FROM attendance_correction_requests WHERE attendance_id = ? AND status = 'Pending';",
            (attendance_id,),
        )
        if cur.fetchone():
            raise AttendanceValidationError(
                f"A Pending correction request already exists for attendance on {att['date']}."
            )

        cur.execute(
            """
            INSERT INTO attendance_correction_requests (
                attendance_id, employee_id, requested_status, requested_check_in, requested_check_out, reason
            )
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (attendance_id, att["employee_id"], status_clean, in_clean, out_clean, reason_clean),
        )
        req_id = cur.lastrowid
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action="ATTENDANCE_CORRECTION_REQUESTED",
            entity_type="ATTENDANCE_CORRECTION_REQUEST",
            record_id=req_id,
            details=(
                f"Employee #{att['employee_id']} requested correction for {att['date']} "
                f"(status={status_clean}, in={in_clean or '-'}, out={out_clean or '-'}): {reason_clean}"
            ),
            outcome="SUCCESS",
            module="Attendance",
        )
        emp_row = cur.execute(
            "SELECT full_name, employee_code FROM employees WHERE id = ?;",
            (att["employee_id"],),
        ).fetchone()
        emp_disp = f"{emp_row['full_name']} ({emp_row['employee_code']})" if emp_row else f"Employee #{att['employee_id']}"
        notify_reviewers(
            "ATTENDANCE_CORRECTION_REQUESTED",
            "Attendance Correction Requested",
            f"{emp_disp} requested an attendance correction for {att['date']} ({status_clean}).",
            related_module="Attendance & Leave",
            related_record_id=f"ATT_REQ:{req_id}",
            event_key=f"att_corr:req:{req_id}",
            exclude_user_id=actor_session.user_id if actor_session else None,
            cursor=cur,
        )
        cur.close()
    return req_id


def list_attendance_correction_requests(
    actor_session: Optional[UserSession],
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List Pending/Reviewed attendance correction requests scoped by role."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        query = """
            SELECT
                r.id, r.attendance_id, r.employee_id, e.employee_code, e.full_name,
                a.date AS attendance_date, a.check_in AS current_check_in, a.check_out AS current_check_out,
                a.status AS current_status, r.requested_status, r.requested_check_in, r.requested_check_out,
                r.reason, r.status, r.reviewed_by, COALESCE(u.username, '') AS reviewer_name,
                r.reviewer_remarks, r.reviewed_at, r.created_at
            FROM attendance_correction_requests r
            JOIN attendance a ON r.attendance_id = a.id
            JOIN employees e ON r.employee_id = e.id
            LEFT JOIN users u ON r.reviewed_by = u.id
            WHERE 1=1
        """
        params: List[Any] = []
        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND r.employee_id = ?"
            params.append(actor_session.employee_id)
        if status and status.strip() and status.strip().title() != "All":
            query += " AND r.status = ?"
            params.append(status.strip().title())
        query += " ORDER BY CASE r.status WHEN 'Pending' THEN 0 ELSE 1 END, r.id DESC;"
        rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def decide_attendance_correction_request(
    actor_session: Optional[UserSession],
    request_id: int,
    approve: bool,
    reviewer_remarks: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Approve or reject a Pending employee attendance correction request (Admin/HR Manager).
    Approval applies validated values atomically via attendance correction workflow.
    """
    enforce_permission(
        actor_session,
        PERM_ATTENDANCE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Attendance",
        record_id=f"REQ-{request_id}",
    )
    remarks_clean = reviewer_remarks.strip() if reviewer_remarks and reviewer_remarks.strip() else ""
    if not approve and len(remarks_clean) < 3:
        raise AttendanceValidationError("Reviewer reason is required when rejecting a correction request.")

    conn = get_connection(db_path=db_path)
    try:
        req = conn.execute(
            "SELECT * FROM attendance_correction_requests WHERE id = ?;",
            (request_id,),
        ).fetchone()
        if not req:
            raise AttendanceServiceError(f"Correction request #{request_id} not found.")
        if req["status"] != "Pending":
            raise AttendanceValidationError(
                f"Correction request #{request_id} is already '{req['status']}' and cannot be re-decided."
            )
    finally:
        conn.close()

    if approve:
        final_note = f"{req['reason']} (Approved request #{request_id}"
        if remarks_clean:
            final_note += f": {remarks_clean}"
        final_note += ")"
        final_note = final_note[:250]
        correct_attendance(
            actor_session,
            req["attendance_id"],
            req["requested_check_in"],
            req["requested_check_out"],
            req["requested_status"],
            notes=final_note,
            db_path=db_path,
        )

    target_status = "Approved" if approve else "Rejected"
    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        actor_uid = actor_session.user_id if actor_session else None
        if actor_uid is not None:
            if not cur.execute("SELECT id FROM users WHERE id = ?;", (actor_uid,)).fetchone():
                actor_uid = None
        cur.execute(
            """
            UPDATE attendance_correction_requests
            SET status = ?, reviewed_by = ?, reviewer_remarks = ?,
                reviewed_at = datetime('now', 'localtime'), updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'Pending';
            """,
            (target_status, actor_uid, remarks_clean or ("Approved." if approve else None), request_id),
        )
        if cur.rowcount != 1:
            raise AttendanceValidationError(f"Correction request #{request_id} was already processed.")
        act_name = "ATTENDANCE_CORRECTION_APPROVED" if approve else "ATTENDANCE_CORRECTION_REJECTED"
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action=act_name,
            entity_type="ATTENDANCE_CORRECTION_REQUEST",
            record_id=request_id,
            details=f"{target_status} attendance correction request #{request_id} (att #{req['attendance_id']}): {remarks_clean or target_status}",
            outcome="SUCCESS",
            module="Attendance",
        )
        att_info = cur.execute("SELECT date FROM attendance WHERE id = ?;", (req["attendance_id"],)).fetchone()
        att_date_disp = att_info["date"] if att_info else f"attendance #{req['attendance_id']}"
        remark_part = f" Remarks: {remarks_clean}" if remarks_clean else ""
        notify_employee(
            req["employee_id"],
            act_name,
            f"Attendance Correction {target_status}",
            f"Your attendance correction request for {att_date_disp} was {target_status}.{remark_part}",
            related_module="Attendance & Leave",
            related_record_id=f"ATT_REQ:{request_id}",
            event_key=f"att_corr:dec:{request_id}:{target_status}",
            cursor=cur,
        )
        cur.close()
    return True
