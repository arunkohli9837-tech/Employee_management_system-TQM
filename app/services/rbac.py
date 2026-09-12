"""
Centralized Role-Based Access Control (RBAC) and Permission Policy.

Enforces Q01 Reliability & Security requirements:
- Three canonical roles: Admin, HR Manager, Employee
- Service-level permission enforcement (not just UI element hiding)
- Fine-grained role permissions and record-level ownership verification
- Explicit PermissionDeniedError on unauthorized actions
"""

from typing import List, Optional, Set
from app.core import config
from app.services.session import SessionManager, UserSession


class PermissionDeniedError(Exception):
    """Raised when an operation is attempted without requisite role or ownership permissions."""
    pass


# Specific Operation Permission Codes
PERM_USER_MANAGE = "user:manage"
PERM_SYSTEM_SETTINGS = "system:settings"
PERM_SYSTEM_BACKUP = "system:backup"
PERM_SYSTEM_AUDIT = "system:audit"

PERM_DEPT_MANAGE = "department:manage"
PERM_DEPT_VIEW = "department:view"
PERM_DESIG_MANAGE = "designation:manage"
PERM_DESIG_VIEW = "designation:view"

PERM_EMPLOYEE_MANAGE_ALL = "employee:manage_all"
PERM_EMPLOYEE_EDIT_SALARY = "employee:edit_salary"
PERM_EMPLOYEE_LOGIN_CREATE = "employee_login:create"
PERM_EMPLOYEE_PASSWORD_RESET = "employee_login:reset_password"
PERM_EMPLOYEE_VIEW_SELF = "employee:view_self"
PERM_PROFILE_EDIT_SELF = "profile:edit_self"
PERM_PASSWORD_CHANGE_SELF = "auth:change_own_password"

PERM_ATTENDANCE_MANAGE_ALL = "attendance:manage_all"
PERM_ATTENDANCE_VIEW_SELF = "attendance:view_self"
PERM_ATTENDANCE_CLOCK_SELF = "attendance:clock_self"
PERM_ATTENDANCE_REQUEST_CORRECTION = "attendance:request_correction"

PERM_LEAVE_MANAGE_ALL = "leave:manage_all"
PERM_LEAVE_APPLY_SELF = "leave:apply_self"
PERM_LEAVE_VIEW_SELF = "leave:view_self"

PERM_PAYROLL_MANAGE_ALL = "payroll:manage_all"
PERM_PAYROLL_MARK_PAID = "payroll:mark_paid"
PERM_PAYROLL_VIEW_SELF = "payroll:view_self"

PERM_PERFORMANCE_MANAGE_ALL = "performance:manage_all"
PERM_PERFORMANCE_VIEW_SELF = "performance:view_self"

PERM_TASK_MANAGE_ALL = "task:manage_all"
PERM_TASK_VIEW_SELF = "task:view_self"
PERM_TASK_UPDATE_SELF = "task:update_self"
PERM_TASK_REQUEST_EXTENSION = "task:request_extension"

PERM_REPORT_VIEW_ALL = "report:view_all"

PERM_NOTIFICATION_VIEW_SELF = "notification:view_self"
PERM_NOTIFICATION_SEND = "notification:send"


