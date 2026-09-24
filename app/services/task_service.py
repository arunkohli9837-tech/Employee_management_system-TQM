"""
Task Management Service for Employee Management System.

Implements Module 8:
- Task creation and assignment to employees
- Priority configuration (Low, Medium, High, Critical)
- Validated lifecycle status transitions (Pending -> In Progress -> Completed / Cancelled)
- Role-based authorization (Admin/HR assign/manage; Employees update assigned work)
- Audit log recording on task modifications
"""

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor, log_audit_event, report_application_error
from app.services.notification_service import notify_employee, notify_reviewers
from app.services.rbac import (
    PERM_TASK_MANAGE_ALL,
    PERM_TASK_REQUEST_EXTENSION,
    PERM_TASK_UPDATE_SELF,
    PERM_TASK_VIEW_SELF,
    PermissionDeniedError,
    enforce_active_user_account,
    enforce_employee_record_access,
    enforce_permission,
)
from app.services.session import UserSession

PRIORITIES = ["Low", "Medium", "High", "Critical"]
STATUSES = ["Pending", "In Progress", "Completed", "Cancelled"]


class TaskServiceError(Exception):
    """Base exception for task service errors."""
    pass


class TaskValidationError(TaskServiceError):
    """Raised on invalid task input or disallowed status transition."""
    pass


def create_task(
    actor_session: Optional[UserSession],
    title: str,
    assigned_to_employee_id: int,
    description: Optional[str] = None,
    priority: str = "Medium",
    due_date: Optional[str] = None,
    deadline_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Create a new task assigned to an employee. Requires PERM_TASK_MANAGE_ALL."""
    enforce_permission(
        actor_session,
        PERM_TASK_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Task Management",
        record_id="CREATE_TASK",
    )

    title_clean = title.strip() if title else ""
    if not title_clean:
        raise TaskValidationError("Task title cannot be blank.")
    if len(title_clean) > 150:
        raise TaskValidationError("Task title cannot exceed 150 characters.")

    if not isinstance(assigned_to_employee_id, int) or assigned_to_employee_id <= 0:
        raise TaskValidationError("Valid assigned employee ID is required.")

    prio_clean = priority.strip().title() if priority else "Medium"
    if prio_clean not in PRIORITIES:
        raise TaskValidationError(f"Invalid priority '{prio_clean}'. Must be one of {PRIORITIES}.")

    due_clean = None
    if due_date and due_date.strip():
        try:
            datetime.strptime(due_date.strip(), "%Y-%m-%d")
            due_clean = due_date.strip()
        except ValueError as exc:
            raise TaskValidationError("Due date must follow YYYY-MM-DD format.") from exc

    deadline_clean = None
    if deadline_date and deadline_date.strip():
        try:
            datetime.strptime(deadline_date.strip(), "%Y-%m-%d")
            deadline_clean = deadline_date.strip()
        except ValueError as exc:
            raise TaskValidationError("Deadline date must follow YYYY-MM-DD format.") from exc

    desc_clean = description.strip() if description else None

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, full_name FROM employees WHERE id = ?;", (assigned_to_employee_id,))
        emp = cursor.fetchone()
        cursor.close()
        if not emp:
            raise TaskValidationError(f"Assigned Employee ID {assigned_to_employee_id} does not exist.")
    finally:
        conn.close()

    # Verify creator user exists in users table for FK integrity
    creator_id = actor_session.user_id if actor_session else None
    if creator_id is not None:
        conn = get_connection(db_path=db_path)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE id = ?;", (creator_id,))
            if not cursor.fetchone():
                creator_id = None
            cursor.close()
        finally:
            conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO tasks (title, description, assigned_to, created_by, priority, status, due_date, deadline_date)
                VALUES (?, ?, ?, ?, ?, 'Pending', ?, ?);
                """,
                (title_clean, desc_clean, assigned_to_employee_id, creator_id, prio_clean, due_clean, deadline_clean),
            )
            task_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="TASK",
            record_id=task_id,
            details=f"Assigned task '{title_clean}' to employee {assigned_to_employee_id} ({emp['full_name']})",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return task_id
    except sqlite3.IntegrityError as exc:
        raise TaskValidationError(f"Database error creating task: {exc}") from exc


