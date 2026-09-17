"""
Employee Management Service for Employee Management System.

Implements Module 2:
- Full employee CRUD with field validations (code, email, phone, joining date, salary)
- Status management (Active / Inactive deactivation and reactivation)
- Department derivation through linked designation
- Role-based authorization (Admin/HR Manager manage all; Employee views self only)
- Audit log recording on all state modifications
"""

from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event
from app.services.rbac import (
    PERM_EMPLOYEE_EDIT_SALARY,
    PERM_EMPLOYEE_MANAGE_ALL,
    PERM_EMPLOYEE_VIEW_SELF,
    PERM_PROFILE_EDIT_SELF,
    PermissionDeniedError,
    can_access_employee_record,
    enforce_active_user_account,
    enforce_employee_record_access,
    enforce_permission,
    has_permission,
)
from app.services.session import UserSession


class EmployeeServiceError(Exception):
    """Base exception for employee service failures."""
    pass


class ValidationError(EmployeeServiceError):
    """Raised when employee data violates validation rules."""
    pass


EMAIL_REGEX = re.compile(r"^[\w\.-]+@[\w\.-]+\.\w+$")
PHONE_REGEX = re.compile(r"^\d{10}$")
FULL_NAME_REGEX = re.compile(r"^[A-Za-z]{2,}(?: [A-Za-z]+)*$")
DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_and_validate_full_name(full_name: Optional[str]) -> str:
    """Validate and normalize an employee's proper alphabetic full name."""
    raw = re.sub(r"\s+", " ", full_name.strip()) if full_name else ""
    if not raw:
        raise ValidationError("Full name cannot be blank.")
    if len(raw) < 3:
        raise ValidationError("Please enter a proper full name (at least 3 letters).")
    if len(raw) > 100:
        raise ValidationError("Full name cannot exceed 100 characters.")
    if not FULL_NAME_REGEX.match(raw):
        raise ValidationError(
            "Full name must contain only alphabetic characters (A-Z) and spaces; numbers and special characters are not allowed."
        )
    if len(set(raw.replace(" ", "").lower())) < 2:
        raise ValidationError("Please enter a valid proper full name.")
    if raw.islower() or raw.isupper():
        return raw.title()
    return raw


def _validate_phone(phone: Optional[str]) -> Optional[str]:
    """Validate optional employee mobile number: strictly 10 numeric digits when provided."""
    phone_clean = str(phone).strip() if phone is not None else ""
    if not phone_clean:
        return None
    if not PHONE_REGEX.match(phone_clean):
        raise ValidationError(
            "Mobile number must be exactly 10 numeric digits (0-9 only, no letters or special characters)."
        )
    return phone_clean