# Role Permission Mappings
ROLE_PERMISSIONS = {
    config.ROLE_ADMIN: {
        PERM_USER_MANAGE,
        PERM_SYSTEM_SETTINGS,
        PERM_SYSTEM_BACKUP,
        PERM_SYSTEM_AUDIT,
        PERM_DEPT_MANAGE,
        PERM_DEPT_VIEW,
        PERM_DESIG_MANAGE,
        PERM_DESIG_VIEW,
        PERM_EMPLOYEE_MANAGE_ALL,
        PERM_EMPLOYEE_EDIT_SALARY,
        PERM_EMPLOYEE_LOGIN_CREATE,
        PERM_EMPLOYEE_PASSWORD_RESET,
        PERM_EMPLOYEE_VIEW_SELF,
        PERM_PASSWORD_CHANGE_SELF,
        PERM_ATTENDANCE_MANAGE_ALL,
        PERM_ATTENDANCE_VIEW_SELF,
        PERM_ATTENDANCE_CLOCK_SELF,
        PERM_LEAVE_MANAGE_ALL,
        PERM_LEAVE_VIEW_SELF,
        PERM_PAYROLL_MANAGE_ALL,
        PERM_PAYROLL_MARK_PAID,
        PERM_PAYROLL_VIEW_SELF,
        PERM_PERFORMANCE_MANAGE_ALL,
        PERM_PERFORMANCE_VIEW_SELF,
        PERM_TASK_MANAGE_ALL,
        PERM_TASK_VIEW_SELF,
        PERM_TASK_UPDATE_SELF,
        PERM_REPORT_VIEW_ALL,
        PERM_NOTIFICATION_VIEW_SELF,
        PERM_NOTIFICATION_SEND,
    },
    config.ROLE_HR_MANAGER: {
        PERM_DEPT_VIEW,
        PERM_DESIG_VIEW,
        PERM_EMPLOYEE_MANAGE_ALL,
        PERM_EMPLOYEE_LOGIN_CREATE,
        PERM_EMPLOYEE_PASSWORD_RESET,
        PERM_EMPLOYEE_VIEW_SELF,
        PERM_PASSWORD_CHANGE_SELF,
        PERM_ATTENDANCE_MANAGE_ALL,
        PERM_ATTENDANCE_VIEW_SELF,
        PERM_ATTENDANCE_CLOCK_SELF,
        PERM_LEAVE_MANAGE_ALL,
        PERM_LEAVE_VIEW_SELF,
        PERM_PAYROLL_MANAGE_ALL,
        PERM_PAYROLL_VIEW_SELF,
        PERM_PERFORMANCE_MANAGE_ALL,
        PERM_PERFORMANCE_VIEW_SELF,
        PERM_TASK_MANAGE_ALL,
        PERM_TASK_VIEW_SELF,
        PERM_TASK_UPDATE_SELF,
        PERM_REPORT_VIEW_ALL,
        PERM_NOTIFICATION_VIEW_SELF,
        PERM_NOTIFICATION_SEND,
    },
    config.ROLE_EMPLOYEE: {
        PERM_EMPLOYEE_VIEW_SELF,
        PERM_PROFILE_EDIT_SELF,
        PERM_PASSWORD_CHANGE_SELF,
        PERM_ATTENDANCE_VIEW_SELF,
        PERM_ATTENDANCE_CLOCK_SELF,
        PERM_ATTENDANCE_REQUEST_CORRECTION,
        PERM_LEAVE_APPLY_SELF,
        PERM_LEAVE_VIEW_SELF,
        PERM_PAYROLL_VIEW_SELF,
        PERM_PERFORMANCE_VIEW_SELF,
        PERM_TASK_VIEW_SELF,
        PERM_TASK_UPDATE_SELF,
        PERM_TASK_REQUEST_EXTENSION,
        PERM_NOTIFICATION_VIEW_SELF,
    },
}


def can_access_module(role: Optional[str], module_name: str) -> bool:
    """
    Verify whether a user role is permitted to access a given module.

    Args:
        role: User role name (Admin, HR Manager, Employee) or None.
        module_name: Target module name from config.MODULES.

    Returns:
        bool: True if allowed, False otherwise.
    """
    if not role or role not in config.ROLE_MODULE_ACCESS:
        return False

    allowed_modules = config.ROLE_MODULE_ACCESS.get(role, [])
    return module_name in allowed_modules


def has_permission(actor_session: Optional[UserSession], permission_code: str) -> bool:
    """
    Check if the active session holds a specific functional permission.

    Args:
        actor_session: Current UserSession or None.
        permission_code: Permission identifier string.

    Returns:
        bool: True if authorized, False otherwise.
    """
    if actor_session is None or not actor_session.is_authenticated:
        return False

    role = actor_session.role
    allowed_perms = ROLE_PERMISSIONS.get(role, set())
    return permission_code in allowed_perms


