"""
Payroll Management Service for Employee Management System.

Implements Module 5:
- Precise monetary salary calculations (Gross = Basic + Allowances, Net = Gross - Deductions)
- Decimal precision safeguards against floating-point arithmetic artifacts
- Duplicate payroll generation prevention for the same employee and period
- Pending/Processed -> Paid confirmation workflow with atomic locking
- Permanent Paid lock preventing ordinary status reversal, edits, or deletion
- Printable / exportable formatted salary slip generator (Indian Rupee ₹)
- Role-based authorization (Admin/HR manage per RBAC matrix; Employee views own only)
- Same-transaction audit logging for financial mutations
"""

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.core.currency import format_inr as _shared_format_inr
from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor, log_audit_event, report_application_error
from app.services.rbac import (
    PERM_PAYROLL_MANAGE_ALL,
    PERM_PAYROLL_MARK_PAID,
    PermissionDeniedError,
    enforce_employee_record_access,
    enforce_permission,
)
from app.services.session import UserSession


PAYROLL_STATUS_PENDING = "Pending"
PAYROLL_STATUS_PROCESSED = "Processed"
PAYROLL_STATUS_PAID = "Paid"
ALLOWED_PAYROLL_STATUSES = (
    PAYROLL_STATUS_PENDING,
    PAYROLL_STATUS_PROCESSED,
    PAYROLL_STATUS_PAID,
)


class PayrollServiceError(Exception):
    """Base exception for payroll failures."""
    pass


class PayrollValidationError(PayrollServiceError):
    """Raised on invalid salary inputs, duplicate periods, or immutable Paid lock violations."""
    pass


def _to_decimal(val: Union[int, float, str, Decimal]) -> Decimal:
    """Convert input to 2-decimal rounded Decimal."""
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception as exc:
        raise PayrollValidationError(f"Invalid monetary value: '{val}'.") from exc


def format_inr(amount: Union[int, float, str, Decimal]) -> str:
    """Format monetary amount consistently in Indian Rupees (₹) with Indian comma grouping."""
    try:
        return _shared_format_inr(amount, decimals=2)
    except ValueError as exc:
        raise PayrollValidationError(str(exc)) from exc


def calculate_salary(
    basic_salary: Union[int, float, str],
    allowances: Union[int, float, str] = 0.0,
    deductions: Union[int, float, str] = 0.0,
) -> Dict[str, float]:
    """
    Perform exact 2-decimal arithmetic for payroll breakdown.
    Gross = Basic + Allowances
    Net = Gross - Deductions
    """
    d_basic = _to_decimal(basic_salary)
    d_allowances = _to_decimal(allowances)
    d_deductions = _to_decimal(deductions)

    if d_basic < Decimal("0.00"):
        raise PayrollValidationError("Basic salary cannot be negative.")
    if d_allowances < Decimal("0.00"):
        raise PayrollValidationError("Allowances cannot be negative.")
    if d_deductions < Decimal("0.00"):
        raise PayrollValidationError("Deductions cannot be negative.")

    d_gross = d_basic + d_allowances
    if d_deductions > d_gross:
        raise PayrollValidationError(
            f"Deductions ({d_deductions}) cannot exceed Gross Salary ({d_gross})."
        )
    d_net = d_gross - d_deductions

    return {
        "basic_salary": float(d_basic),
        "allowances": float(d_allowances),
        "deductions": float(d_deductions),
        "gross_salary": float(d_gross),
        "net_salary": float(d_net),
    }


def _row_to_payroll_dict(r: sqlite3.Row) -> Dict[str, Any]:
    """Convert joined SQLite payroll row into canonical dictionary."""
    return {
        "id": r["id"],
        "employee_id": r["employee_id"],
        "employee_code": r["employee_code"],
        "full_name": r["full_name"],
        "department_name": r["department_name"],
        "designation_name": r["designation_name"],
        "month": r["month"],
        "year": r["year"],
        "basic_salary": r["basic_salary"],
        "allowances": r["allowances"],
        "deductions": r["deductions"],
        "gross_salary": r["gross_salary"],
        "net_salary": r["net_salary"],
        "payment_status": r["payment_status"],
        "payment_date": r["payment_date"],
        "generated_by": r["generated_by"],
        "generated_by_name": r["generated_by_name"],
        "paid_at": r["paid_at"],
        "paid_by_user_id": r["paid_by_user_id"],
        "paid_by_name": r["paid_by_name"],
        "payment_reference": r["payment_reference"],
        "remarks": r["remarks"],
        "created_at": r["created_at"],
    }