def _validate_date_string(date_str: str, field_name: str = "Date") -> None:
    """Validate YYYY-MM-DD format and actual calendar validity."""
    if not date_str or not DATE_REGEX.match(date_str.strip()):
        raise ValidationError(f"{field_name} must follow YYYY-MM-DD format.")
    try:
        datetime.strptime(date_str.strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(f"{field_name} '{date_str}' is not a valid calendar date.") from exc


def create_employee(
    actor_session: Optional[UserSession],
    employee_code: str,
    full_name: str,
    date_of_joining: str,
    designation_id: int,
    basic_salary: float,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    employment_status: str = "Active",
    expected_department_id: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Create a new employee record.
    Requires PERM_EMPLOYEE_MANAGE_ALL (Admin or HR Manager).
    """
    enforce_permission(actor_session, PERM_EMPLOYEE_MANAGE_ALL)

    code_clean = employee_code.strip().upper() if employee_code else ""
    if not code_clean:
        raise ValidationError("Employee code cannot be blank.")
    if len(code_clean) > 20:
        raise ValidationError("Employee code cannot exceed 20 characters.")

    name_clean = _normalize_and_validate_full_name(full_name)

    _validate_date_string(date_of_joining, "Date of joining")

    if not isinstance(designation_id, int) or designation_id <= 0:
        raise ValidationError("A valid designation must be selected.")

    try:
        salary_val = float(basic_salary)
        if salary_val < 0:
            raise ValidationError("Basic salary cannot be negative.")
        salary_val = round(salary_val, 2)
    except (ValueError, TypeError) as exc:
        raise ValidationError("Basic salary must be a valid non-negative number.") from exc

    email_clean = email.strip().lower() if email and email.strip() else None
    if email_clean and not EMAIL_REGEX.match(email_clean):
        raise ValidationError(f"Email format '{email_clean}' is invalid.")

    phone_clean = _validate_phone(phone)

    status_clean = employment_status.strip().title() if employment_status else "Active"
    if status_clean not in ("Active", "Inactive"):
        raise ValidationError("Employment status must be 'Active' or 'Inactive'.")

    # Verify designation exists (and matches expected department if supplied)
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, department_id FROM designations WHERE id = ?;", (designation_id,))
        desig_row = cursor.fetchone()
        if not desig_row:
            raise ValidationError(f"Selected designation ID {designation_id} does not exist.")
        if expected_department_id is not None and desig_row["department_id"] != expected_department_id:
            raise ValidationError("Selected designation does not belong to the chosen department.")
        cursor.close()
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO employees (employee_code, full_name, email, phone, date_of_joining, designation_id, basic_salary, employment_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (code_clean, name_clean, email_clean, phone_clean, date_of_joining.strip(), designation_id, salary_val, status_clean),
            )
            emp_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="EMPLOYEE",
            record_id=emp_id,
            details=f"Created employee {code_clean} ({name_clean})",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return emp_id
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        log_audit_event(
            actor_session,
            action="EMPLOYEE_OP_FAILED",
            entity_type="EMPLOYEE",
            record_id=code_clean,
            details=f"Employee create rejected for code '{code_clean}': {exc}",
            outcome="FAILURE",
            module="Employee Management",
            severity="WARNING",
            error_category="VALIDATION",
            db_path=db_path,
        )
        if "employee_code" in err_msg:
            raise ValidationError(f"Employee code '{code_clean}' is already assigned to another employee.") from exc
        if "email" in err_msg:
            raise ValidationError(f"Email address '{email_clean}' is already registered.") from exc
        raise ValidationError(f"Database constraint violation: {exc}") from exc


def list_employees(
    actor_session: Optional[UserSession],
    search: Optional[str] = None,
    department_id: Optional[int] = None,
    designation_id: Optional[int] = None,
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    List employees based on actor role and optional search/filter criteria.
    - Admin/HR Manager: lists all matching employees.
    - Employee: returns only own profile record.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                employee_id, employee_code, full_name, email, phone, date_of_joining,
                basic_salary, employment_status, designation_id, designation_code, designation_name,
                department_id, department_code, department_name, created_at, updated_at
            FROM v_employee_details
            WHERE 1=1
        """
        params: List[Any] = []

        # If standard employee, restrict strictly to own linked record
        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND employee_id = ?"
            params.append(actor_session.employee_id)
        else:
            # Filters applicable to Admin / HR Manager
            if department_id is not None:
                query += " AND department_id = ?"
                params.append(department_id)
            if designation_id is not None:
                query += " AND designation_id = ?"
                params.append(designation_id)
            if status and status.strip():
                query += " AND employment_status = ?"
                params.append(status.strip().title())
            if search and search.strip():
                term = f"%{search.strip()}%"
                query += (
                    " AND (employee_code LIKE ? OR full_name LIKE ? OR email LIKE ? "
                    "OR phone LIKE ? OR department_name LIKE ? OR designation_name LIKE ?)"
                )
                params.extend([term, term, term, term, term, term])

        query += " ORDER BY employee_code ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        results = []
        for r in rows:
            results.append({
                "employee_id": r["employee_id"],
                "employee_code": r["employee_code"],
                "full_name": r["full_name"],
                "email": r["email"],
                "phone": r["phone"],
                "date_of_joining": r["date_of_joining"],
                "basic_salary": r["basic_salary"],
                "employment_status": r["employment_status"],
                "designation_id": r["designation_id"],
                "designation_code": r["designation_code"],
                "designation_name": r["designation_name"],
                "department_id": r["department_id"],
                "department_code": r["department_code"],
                "department_name": r["department_name"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return results
    finally:
        conn.close()


def get_employee(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve full employee details, validating ownership for Employees."""
    enforce_employee_record_access(actor_session, employee_id)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 
                employee_id, employee_code, full_name, email, phone, date_of_joining,
                basic_salary, employment_status, designation_id, designation_code, designation_name,
                department_id, department_code, department_name, created_at, updated_at
            FROM v_employee_details
            WHERE employee_id = ?;
            """,
            (employee_id,),
        )
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None
        return {
            "employee_id": row["employee_id"],
            "employee_code": row["employee_code"],
            "full_name": row["full_name"],
            "email": row["email"],
            "phone": row["phone"],
            "date_of_joining": row["date_of_joining"],
            "basic_salary": row["basic_salary"],
            "employment_status": row["employment_status"],
            "designation_id": row["designation_id"],
            "designation_code": row["designation_code"],
            "designation_name": row["designation_name"],
            "department_id": row["department_id"],
            "department_code": row["department_code"],
            "department_name": row["department_name"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def update_employee(
    actor_session: Optional[UserSession],
    employee_id: int,
    full_name: str,
    date_of_joining: str,
    designation_id: int,
    basic_salary: float,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    employment_status: Optional[str] = None,
    expected_department_id: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Update employee details. Requires PERM_EMPLOYEE_MANAGE_ALL."""
    enforce_permission(actor_session, PERM_EMPLOYEE_MANAGE_ALL)

    name_clean = _normalize_and_validate_full_name(full_name)

    _validate_date_string(date_of_joining, "Date of joining")

    if not isinstance(designation_id, int) or designation_id <= 0:
        raise ValidationError("Valid designation must be specified.")

    try:
        salary_val = float(basic_salary)
        if salary_val < 0:
            raise ValidationError("Basic salary cannot be negative.")
        salary_val = round(salary_val, 2)
    except (ValueError, TypeError) as exc:
        raise ValidationError("Basic salary must be a valid non-negative number.") from exc

    email_clean = email.strip().lower() if email and email.strip() else None
    if email_clean and not EMAIL_REGEX.match(email_clean):
        raise ValidationError("Invalid email format.")

    phone_clean = _validate_phone(phone)

    status_clean = None
    if employment_status:
        status_clean = employment_status.strip().title()
        if status_clean not in ("Active", "Inactive"):
            raise ValidationError("Status must be 'Active' or 'Inactive'.")

    # Verify designation exists (and matches expected department if supplied) & check salary lock for non-Admin
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, basic_salary FROM employees WHERE id = ?;", (employee_id,))
        emp_existing = cursor.fetchone()
        if not emp_existing:
            raise EmployeeServiceError(f"Employee ID {employee_id} not found.")
        if abs(float(salary_val) - float(emp_existing["basic_salary"])) > 1e-6:
            enforce_permission(
                actor_session,
                PERM_EMPLOYEE_EDIT_SALARY,
                log_denial=True,
                db_path=db_path,
                module="Employee Management",
                record_id=str(employee_id),
            )
        cursor.execute("SELECT id, department_id FROM designations WHERE id = ?;", (designation_id,))
        desig_row = cursor.fetchone()
        if not desig_row:
            raise ValidationError(f"Designation ID {designation_id} does not exist.")
        if expected_department_id is not None and desig_row["department_id"] != expected_department_id:
            raise ValidationError("Selected designation does not belong to the chosen department.")
        cursor.close()
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            if status_clean:
                cursor.execute(
                    """
                    UPDATE employees 
                    SET full_name = ?, email = ?, phone = ?, date_of_joining = ?,
                        designation_id = ?, basic_salary = ?, employment_status = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE id = ?;
                    """,
                    (name_clean, email_clean, phone_clean, date_of_joining.strip(), designation_id, salary_val, status_clean, employee_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE employees 
                    SET full_name = ?, email = ?, phone = ?, date_of_joining = ?,
                        designation_id = ?, basic_salary = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE id = ?;
                    """,
                    (name_clean, email_clean, phone_clean, date_of_joining.strip(), designation_id, salary_val, employee_id),
                )
            affected = cursor.rowcount
            cursor.close()

        if affected == 0:
            raise EmployeeServiceError(f"Employee ID {employee_id} not found.")

        log_audit_event(
            actor_session,
            action="UPDATE",
            entity_type="EMPLOYEE",
            record_id=employee_id,
            details=f"Updated details for employee ID {employee_id} ({name_clean})",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return True
    except sqlite3.IntegrityError as exc:
        log_audit_event(
            actor_session,
            action="EMPLOYEE_OP_FAILED",
            entity_type="EMPLOYEE",
            record_id=employee_id,
            details=f"Employee update constraint violation for ID #{employee_id}: {exc}",
            outcome="FAILURE",
            module="Employee Management",
            severity="WARNING",
            error_category="VALIDATION",
            db_path=db_path,
        )
        raise ValidationError(f"Constraint violation: {exc}") from exc


def update_own_profile(
    actor_session: Optional[UserSession],
    email: Optional[str] = None,
    phone: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Allow an authenticated Employee to update strictly their own contact email and mobile phone.
    Salary, employee code, full name, department, designation, status, and role are immutable here.
    """
    enforce_permission(
        actor_session,
        PERM_PROFILE_EDIT_SELF,
        log_denial=True,
        db_path=db_path,
        module="Employee Management",
        record_id="SELF_PROFILE",
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not actor_session or not actor_session.employee_id:
        raise ValidationError("Your account is not linked to an active employee profile.")

    emp_id = int(actor_session.employee_id)
    email_clean = email.strip().lower() if email and email.strip() else None
    if email_clean and not EMAIL_REGEX.match(email_clean):
        raise ValidationError("Invalid email format.")
    phone_clean = _validate_phone(phone)

    try:
        with transaction(db_path=db_path) as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, email, phone FROM employees WHERE id = ?;", (emp_id,))
            existing = cur.fetchone()
            if not existing:
                raise EmployeeServiceError("Linked employee record not found.")

            cur.execute(
                """
                UPDATE employees
                SET email = ?, phone = ?, updated_at = datetime('now', 'localtime')
                WHERE id = ?;
                """,
                (email_clean, phone_clean, emp_id),
            )
            cur.close()
    except sqlite3.IntegrityError as exc:
        raise ValidationError(f"Email '{email_clean}' is already in use by another employee.") from exc

    log_audit_event(
        actor_session,
        action="PROFILE_UPDATED",
        entity_type="EMPLOYEE",
        record_id=emp_id,
        details=f"Employee #{emp_id} updated own contact details (email={email_clean or '-'}, phone={phone_clean or '-'}).",
        outcome="SUCCESS",
        module="Employee Management",
        db_path=db_path,
    )
    return get_employee(actor_session, emp_id, db_path=db_path) or {}


def deactivate_employee(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Soft-deactivate employee (sets status to 'Inactive'). Preferred over hard delete."""
    enforce_permission(actor_session, PERM_EMPLOYEE_MANAGE_ALL)

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE employees SET employment_status = 'Inactive', updated_at = datetime('now', 'localtime') WHERE id = ?;",
            (employee_id,),
        )
        affected = cursor.rowcount
        cursor.close()

    if affected == 0:
        raise EmployeeServiceError(f"Employee ID {employee_id} not found.")

    log_audit_event(
        actor_session,
        action="DEACTIVATE",
        entity_type="EMPLOYEE",
        record_id=employee_id,
        details=f"Deactivated employee ID {employee_id}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def reactivate_employee(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Reactivate an Inactive employee."""
    enforce_permission(actor_session, PERM_EMPLOYEE_MANAGE_ALL)

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE employees SET employment_status = 'Active', updated_at = datetime('now', 'localtime') WHERE id = ?;",
            (employee_id,),
        )
        affected = cursor.rowcount
        cursor.close()

    if affected == 0:
        raise EmployeeServiceError(f"Employee ID {employee_id} not found.")

    log_audit_event(
        actor_session,
        action="REACTIVATE",
        entity_type="EMPLOYEE",
        record_id=employee_id,
        details=f"Reactivated employee ID {employee_id}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def delete_employee(
    actor_session: Optional[UserSession],
    employee_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Hard delete employee record.
    Strictly blocked if historical records (attendance, leaves, payroll, tasks) exist.
    """
    enforce_permission(actor_session, PERM_EMPLOYEE_MANAGE_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        # Check active operational references
        cursor.execute("SELECT COUNT(*) AS cnt FROM attendance WHERE employee_id = ?;", (employee_id,))
        if cursor.fetchone()["cnt"] > 0:
            raise ValidationError("Cannot delete employee: Attendance history exists. Deactivate the employee instead.")

        cursor.execute("SELECT COUNT(*) AS cnt FROM leaves WHERE employee_id = ?;", (employee_id,))
        if cursor.fetchone()["cnt"] > 0:
            raise ValidationError("Cannot delete employee: Leave records exist. Deactivate the employee instead.")

        cursor.execute("SELECT COUNT(*) AS cnt FROM payroll WHERE employee_id = ?;", (employee_id,))
        if cursor.fetchone()["cnt"] > 0:
            raise ValidationError("Cannot delete employee: Payroll history exists. Deactivate the employee instead.")

        cursor.execute("SELECT COUNT(*) AS cnt FROM tasks WHERE assigned_to = ?;", (employee_id,))
        if cursor.fetchone()["cnt"] > 0:
            raise ValidationError("Cannot delete employee: Tasks are assigned to this employee. Deactivate the employee instead.")
        cursor.close()
    finally:
        conn.close()

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM employees WHERE id = ?;", (employee_id,))
        affected = cursor.rowcount
        cursor.close()

    if affected == 0:
        raise EmployeeServiceError(f"Employee ID {employee_id} not found.")

    log_audit_event(
        actor_session,
        action="DELETE",
        entity_type="EMPLOYEE",
        record_id=employee_id,
        details=f"Hard-deleted employee ID {employee_id}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True