def update_task_status(
    actor_session: Optional[UserSession],
    task_id: int,
    new_status: str,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Update the status of an assigned task.
    Employees can update tasks assigned to them; Admin/HR can update any task.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    status_clean = new_status.strip().title() if new_status else ""
    if status_clean not in STATUSES:
        raise TaskValidationError(f"Invalid task status '{status_clean}'. Must be one of {STATUSES}.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, assigned_to, status, title FROM tasks WHERE id = ?;", (task_id,))
        task = cursor.fetchone()
        cursor.close()
        if not task:
            raise TaskServiceError(f"Task ID {task_id} not found.")

        current_status = task["status"]

        # If Employee, verify task assignment
        if actor_session.role == "Employee":
            if actor_session.employee_id != task["assigned_to"]:
                log_audit_event(
                    actor_session,
                    action="PERMISSION_DENIED",
                    entity_type="TASK",
                    record_id=task_id,
                    details=f"Employee '{actor_session.username}' denied status update on unassigned task #{task_id}.",
                    outcome="DENIED",
                    module="Task Management",
                    severity="WARNING",
                    error_category="RBAC",
                    db_path=db_path,
                )
                raise PermissionDeniedError("Cannot update status of a task assigned to another employee.")
            
            # Enforce valid workflow transitions for Employee (Cancelled strictly disallowed)
            valid_employee_transitions = {
                "Pending": ["In Progress"],
                "In Progress": ["Completed"],
                "Completed": [],
                "Cancelled": [],
            }
            allowed = valid_employee_transitions.get(current_status, [])
            if status_clean != current_status and status_clean not in allowed:
                err_msg = f"Disallowed status transition from '{current_status}' to '{status_clean}' for employee."
                log_audit_event(
                    actor_session,
                    action="TASK_STATUS_INVALID",
                    entity_type="TASK",
                    record_id=task_id,
                    details=err_msg,
                    outcome="FAILURE",
                    module="Task Management",
                    severity="WARNING",
                    error_category="VALIDATION",
                    db_path=db_path,
                )
                raise TaskValidationError(err_msg)
    finally:
        conn.close()

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE tasks SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
            (status_clean, task_id),
        )
        cursor.close()

    act_name = "TASK_COMPLETED" if status_clean == "Completed" else "UPDATE_STATUS"
    log_audit_event(
        actor_session,
        action=act_name,
        entity_type="TASK",
        record_id=task_id,
        details=f"Task {task_id} status changed from {current_status} to {status_clean}",
        outcome="SUCCESS",
        module="Task Management",
        db_path=db_path,
    )
    return True