_PAYROLL_SELECT_SQL = """
    SELECT 
        p.id, p.employee_id, e.employee_code, e.full_name,
        d.name AS department_name, des.name AS designation_name,
        p.month, p.year, p.basic_salary, p.allowances, p.deductions,
        p.gross_salary, p.net_salary, p.payment_status, p.payment_date,
        p.generated_by, COALESCE(u.username, 'System') AS generated_by_name,
        p.paid_at, p.paid_by_user_id, pu.username AS paid_by_name,
        p.payment_reference, p.remarks, p.created_at
    FROM payroll p
    JOIN employees e ON p.employee_id = e.id
    JOIN designations des ON e.designation_id = des.id
    JOIN departments d ON des.department_id = d.id
    LEFT JOIN users u ON p.generated_by = u.id
    LEFT JOIN users pu ON p.paid_by_user_id = pu.id
"""


def process_payroll(
    actor_session: Optional[UserSession],
    employee_id: int,
    month: int,
    year: int,
    allowances: float = 0.0,
    deductions: float = 0.0,
    payment_status: str = PAYROLL_STATUS_PENDING,
    remarks: Optional[str] = None,
    payment_reference: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Process monthly payroll for an employee. Defaults new records to 'Pending'.
    Requires PERM_PAYROLL_MANAGE_ALL.
    """
    enforce_permission(
        actor_session,
        PERM_PAYROLL_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Payroll Management",
        record_id=str(employee_id),
    )

    if not isinstance(month, int) or month < 1 or month > 12:
        raise PayrollValidationError(f"Invalid payroll month '{month}'. Must be between 1 and 12.")
    if not isinstance(year, int) or year < 2000 or year > 2100:
        raise PayrollValidationError(f"Invalid payroll year '{year}'.")

    status_clean = payment_status.strip().title() if payment_status else PAYROLL_STATUS_PENDING
    if status_clean not in ALLOWED_PAYROLL_STATUSES:
        raise PayrollValidationError(
            f"Invalid payment status '{status_clean}'. Must be one of {ALLOWED_PAYROLL_STATUSES}."
        )
    if status_clean == PAYROLL_STATUS_PAID:
        enforce_permission(
            actor_session,
            PERM_PAYROLL_MARK_PAID,
            log_denial=True,
            db_path=db_path,
            module="Payroll Management",
            record_id=f"{employee_id}:{month:02d}/{year}",
        )

    remarks_clean = remarks.strip() if remarks and remarks.strip() else None
    ref_clean = payment_reference.strip() if payment_reference and payment_reference.strip() else None
    if ref_clean and len(ref_clean) > 80:
        raise PayrollValidationError("Payment reference cannot exceed 80 characters.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, full_name, basic_salary, employment_status FROM employees WHERE id = ?;",
            (employee_id,),
        )
        emp = cursor.fetchone()
        if not emp:
            raise PayrollValidationError(f"Employee ID {employee_id} does not exist.")

        cursor.execute(
            "SELECT id FROM payroll WHERE employee_id = ? AND month = ? AND year = ?;",
            (employee_id, month, year),
        )
        if cursor.fetchone():
            dup_msg = (
                f"Payroll for Employee ID {employee_id} ({emp['full_name']}) has already been processed for {month:02d}/{year}."
            )
            log_audit_event(
                actor_session,
                action="DUPLICATE_PAYROLL_REJECTED",
                entity_type="PAYROLL",
                record_id=f"{employee_id}:{month:02d}/{year}",
                details=dup_msg,
                outcome="FAILURE",
                module="Payroll Management",
                severity="WARNING",
                error_category="VALIDATION",
                db_path=db_path,
            )
            raise PayrollValidationError(dup_msg)
        cursor.close()
    finally:
        conn.close()

    calc = calculate_salary(emp["basic_salary"], allowances=allowances, deductions=deductions)

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            actor_uid = actor_session.user_id if actor_session else None
            if actor_uid is not None:
                cursor.execute("SELECT id FROM users WHERE id = ?;", (actor_uid,))
                if not cursor.fetchone():
                    actor_uid = None

            if status_clean == PAYROLL_STATUS_PAID:
                cursor.execute(
                    """
                    INSERT INTO payroll (
                        employee_id, month, year, basic_salary, allowances, deductions,
                        gross_salary, net_salary, payment_status, payment_date, generated_by,
                        paid_at, paid_by_user_id, payment_reference, remarks
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'), ?,
                        datetime('now', 'localtime'), ?, ?, ?
                    );
                    """,
                    (
                        employee_id,
                        month,
                        year,
                        calc["basic_salary"],
                        calc["allowances"],
                        calc["deductions"],
                        calc["gross_salary"],
                        calc["net_salary"],
                        status_clean,
                        actor_uid,
                        actor_uid,
                        ref_clean,
                        remarks_clean,
                    ),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO payroll (
                        employee_id, month, year, basic_salary, allowances, deductions,
                        gross_salary, net_salary, payment_status, payment_date, generated_by,
                        paid_at, paid_by_user_id, payment_reference, remarks
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, NULL, NULL, ?);
                    """,
                    (
                        employee_id,
                        month,
                        year,
                        calc["basic_salary"],
                        calc["allowances"],
                        calc["deductions"],
                        calc["gross_salary"],
                        calc["net_salary"],
                        status_clean,
                        actor_uid,
                        remarks_clean,
                    ),
                )
            payroll_id = cursor.lastrowid
            insert_audit_event_in_cursor(
                cursor,
                actor_session,
                action="GENERATE",
                entity_type="PAYROLL",
                record_id=payroll_id,
                details=(
                    f"Processed payroll #{payroll_id} {month:02d}/{year} for emp #{employee_id}: "
                    f"Net={calc['net_salary']:.2f}, Status={status_clean}"
                ),
                outcome="SUCCESS",
            )
            cursor.close()
        return payroll_id
    except sqlite3.IntegrityError as exc:
        report_application_error(
            actor_session,
            module="Payroll Management",
            action="PAYROLL_CREATE_FAILED",
            exc=exc,
            entity_type="PAYROLL",
            record_id=f"{employee_id}:{month:02d}/{year}",
            db_path=db_path,
        )
        raise PayrollValidationError(f"Payroll record creation failed: {exc}") from exc
    except Exception as exc:
        report_application_error(
            actor_session,
            module="Payroll Management",
            action="PAYROLL_CREATE_FAILED",
            exc=exc,
            entity_type="PAYROLL",
            record_id=f"{employee_id}:{month:02d}/{year}",
            db_path=db_path,
        )
        raise


