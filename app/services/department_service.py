"""
Department & Designation Service for Employee Management System.

Implements Module 6:
- Department CRUD operations with name uniqueness validation
- Designation CRUD operations with department referential integrity
- Safe deletion validation preventing cascading reference breakage
- Role-based authorization (Admin and HR Manager manage; Employee views)
- Audit log generation for all mutating actions
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event
from app.services.rbac import (
    PERM_DEPT_MANAGE,
    PERM_DEPT_VIEW,
    PERM_DESIG_MANAGE,
    PERM_DESIG_VIEW,
    PermissionDeniedError,
    enforce_permission,
)
from app.services.session import UserSession


class DepartmentServiceError(Exception):
    """Base exception for department service failures."""
    pass


class ValidationError(DepartmentServiceError):
    """Raised when user input violates validation constraints."""
    pass



def create_department(
    actor_session: Optional[UserSession],
    name: str,
    description: Optional[str] = None,
    department_code: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """
    Create a new department with a required unique department_code and name.
    Requires PERM_DEPT_MANAGE.
    """
    enforce_permission(actor_session, PERM_DEPT_MANAGE)

    code_clean = department_code.strip().upper() if department_code else ""
    if not code_clean:
        raise ValidationError("Department code cannot be blank.")
    if len(code_clean) > 20:
        raise ValidationError("Department code cannot exceed 20 characters.")

    name_clean = name.strip() if name else ""
    if not name_clean:
        raise ValidationError("Department name cannot be blank.")
    if len(name_clean) > 100:
        raise ValidationError("Department name cannot exceed 100 characters.")

    desc_clean = description.strip() if description else None

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO departments (department_code, name, description) VALUES (?, ?, ?);",
                (code_clean, name_clean, desc_clean),
            )
            dept_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="DEPARTMENT",
            record_id=dept_id,
            details=f"Created department [{code_clean}] '{name_clean}'",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return dept_id
    except sqlite3.IntegrityError as exc:
        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="DEPARTMENT",
            details=f"Failed duplicate department [{code_clean}] '{name_clean}'",
            outcome="FAILURE",
            db_path=db_path,
        )
        err_msg = str(exc).lower()
        if "department_code" in err_msg:
            raise ValidationError(f"Department code '{code_clean}' is already assigned to another department.") from exc
        raise ValidationError(f"A department named '{name_clean}' already exists.") from exc


def list_departments(
    actor_session: Optional[UserSession],
    search: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """
    List all departments with linked designation counts and employee counts.
    Requires PERM_DEPT_VIEW.
    """
    enforce_permission(actor_session, PERM_DEPT_VIEW)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                d.id, 
                d.department_code,
                d.name, 
                d.description, 
                d.created_at,
                COUNT(DISTINCT des.id) AS designation_count,
                COUNT(DISTINCT e.id) AS employee_count
            FROM departments d
            LEFT JOIN designations des ON d.id = des.department_id
            LEFT JOIN employees e ON des.id = e.designation_id
            WHERE 1=1
        """
        params: List[Any] = []
        if search and search.strip():
            query += " AND (d.department_code LIKE ? OR d.name LIKE ? OR d.description LIKE ?)"
            term = f"%{search.strip()}%"
            params.extend([term, term, term])

        query += " GROUP BY d.id ORDER BY d.name ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        return [
            {
                "id": r["id"],
                "department_code": r["department_code"],
                "name": r["name"],
                "description": r["description"],
                "created_at": r["created_at"],
                "designation_count": r["designation_count"],
                "employee_count": r["employee_count"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def get_department(
    actor_session: Optional[UserSession],
    dept_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve a single department by ID."""
    enforce_permission(actor_session, PERM_DEPT_VIEW)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, department_code, name, description, created_at FROM departments WHERE id = ?;",
            (dept_id,),
        )
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None
        return {
            "id": row["id"],
            "department_code": row["department_code"],
            "name": row["name"],
            "description": row["description"],
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def update_department(
    actor_session: Optional[UserSession],
    dept_id: int,
    name: str,
    description: Optional[str] = None,
    department_code: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Update department code, name, and description."""
    enforce_permission(actor_session, PERM_DEPT_MANAGE)

    name_clean = name.strip() if name else ""
    if not name_clean:
        raise ValidationError("Department name cannot be blank.")
    if len(name_clean) > 100:
        raise ValidationError("Department name cannot exceed 100 characters.")

    code_clean: Optional[str] = None
    update_code = False
    if department_code is not None:
        code_clean = department_code.strip().upper()
        if not code_clean:
            raise ValidationError("Department code cannot be blank.")
        if len(code_clean) > 20:
            raise ValidationError("Department code cannot exceed 20 characters.")
        update_code = True

    desc_clean = description.strip() if description else None

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            if update_code:
                cursor.execute(
                    "UPDATE departments SET department_code = ?, name = ?, description = ? WHERE id = ?;",
                    (code_clean, name_clean, desc_clean, dept_id),
                )
            else:
                cursor.execute(
                    "UPDATE departments SET name = ?, description = ? WHERE id = ?;",
                    (name_clean, desc_clean, dept_id),
                )
            affected = cursor.rowcount
            cursor.close()

        if affected == 0:
            raise DepartmentServiceError(f"Department ID {dept_id} not found.")

        log_audit_event(
            actor_session,
            action="UPDATE",
            entity_type="DEPARTMENT",
            record_id=dept_id,
            details=f"Updated department '{name_clean}'" + (f" (Code: {code_clean})" if update_code else ""),
            outcome="SUCCESS",
            db_path=db_path,
        )
        return True
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        if "department_code" in err_msg:
            raise ValidationError(f"Department code '{code_clean}' is already assigned to another department.") from exc
        raise ValidationError(f"A department named '{name_clean}' already exists.") from exc


def delete_department(
    actor_session: Optional[UserSession],
    dept_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Safely delete a department.
    Fails if any designations reference it.
    """
    enforce_permission(actor_session, PERM_DEPT_MANAGE)

    # Pre-check designations count for understandable error feedback
    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS cnt FROM designations WHERE department_id = ?;", (dept_id,))
        count = cursor.fetchone()["cnt"]
        cursor.close()
        if count > 0:
            raise ValidationError(
                f"Cannot delete department ID {dept_id}: It has {count} active designation(s) referencing it."
            )
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM departments WHERE id = ?;", (dept_id,))
            affected = cursor.rowcount
            cursor.close()

        if affected == 0:
            raise DepartmentServiceError(f"Department ID {dept_id} not found.")

        log_audit_event(
            actor_session,
            action="DELETE",
            entity_type="DEPARTMENT",
            record_id=dept_id,
            details="Deleted department",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return True
    except sqlite3.IntegrityError as exc:
        raise ValidationError("Cannot delete department due to active references.") from exc



def create_designation(
    actor_session: Optional[UserSession],
    department_id: int,
    name: str,
    description: Optional[str] = None,
    designation_code: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Create a new designation with a required unique designation_code in a department."""
    enforce_permission(actor_session, PERM_DESIG_MANAGE)

    code_clean = designation_code.strip().upper() if designation_code else ""
    if not code_clean:
        raise ValidationError("Designation code cannot be blank.")
    if len(code_clean) > 20:
        raise ValidationError("Designation code cannot exceed 20 characters.")

    name_clean = name.strip() if name else ""
    if not name_clean:
        raise ValidationError("Designation name cannot be blank.")
    if not isinstance(department_id, int) or department_id <= 0:
        raise ValidationError("Valid Department ID is required.")

    desc_clean = description.strip() if description else None

    dept = get_department(actor_session, department_id, db_path=db_path)
    if not dept:
        raise ValidationError(f"Referenced Department ID {department_id} does not exist.")

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO designations (designation_code, department_id, name, description) VALUES (?, ?, ?, ?);",
                (code_clean, department_id, name_clean, desc_clean),
            )
            desig_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="DESIGNATION",
            record_id=desig_id,
            details=f"Created designation [{code_clean}] '{name_clean}' in department {dept['name']}",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return desig_id
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        if "designation_code" in err_msg:
            raise ValidationError(f"Designation code '{code_clean}' is already assigned to another designation.") from exc
        raise ValidationError(
            f"A designation named '{name_clean}' already exists in department '{dept['name']}'."
        ) from exc


def list_designations(
    actor_session: Optional[UserSession],
    department_id: Optional[int] = None,
    search: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List designations, optionally filtered by department or search query."""
    enforce_permission(actor_session, PERM_DESIG_VIEW)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                d.id, 
                d.designation_code,
                d.department_id, 
                dept.department_code AS department_code,
                dept.name AS department_name,
                d.name, 
                d.description, 
                d.created_at,
                COUNT(e.id) AS employee_count
            FROM designations d
            JOIN departments dept ON d.department_id = dept.id
            LEFT JOIN employees e ON d.id = e.designation_id
            WHERE 1=1
        """
        params: List[Any] = []
        if department_id is not None:
            query += " AND d.department_id = ?"
            params.append(department_id)
        if search and search.strip():
            query += " AND (d.designation_code LIKE ? OR d.name LIKE ? OR dept.name LIKE ? OR dept.department_code LIKE ?)"
            term = f"%{search.strip()}%"
            params.extend([term, term, term, term])

        query += " GROUP BY d.id ORDER BY dept.name ASC, d.name ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        return [
            {
                "id": r["id"],
                "designation_code": r["designation_code"],
                "department_id": r["department_id"],
                "department_code": r["department_code"],
                "department_name": r["department_name"],
                "name": r["name"],
                "description": r["description"],
                "created_at": r["created_at"],
                "employee_count": r["employee_count"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def get_designation(
    actor_session: Optional[UserSession],
    desig_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve a single designation by ID."""
    enforce_permission(actor_session, PERM_DESIG_VIEW)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT d.id, d.designation_code, d.department_id, dept.department_code AS department_code,
                   dept.name AS department_name, d.name, d.description, d.created_at
            FROM designations d
            JOIN departments dept ON d.department_id = dept.id
            WHERE d.id = ?;
            """,
            (desig_id,),
        )
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None
        return {
            "id": row["id"],
            "designation_code": row["designation_code"],
            "department_id": row["department_id"],
            "department_code": row["department_code"],
            "department_name": row["department_name"],
            "name": row["name"],
            "description": row["description"],
            "created_at": row["created_at"],
        }
    finally:
        conn.close()


def update_designation(
    actor_session: Optional[UserSession],
    desig_id: int,
    department_id: int,
    name: str,
    description: Optional[str] = None,
    designation_code: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Update designation code, name, and department association."""
    enforce_permission(actor_session, PERM_DESIG_MANAGE)

    name_clean = name.strip() if name else ""
    if not name_clean:
        raise ValidationError("Designation name cannot be blank.")

    code_clean: Optional[str] = None
    update_code = False
    if designation_code is not None:
        code_clean = designation_code.strip().upper()
        if not code_clean:
            raise ValidationError("Designation code cannot be blank.")
        if len(code_clean) > 20:
            raise ValidationError("Designation code cannot exceed 20 characters.")
        update_code = True

    dept = get_department(actor_session, department_id, db_path=db_path)
    if not dept:
        raise ValidationError(f"Target department ID {department_id} does not exist.")

    desc_clean = description.strip() if description else None

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            if update_code:
                cursor.execute(
                    "UPDATE designations SET designation_code = ?, department_id = ?, name = ?, description = ? WHERE id = ?;",
                    (code_clean, department_id, name_clean, desc_clean, desig_id),
                )
            else:
                cursor.execute(
                    "UPDATE designations SET department_id = ?, name = ?, description = ? WHERE id = ?;",
                    (department_id, name_clean, desc_clean, desig_id),
                )
            affected = cursor.rowcount
            cursor.close()

        if affected == 0:
            raise DepartmentServiceError(f"Designation ID {desig_id} not found.")

        log_audit_event(
            actor_session,
            action="UPDATE",
            entity_type="DESIGNATION",
            record_id=desig_id,
            details=f"Updated designation to '{name_clean}' in department '{dept['name']}'" + (f" (Code: {code_clean})" if update_code else ""),
            outcome="SUCCESS",
            db_path=db_path,
        )
        return True
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        if "designation_code" in err_msg:
            raise ValidationError(f"Designation code '{code_clean}' is already assigned to another designation.") from exc
        raise ValidationError(
            f"A designation named '{name_clean}' already exists in department '{dept['name']}'."
        ) from exc


def delete_designation(
    actor_session: Optional[UserSession],
    desig_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Safely delete a designation. Fails if employees reference it."""
    enforce_permission(actor_session, PERM_DESIG_MANAGE)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS cnt FROM employees WHERE designation_id = ?;", (desig_id,))
        count = cursor.fetchone()["cnt"]
        cursor.close()
        if count > 0:
            raise ValidationError(
                f"Cannot delete designation ID {desig_id}: It has {count} active employee(s) assigned to it."
            )
    finally:
        conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM designations WHERE id = ?;", (desig_id,))
            affected = cursor.rowcount
            cursor.close()

        if affected == 0:
            raise DepartmentServiceError(f"Designation ID {desig_id} not found.")

        log_audit_event(
            actor_session,
            action="DELETE",
            entity_type="DESIGNATION",
            record_id=desig_id,
            details="Deleted designation",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return True
    except sqlite3.IntegrityError as exc:
        raise ValidationError("Cannot delete designation due to active references.") from exc