def list_tasks(
    actor_session: Optional[UserSession],
    assigned_to_employee_id: Optional[int] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    due_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List tasks according to role permissions."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    clean_due = due_date.strip() if isinstance(due_date, str) and due_date.strip() else None
    if clean_due:
        try:
            datetime.strptime(clean_due, "%Y-%m-%d")
        except ValueError as exc:
            raise TaskValidationError("Due Date filter must be in YYYY-MM-DD format.") from exc

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                t.id, t.title, t.description, t.assigned_to, e.employee_code, e.full_name AS assigned_to_name,
                d.name AS department_name, des.name AS designation_name,
                t.created_by, COALESCE(u.username, 'Admin') AS created_by_name,
                t.priority, t.status, t.due_date, t.deadline_date, t.created_at, t.updated_at
            FROM tasks t
            JOIN employees e ON t.assigned_to = e.id
            JOIN designations des ON e.designation_id = des.id
            JOIN departments d ON des.department_id = d.id
            LEFT JOIN users u ON t.created_by = u.id
            WHERE 1=1
        """
        params: List[Any] = []

        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND t.assigned_to = ?"
            params.append(actor_session.employee_id)
        elif assigned_to_employee_id is not None:
            query += " AND t.assigned_to = ?"
            params.append(assigned_to_employee_id)

        if status and status.strip():
            query += " AND t.status = ?"
            params.append(status.strip().title())
        if priority and priority.strip():
            query += " AND t.priority = ?"
            params.append(priority.strip().title())
        if clean_due:
            query += " AND (t.due_date = ? OR COALESCE(t.deadline_date, '') = ?)"
            params.extend([clean_due, clean_due])

        query += " ORDER BY CASE t.priority WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END, t.due_date ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        results = []
        for r in rows:
            results.append({
                "id": r["id"],
                "title": r["title"],
                "description": r["description"],
                "assigned_to": r["assigned_to"],
                "employee_code": r["employee_code"],
                "assigned_to_name": r["assigned_to_name"],
                "department_name": r["department_name"],
                "designation_name": r["designation_name"],
                "created_by": r["created_by"],
                "created_by_name": r["created_by_name"],
                "priority": r["priority"],
                "status": r["status"],
                "due_date": r["due_date"],
                "deadline_date": r["deadline_date"],
                "created_at": r["created_at"],
            })
        return results
    finally:
        conn.close()


def delete_task(
    actor_session: Optional[UserSession],
    task_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Delete a task. Requires PERM_TASK_MANAGE_ALL."""
    enforce_permission(
        actor_session,
        PERM_TASK_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Task Management",
        record_id=str(task_id),
    )

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM tasks WHERE id = ?;", (task_id,))
        affected = cursor.rowcount
        cursor.close()

    if affected == 0:
        raise TaskServiceError(f"Task ID {task_id} not found.")

    log_audit_event(
        actor_session,
        action="DELETE",
        entity_type="TASK",
        record_id=task_id,
        details=f"Deleted task ID {task_id}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def update_task(
    actor_session: Optional[UserSession],
    task_id: int,
    *,
    title: Optional[str] = None,
    description: Optional[str] = None,
    assigned_to_employee_id: Optional[int] = None,
    priority: Optional[str] = None,
    due_date: Optional[str] = None,
    deadline_date: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Allow Admin / HR Manager to update non-Completed project tasks safely."""
    enforce_permission(
        actor_session,
        PERM_TASK_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Task Management",
        record_id=str(task_id),
    )

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM tasks WHERE id = ?;", (task_id,))
        existing = cur.fetchone()
        if not existing:
            raise TaskServiceError(f"Task ID {task_id} not found.")
        if existing["status"] == "Completed":
            raise TaskValidationError("Completed tasks are finalized and cannot be edited silently.")

        new_title = existing["title"]
        if title is not None:
            new_title = title.strip()
            if not new_title:
                raise TaskValidationError("Task title cannot be blank.")

        new_desc = existing["description"] if description is None else (description.strip() or None)
        new_prio = existing["priority"]
        if priority is not None:
            new_prio = priority.strip().title()
            if new_prio not in PRIORITIES:
                raise TaskValidationError(f"Invalid priority '{new_prio}'. Must be one of {PRIORITIES}.")

        new_due = existing["due_date"]
        if due_date is not None:
            cleaned_due = due_date.strip()
            if not cleaned_due:
                new_due = None
            else:
                try:
                    datetime.strptime(cleaned_due, "%Y-%m-%d")
                except ValueError as exc:
                    raise TaskValidationError(f"Invalid due date '{cleaned_due}'. Use YYYY-MM-DD.") from exc
                new_due = cleaned_due

        new_deadline = existing["deadline_date"] if "deadline_date" in existing.keys() else None
        if deadline_date is not None:
            cleaned_dl = deadline_date.strip()
            if not cleaned_dl:
                new_deadline = None
            else:
                try:
                    datetime.strptime(cleaned_dl, "%Y-%m-%d")
                except ValueError as exc:
                    raise TaskValidationError(f"Invalid deadline date '{cleaned_dl}'. Use YYYY-MM-DD.") from exc
                new_deadline = cleaned_dl

        new_assignee = existing["assigned_to"]
        if assigned_to_employee_id is not None and int(assigned_to_employee_id) != int(existing["assigned_to"]):
            emp = cur.execute("SELECT id FROM employees WHERE id = ?;", (assigned_to_employee_id,)).fetchone()
            if not emp:
                raise TaskValidationError(f"Target employee ID {assigned_to_employee_id} does not exist.")
            new_assignee = int(assigned_to_employee_id)

        cur.execute(
            """
            UPDATE tasks
            SET title = ?, description = ?, assigned_to = ?, priority = ?, due_date = ?, deadline_date = ?,
                updated_at = datetime('now', 'localtime')
            WHERE id = ?;
            """,
            (new_title, new_desc, new_assignee, new_prio, new_due, new_deadline, task_id),
        )
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action="UPDATE",
            entity_type="TASK",
            record_id=task_id,
            details=f"Updated task #{task_id} ('{new_title}', assignee=#{new_assignee}, priority={new_prio}, due={new_due or '-'})",
            outcome="SUCCESS",
            module="Task Management",
        )
        cur.close()
    return True


def submit_task_deadline_request(
    actor_session: Optional[UserSession],
    task_id: int,
    requested_due_date: str,
    reason: str,
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Allow Employee assigned to a non-completed task to submit a Pending deadline extension request."""
    enforce_permission(
        actor_session,
        PERM_TASK_REQUEST_EXTENSION,
        log_denial=True,
        db_path=db_path,
        module="Task Management",
        record_id=str(task_id),
    )
    enforce_active_user_account(actor_session, db_path=db_path)

    if not actor_session or not actor_session.employee_id:
        raise TaskValidationError("User account is not linked to an employee profile.")

    dl_clean = requested_due_date.strip() if requested_due_date else ""
    try:
        datetime.strptime(dl_clean, "%Y-%m-%d")
    except ValueError as exc:
        raise TaskValidationError("Requested due date must be valid YYYY-MM-DD.") from exc

    reason_clean = reason.strip() if reason else ""
    if len(reason_clean) < 3:
        raise TaskValidationError("Reason for deadline extension is required (minimum 3 characters).")

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        task = cur.execute("SELECT id, assigned_to, due_date, status, title FROM tasks WHERE id = ?;", (task_id,)).fetchone()
        if not task:
            raise TaskServiceError(f"Task ID {task_id} not found.")
        if int(task["assigned_to"]) != int(actor_session.employee_id):
            raise PermissionDeniedError("Cannot request a deadline extension for another employee's task.")
        if task["status"] in ("Completed", "Cancelled"):
            raise TaskValidationError(f"Cannot request deadline extension on a '{task['status']}' task.")
        if task["due_date"] and dl_clean <= task["due_date"]:
            raise TaskValidationError(f"Requested due date ({dl_clean}) must be later than current due date ({task['due_date']}).")

        if cur.execute(
            "SELECT id FROM task_deadline_requests WHERE task_id = ? AND status = 'Pending';",
            (task_id,),
        ).fetchone():
            raise TaskValidationError(f"A Pending deadline extension request already exists for task #{task_id}.")

        cur.execute(
            """
            INSERT INTO task_deadline_requests (task_id, employee_id, current_due_date, requested_due_date, reason)
            VALUES (?, ?, ?, ?, ?);
            """,
            (task_id, actor_session.employee_id, task["due_date"], dl_clean, reason_clean),
        )
        req_id = cur.lastrowid
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action="TASK_EXTENSION_REQUESTED",
            entity_type="TASK_DEADLINE_REQUEST",
            record_id=req_id,
            details=f"Employee #{actor_session.employee_id} requested due date {task['due_date'] or 'None'}->{dl_clean} for task #{task_id}: {reason_clean}",
            outcome="SUCCESS",
            module="Task Management",
        )
        emp_row = cur.execute(
            "SELECT full_name, employee_code FROM employees WHERE id = ?;",
            (actor_session.employee_id,),
        ).fetchone()
        emp_disp = f"{emp_row['full_name']} ({emp_row['employee_code']})" if emp_row else f"Employee #{actor_session.employee_id}"
        notify_reviewers(
            "TASK_EXTENSION_REQUESTED",
            "Task Extension Requested",
            f"{emp_disp} requested due date {dl_clean} for '{task['title']}'.",
            related_module="Performance & Tasks",
            related_record_id=f"TASK_REQ:{req_id}",
            event_key=f"task_ext:req:{req_id}",
            exclude_user_id=actor_session.user_id if actor_session else None,
            cursor=cur,
        )
        cur.close()
    return req_id


def list_task_deadline_requests(
    actor_session: Optional[UserSession],
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List task deadline extension requests scoped by role."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        query = """
            SELECT
                r.id, r.task_id, t.title AS task_title, t.status AS task_status,
                r.employee_id, e.employee_code, e.full_name,
                r.current_due_date, r.requested_due_date, r.reason, r.status,
                r.reviewed_by, COALESCE(u.username, '') AS reviewer_name,
                r.reviewer_remarks, r.reviewed_at, r.created_at
            FROM task_deadline_requests r
            JOIN tasks t ON r.task_id = t.id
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
        return [dict(r) for r in conn.execute(query, tuple(params)).fetchall()]
    finally:
        conn.close()


def decide_task_deadline_request(
    actor_session: Optional[UserSession],
    request_id: int,
    approve: bool,
    reviewer_remarks: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Approve or reject a Pending task deadline extension request (Admin / HR Manager)."""
    enforce_permission(
        actor_session,
        PERM_TASK_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Task Management",
        record_id=f"REQ-{request_id}",
    )
    remarks_clean = reviewer_remarks.strip() if reviewer_remarks and reviewer_remarks.strip() else ""
    if not approve and len(remarks_clean) < 3:
        raise TaskValidationError("Reviewer reason is required when rejecting a deadline extension request.")

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        req = cur.execute("SELECT * FROM task_deadline_requests WHERE id = ?;", (request_id,)).fetchone()
        if not req:
            raise TaskServiceError(f"Deadline request #{request_id} not found.")
        if req["status"] != "Pending":
            raise TaskValidationError(f"Deadline request #{request_id} is already '{req['status']}'.")

        actor_uid = actor_session.user_id if actor_session else None
        if actor_uid is not None and not cur.execute("SELECT id FROM users WHERE id = ?;", (actor_uid,)).fetchone():
            actor_uid = None

        if approve:
            cur.execute(
                "UPDATE tasks SET due_date = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (req["requested_due_date"], req["task_id"]),
            )

        target_status = "Approved" if approve else "Rejected"
        cur.execute(
            """
            UPDATE task_deadline_requests
            SET status = ?, reviewed_by = ?, reviewer_remarks = ?,
                reviewed_at = datetime('now', 'localtime'), updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'Pending';
            """,
            (target_status, actor_uid, remarks_clean or ("Approved." if approve else None), request_id),
        )
        if cur.rowcount != 1:
            raise TaskValidationError(f"Deadline request #{request_id} was already processed.")
        act_name = "TASK_EXTENSION_APPROVED" if approve else "TASK_EXTENSION_REJECTED"
        insert_audit_event_in_cursor(
            cur,
            actor_session,
            action=act_name,
            entity_type="TASK_DEADLINE_REQUEST",
            record_id=request_id,
            details=f"{target_status} task #{req['task_id']} deadline request -> {req['requested_due_date']}: {remarks_clean or target_status}",
            outcome="SUCCESS",
            module="Task Management",
        )
        t_row = cur.execute("SELECT title FROM tasks WHERE id = ?;", (req["task_id"],)).fetchone()
        t_title = t_row["title"] if t_row else f"Task #{req['task_id']}"
        remark_part = f" Remarks: {remarks_clean}" if remarks_clean else ""
        notify_employee(
            req["employee_id"],
            act_name,
            f"Deadline Extension {target_status}",
            f"Your extension request for '{t_title}' (-> {req['requested_due_date']}) was {target_status}.{remark_part}",
            related_module="Performance & Tasks",
            related_record_id=f"TASK_REQ:{request_id}",
            event_key=f"task_ext:dec:{request_id}:{target_status}",
            cursor=cur,
        )
        cur.close()
    return True