def mark_payroll_paid(
    actor_session: Optional[UserSession],
    payroll_id: int,
    payment_reference: Optional[str] = None,
    payment_notes: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Permanently mark a Pending/Processed payroll record as Paid inside one atomic transaction.
    Records paid_at, paid_by_user_id, optional payment_reference, and audit log together.
    """
    enforce_permission(
        actor_session,
        PERM_PAYROLL_MARK_PAID,
        log_denial=True,
        db_path=db_path,
        module="Payroll Management",
        record_id=str(payroll_id),
    )

    ref_clean = payment_reference.strip() if payment_reference and payment_reference.strip() else None
    if ref_clean and len(ref_clean) > 80:
        raise PayrollValidationError("Payment reference cannot exceed 80 characters.")

    notes_clean = payment_notes.strip() if payment_notes and payment_notes.strip() else None
    if notes_clean and len(notes_clean) > 250:
        raise PayrollValidationError("Payment notes cannot exceed 250 characters.")

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, employee_id, month, year, net_salary, payment_status, remarks
            FROM payroll
            WHERE id = ?;
            """,
            (payroll_id,),
        )
        row = cursor.fetchone()
        if not row:
            cursor.close()
            raise PayrollServiceError(f"Payroll record ID {payroll_id} not found.")

        if row["payment_status"] == PAYROLL_STATUS_PAID:
            cursor.close()
            raise PayrollValidationError(
                f"Payroll slip #{payroll_id} is already Paid and permanently locked."
            )
        if row["payment_status"] not in (PAYROLL_STATUS_PENDING, PAYROLL_STATUS_PROCESSED):
            cursor.close()
            raise PayrollValidationError(
                f"Cannot mark payroll slip #{payroll_id} as Paid from status '{row['payment_status']}'."
            )

        actor_uid = actor_session.user_id if actor_session else None
        if actor_uid is not None:
            cursor.execute("SELECT id FROM users WHERE id = ?;", (actor_uid,))
            if not cursor.fetchone():
                actor_uid = None

        updated_remarks = row["remarks"]
        if notes_clean:
            updated_remarks = f"{row['remarks']} | Payment Note: {notes_clean}" if row["remarks"] else notes_clean

        cursor.execute(
            """
            UPDATE payroll
            SET payment_status = 'Paid',
                payment_date = datetime('now', 'localtime'),
                paid_at = datetime('now', 'localtime'),
                paid_by_user_id = ?,
                payment_reference = ?,
                remarks = ?
            WHERE id = ? AND payment_status IN ('Pending', 'Processed');
            """,
            (actor_uid, ref_clean, updated_remarks, payroll_id),
        )
        if cursor.rowcount != 1:
            cursor.close()
            raise PayrollValidationError(
                f"Payroll slip #{payroll_id} was already paid or modified concurrently."
            )

        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="MARK_PAID",
            entity_type="PAYROLL",
            record_id=payroll_id,
            details=(
                f"Confirmed payment for payroll #{payroll_id} "
                f"({row['month']:02d}/{row['year']}, Emp #{row['employee_id']}, Net={row['net_salary']:.2f})"
                + (f", Ref={ref_clean}" if ref_clean else "")
            ),
            outcome="SUCCESS",
        )
        cursor.close()

    updated = get_payroll_record(actor_session, payroll_id, db_path=db_path)
    if not updated:
        raise PayrollServiceError(f"Failed to reload updated payroll slip #{payroll_id}.")
    return updated