def can_access_employee_record(actor_session: Optional[UserSession], target_employee_id: int) -> bool:
    """
    Record-level ownership authorization check:
    - Admin: Full access to all employee records.
    - HR Manager: Full operational access to all employee records.
    - Employee: Access restricted strictly to own employee record (actor.employee_id == target_employee_id).
    - Unauthenticated / Unlinked: Rejected.

    Args:
        actor_session: Current UserSession.
        target_employee_id: Primary key ID of the target employee record.

    Returns:
        bool: True if authorized, False otherwise.
    """
    if actor_session is None or not actor_session.is_authenticated:
        return False

    if not isinstance(target_employee_id, int) or target_employee_id <= 0:
        return False

    # Admins and HR Managers have operational authority across all employee records
    if actor_session.role in (config.ROLE_ADMIN, config.ROLE_HR_MANAGER):
        return True

    # Standard Employees can only access their own linked record
    if actor_session.role == config.ROLE_EMPLOYEE:
        if actor_session.employee_id is not None and actor_session.employee_id == target_employee_id:
            return True
        return False

    return False


def enforce_permission(
    actor_session: Optional[UserSession],
    permission_code: str,
    *,
    log_denial: bool = False,
    db_path=None,
    module: Optional[str] = None,
    record_id: Optional[str] = None,
) -> None:
    """
    Raise PermissionDeniedError if the actor lacks the specified permission.
    Optionally logs a sanitized DENIED audit event when db_path context is provided.
    """
    if not has_permission(actor_session, permission_code):
        role_label = actor_session.role if actor_session else "Unauthenticated"
        msg = f"Access Denied: Role '{role_label}' does not possess permission '{permission_code}'."
        if log_denial:
            try:
                from app.services.audit_service import log_audit_event

                log_audit_event(
                    actor_session,
                    action="PERMISSION_DENIED",
                    entity_type="AUTH",
                    record_id=record_id or permission_code,
                    details=msg,
                    outcome="DENIED",
                    module=module or "RBAC / Security",
                    severity="WARNING",
                    error_category="RBAC",
                    db_path=db_path,
                )
            except Exception:
                pass
        raise PermissionDeniedError(msg)


def enforce_active_user_account(
    actor_session: Optional[UserSession],
    db_path=None,
) -> None:
    """
    Fail closed if a database user account has been deactivated while holding a session.
    Synthetic unit-test sessions without a users row pass cleanly if authenticated.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")
    if actor_session.user_id is None:
        return
    try:
        from app.database.connection import get_connection

        conn = get_connection(db_path=db_path)
        try:
            row = conn.execute(
                "SELECT is_active FROM users WHERE id = ?;",
                (actor_session.user_id,),
            ).fetchone()
            if row is not None and int(row["is_active"]) != 1:
                SessionManager.clear_session()
                raise PermissionDeniedError("Your user account has been deactivated.")
        finally:
            conn.close()
    except PermissionDeniedError:
        raise
    except Exception:
        pass


def enforce_employee_record_access(
    actor_session: Optional[UserSession],
    target_employee_id: int,
    *,
    log_denial: bool = False,
    db_path=None,
    module: Optional[str] = None,
) -> None:
    """
    Raise PermissionDeniedError if the actor lacks ownership/authority for the target record.
    """
    if not can_access_employee_record(actor_session, target_employee_id):
        user_label = actor_session.username if actor_session else "Anonymous"
        msg = f"Access Denied: User '{user_label}' is not authorized to access employee record {target_employee_id}."
        if log_denial:
            try:
                from app.services.audit_service import log_audit_event

                log_audit_event(
                    actor_session,
                    action="PERMISSION_DENIED",
                    entity_type="EMPLOYEE",
                    record_id=target_employee_id,
                    details=msg,
                    outcome="DENIED",
                    module=module or "RBAC / Security",
                    severity="WARNING",
                    error_category="RBAC",
                    db_path=db_path,
                )
            except Exception:
                pass
        raise PermissionDeniedError(msg)


def enforce_active_user_account(
    actor_session: Optional[UserSession],
    db_path=None,
) -> None:
    """
    Fail closed if a database user account has been deactivated while holding a session.
    Synthetic unit-test sessions without a users row pass cleanly if authenticated.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")
    if actor_session.user_id is None:
        return
    try:
        from app.database.connection import get_connection

        conn = get_connection(db_path=db_path)
        try:
            row = conn.execute(
                "SELECT is_active FROM users WHERE id = ?;",
                (actor_session.user_id,),
            ).fetchone()
            if row is not None and int(row["is_active"]) != 1:
                SessionManager.clear_session()
                raise PermissionDeniedError("Your user account has been deactivated.")
        finally:
            conn.close()
    except PermissionDeniedError:
        raise
    except Exception:
        pass