def update_payroll(
    actor_session: Optional[UserSession],
    payroll_id: int,
    allowances: Optional[float] = None,
    deductions: Optional[float] = None,
    remarks: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Update Pending/Processed payroll allowances/deductions/remarks. Strictly blocked once Paid."""
    enforce_permission(actor_session, PERM_PAYROLL_MANAGE_ALL)

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, basic_salary, allowances, deductions, payment_status, remarks FROM payroll WHERE id = ?;",
            (payroll_id,),
        )
        existing = cursor.fetchone()
        if not existing:
            cursor.close()
            raise PayrollServiceError(f"Payroll record ID {payroll_id} not found.")
        if existing["payment_status"] == PAYROLL_STATUS_PAID:
            cursor.close()
            raise PayrollValidationError(
                f"Payroll slip #{payroll_id} is Paid and permanently locked against editing."
            )

        new_allow = existing["allowances"] if allowances is None else allowances
        new_deduct = existing["deductions"] if deductions is None else deductions
        calc = calculate_salary(existing["basic_salary"], allowances=new_allow, deductions=new_deduct)
        new_remarks = existing["remarks"] if remarks is None else (remarks.strip() or None)

        cursor.execute(
            """
            UPDATE payroll
            SET allowances = ?, deductions = ?, gross_salary = ?, net_salary = ?, remarks = ?
            WHERE id = ? AND payment_status IN ('Pending', 'Processed');
            """,
            (
                calc["allowances"],
                calc["deductions"],
                calc["gross_salary"],
                calc["net_salary"],
                new_remarks,
                payroll_id,
            ),
        )
        if cursor.rowcount != 1:
            cursor.close()
            raise PayrollValidationError("Payroll status changed concurrently and cannot be modified.")

        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="UPDATE",
            entity_type="PAYROLL",
            record_id=payroll_id,
            details=f"Updated unpaid payroll #{payroll_id}: Net={calc['net_salary']:.2f}",
            outcome="SUCCESS",
        )
        cursor.close()

    return get_payroll_record(actor_session, payroll_id, db_path=db_path)


def change_payroll_status(
    actor_session: Optional[UserSession],
    payroll_id: int,
    new_status: str,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Enforce strict status lock: Paid status can never be reverted or changed."""
    enforce_permission(actor_session, PERM_PAYROLL_MANAGE_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT payment_status FROM payroll WHERE id = ?;", (payroll_id,))
        row = cursor.fetchone()
        cursor.close()
        if not row:
            raise PayrollServiceError(f"Payroll record ID {payroll_id} not found.")
        if row["payment_status"] == PAYROLL_STATUS_PAID:
            lock_msg = (
                "Paid payroll records are permanently locked and cannot revert to Pending or another status."
            )
            log_audit_event(
                actor_session,
                action="INVALID_PAYMENT_TRANSITION",
                entity_type="PAYROLL",
                record_id=payroll_id,
                details=f"Rejected status change on locked Paid payroll #{payroll_id} -> '{new_status}'",
                outcome="FAILURE",
                module="Payroll Management",
                severity="WARNING",
                error_category="VALIDATION",
                db_path=db_path,
            )
            raise PayrollValidationError(lock_msg)
    finally:
        conn.close()

    target = new_status.strip().title() if new_status else ""
    if target == PAYROLL_STATUS_PAID:
        mark_payroll_paid(actor_session, payroll_id, db_path=db_path)
        return True
    raise PayrollValidationError(
        f"Direct status change to '{target}' is disallowed. Use Mark Paid to finalize disbursement."
    )


def delete_payroll(
    actor_session: Optional[UserSession],
    payroll_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Delete an unpaid payroll draft. Paid payroll records can never be deleted."""
    enforce_permission(actor_session, PERM_PAYROLL_MANAGE_ALL)

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, payment_status FROM payroll WHERE id = ?;", (payroll_id,))
        row = cursor.fetchone()
        if not row:
            cursor.close()
            raise PayrollServiceError(f"Payroll record ID {payroll_id} not found.")
        if row["payment_status"] == PAYROLL_STATUS_PAID:
            cursor.close()
            raise PayrollValidationError(
                f"Payroll slip #{payroll_id} is Paid and permanently locked against deletion."
            )
        cursor.execute("DELETE FROM payroll WHERE id = ? AND payment_status != 'Paid';", (payroll_id,))
        insert_audit_event_in_cursor(
            cursor,
            actor_session,
            action="DELETE",
            entity_type="PAYROLL",
            record_id=payroll_id,
            details=f"Deleted unpaid payroll draft #{payroll_id} (prior status={row['payment_status']})",
            outcome="SUCCESS",
        )
        cursor.close()
    return True


def list_payroll(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List payroll records according to role access and optional period/status filters."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = _PAYROLL_SELECT_SQL + " WHERE 1=1"
        params: List[Any] = []

        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND p.employee_id = ? AND p.payment_status = ?"
            params.extend([actor_session.employee_id, PAYROLL_STATUS_PAID])
            if status and status.strip() and status.strip().title() not in ("All", PAYROLL_STATUS_PAID):
                return []
        elif employee_id is not None:
            query += " AND p.employee_id = ?"
            params.append(employee_id)

        if month is not None:
            query += " AND p.month = ?"
            params.append(month)
        if year is not None:
            query += " AND p.year = ?"
            params.append(year)
        if actor_session.role != "Employee" and status and status.strip() and status.strip().title() != "All":
            query += " AND p.payment_status = ?"
            params.append(status.strip().title())

        query += " ORDER BY p.year DESC, p.month DESC, e.employee_code ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()
        return [_row_to_payroll_dict(r) for r in rows]
    finally:
        conn.close()


def get_payroll_record(
    actor_session: Optional[UserSession],
    payroll_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve a single payroll record, enforcing employee ownership/RBAC."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(_PAYROLL_SELECT_SQL + " WHERE p.id = ?;", (payroll_id,))
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None

        enforce_employee_record_access(actor_session, row["employee_id"])
        if actor_session.role == "Employee" and row["payment_status"] != PAYROLL_STATUS_PAID:
            log_audit_event(
                actor_session,
                action="PERMISSION_DENIED",
                entity_type="PAYROLL",
                record_id=payroll_id,
                details=f"Blocked Employee '{actor_session.username}' from viewing unpaid payroll #{payroll_id} ({row['payment_status']}).",
                outcome="DENIED",
                module="Payroll Management",
                severity="WARNING",
                error_category="RBAC",
                db_path=db_path,
            )
            raise PermissionDeniedError("Unpaid or Pending payroll slips are not accessible to Employees.")
        return _row_to_payroll_dict(row)
    finally:
        conn.close()


def generate_salary_slip_text(
    actor_session: Optional[UserSession],
    payroll_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> str:
    """Generate printable salary slip formatted in INR (read-only snapshot)."""
    record = get_payroll_record(actor_session, payroll_id, db_path=db_path)
    if not record:
        raise PayrollServiceError(f"Payroll record ID {payroll_id} not found.")

    month_names = [
        "", "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    month_label = month_names[record["month"]]

    if record["payment_status"] == PAYROLL_STATUS_PAID:
        paid_at_str = record.get("paid_at") or record.get("payment_date") or "Unavailable (Historical)"
        paid_by_str = record.get("paid_by_name") or "Unavailable (Historical)"
        ref_str = record.get("payment_reference") or "N/A"
        payment_section = (
            f"  Paid Timestamp:   {paid_at_str}\n"
            f"  Paid By:          {paid_by_str}\n"
            f"  Payment Ref:      {ref_str}\n"
            f"  Record Lock:      PERMANENTLY LOCKED (Paid)"
        )
    else:
        payment_section = (
            f"  Payment Date:     Not Paid Yet ({record['payment_status']})\n"
            f"  Paid By:          Pending Disbursement Confirmation"
        )

    slip = f"""
================================================================================
                       EMPLOYEE MANAGEMENT SYSTEM
                          OFFICIAL SALARY SLIP
================================================================================
  Slip ID:          #{record['id']}
  Pay Period:       {month_label} {record['year']}
  Employee Code:    {record['employee_code']}
  Employee Name:    {record['full_name']}
  Department:       {record['department_name']}
  Designation:      {record['designation_name']}
  Status:           {record['payment_status']}
{payment_section}
--------------------------------------------------------------------------------
  EARNINGS (INR)                            DEDUCTIONS (INR)
--------------------------------------------------------------------------------
  Basic Salary:     {format_inr(record['basic_salary']):>15}       Deductions:       {format_inr(record['deductions']):>15}
  Allowances:       {format_inr(record['allowances']):>15}
--------------------------------------------------------------------------------
  GROSS EARNINGS:   {format_inr(record['gross_salary']):>15}
  TOTAL DEDUCTIONS: {format_inr(record['deductions']):>15}
--------------------------------------------------------------------------------
  NET PAYABLE:      {format_inr(record['net_salary']):>15}
================================================================================
  Processed By:     {record['generated_by_name']}
  Created On:       {record['created_at']}
  Remarks:          {record['remarks'] or 'None'}
================================================================================
"""
    return slip


def export_payslip_text(
    actor_session: Optional[UserSession],
    payroll_id: int,
    output_path: Union[str, Path],
    db_path: Optional[Union[str, Path]] = None,
) -> str:
    """Export an authorized INR salary slip to UTF-8 text and log audit event."""
    slip_text = generate_salary_slip_text(actor_session, payroll_id, db_path=db_path)
    out_obj = Path(output_path)
    try:
        out_obj.parent.mkdir(parents=True, exist_ok=True)
        out_obj.write_text(slip_text, encoding="utf-8")
        log_audit_event(
            actor_session,
            action="PAYSLIP_EXPORT",
            entity_type="PAYROLL",
            record_id=payroll_id,
            details=f"Exported INR salary slip #{payroll_id} to '{out_obj.name}'",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return str(out_obj)
    except Exception as exc:
        log_audit_event(
            actor_session,
            action="PAYSLIP_EXPORT",
            entity_type="PAYROLL",
            record_id=payroll_id,
            details=f"Failed to export salary slip #{payroll_id}: {exc}",
            outcome="FAILURE",
            db_path=db_path,
        )
        raise PayrollServiceError(f"Failed to save salary slip: {exc}") from exc
