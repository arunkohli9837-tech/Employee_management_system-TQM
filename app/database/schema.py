"""
SQLite Database Schema and DDL for Employee Management System.

Defines the complete relational structure for BBAT104:
- departments
- designations
- employees (department derived via designation)
- users (authentication, password hash, role-based access control)
- attendance (daily check-in/out tracking)
- leaves (leave requests and approval workflow)
- payroll (monthly salary processing and historical slips)
- performance_reviews (periodic assessments and ratings)
- tasks (assignments and status tracking)
- audit_logs (append-only security & transactional action tracking)
- system_settings (configuration key-value storage)
- schema_version (migration and version tracking)
- v_employee_details (composite relational view)

Quality Goal Alignment (Q01 - Improve Reliability):
- Primary key, Foreign key (ON DELETE RESTRICT / SET NULL), Unique, and Check constraints.
- Multi-version atomic migrations with schema integrity verification.
- Safe idempotent initialization preserving existing records.
- No fabricated business data or mock seed records.
"""

from pathlib import Path
from typing import List, Optional, Tuple, Union
import sqlite3

from app.core import config
from app.database.connection import (
    DatabaseError,
    SchemaError,
    get_connection,
    transaction,
)

# Core Table Identifiers
TABLE_SCHEMA_VERSION = "schema_version"
TABLE_DEPARTMENTS = "departments"
TABLE_DESIGNATIONS = "designations"
TABLE_EMPLOYEES = "employees"
TABLE_USERS = "users"
TABLE_ATTENDANCE = "attendance"
TABLE_LEAVES = "leaves"
TABLE_PAYROLL = "payroll"
TABLE_PERFORMANCE = "performance_reviews"
TABLE_TASKS = "tasks"
TABLE_AUDIT_LOGS = "audit_logs"
TABLE_SYSTEM_SETTINGS = "system_settings"
TABLE_ATTENDANCE_CORRECTION_REQUESTS = "attendance_correction_requests"
TABLE_TASK_DEADLINE_REQUESTS = "task_deadline_requests"
TABLE_HOLIDAY_SCHEDULES = "holiday_schedules"
TABLE_WORKING_DAY_EXCEPTIONS = "working_day_exceptions"
TABLE_NOTIFICATIONS = "notifications"

CORE_TABLES: List[str] = [
    TABLE_SCHEMA_VERSION,
    TABLE_DEPARTMENTS,
    TABLE_DESIGNATIONS,
    TABLE_EMPLOYEES,
    TABLE_USERS,
    TABLE_ATTENDANCE,
    TABLE_LEAVES,
    TABLE_PAYROLL,
    TABLE_PERFORMANCE,
    TABLE_TASKS,
    TABLE_AUDIT_LOGS,
    TABLE_SYSTEM_SETTINGS,
]

# DDL Statements - Version 1
DDL_SCHEMA_VERSION = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    description TEXT NOT NULL
);
"""

DDL_DEPARTMENTS = """
CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    department_code TEXT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""

DDL_DESIGNATIONS = """
CREATE TABLE IF NOT EXISTS designations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    designation_code TEXT,
    department_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    UNIQUE (department_id, name)
);
"""

DDL_EMPLOYEES = """
CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE,
    phone TEXT,
    date_of_joining TEXT NOT NULL,
    designation_id INTEGER NOT NULL,
    basic_salary REAL NOT NULL CHECK(basic_salary >= 0),
    employment_status TEXT NOT NULL DEFAULT 'Active' CHECK(employment_status IN ('Active', 'Inactive')),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (designation_id) REFERENCES designations(id) ON DELETE RESTRICT ON UPDATE CASCADE
);
"""

DDL_INDICES_V1 = [
    "CREATE INDEX IF NOT EXISTS idx_designations_dept ON designations(department_id);",
    "CREATE INDEX IF NOT EXISTS idx_employees_designation ON employees(designation_id);",
    "CREATE INDEX IF NOT EXISTS idx_employees_code ON employees(employee_code);",
    "CREATE INDEX IF NOT EXISTS idx_employees_status ON employees(employment_status);",
]

DDL_VIEW_EMPLOYEE_DETAILS = """
CREATE VIEW IF NOT EXISTS v_employee_details AS
SELECT 
    e.id AS employee_id,
    e.employee_code,
    e.full_name,
    e.email,
    e.phone,
    e.date_of_joining,
    e.basic_salary,
    e.employment_status,
    d.id AS designation_id,
    d.designation_code,
    d.name AS designation_name,
    dept.id AS department_id,
    dept.department_code,
    dept.name AS department_name,
    e.created_at,
    e.updated_at
FROM employees e
JOIN designations d ON e.designation_id = d.id
JOIN departments dept ON d.department_id = dept.id;
"""

# DDL Statements - Version 2 (Authentication & RBAC)
DDL_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('Admin', 'HR Manager', 'Employee')),
    employee_id INTEGER UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK(must_change_password IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    last_login_at TEXT,
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_INDICES_V2 = [
    "CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);",
    "CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);",
    "CREATE INDEX IF NOT EXISTS idx_users_employee_id ON users(employee_id);",
]

# DDL Statements - Version 3 (Attendance, Leaves, Payroll, Performance, Tasks, Audit, Settings)
DDL_ATTENDANCE = """
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    check_in TEXT,
    check_out TEXT,
    status TEXT NOT NULL DEFAULT 'Present' CHECK(status IN ('Present', 'Absent', 'Half Day', 'On Leave')),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    UNIQUE (employee_id, date)
);
"""

DDL_LEAVES = """
CREATE TABLE IF NOT EXISTS leaves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    leave_type TEXT NOT NULL CHECK(leave_type IN ('Casual Leave', 'Sick Leave', 'Earned Leave', 'Maternity/Paternity Leave', 'Unpaid Leave')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    days INTEGER NOT NULL CHECK(days > 0),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending', 'Approved', 'Rejected', 'Cancelled')),
    approved_by INTEGER,
    rejection_reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (approved_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_PAYROLL = """
CREATE TABLE IF NOT EXISTS payroll (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    month INTEGER NOT NULL CHECK(month BETWEEN 1 AND 12),
    year INTEGER NOT NULL CHECK(year >= 2000),
    basic_salary REAL NOT NULL CHECK(basic_salary >= 0),
    allowances REAL NOT NULL DEFAULT 0.0 CHECK(allowances >= 0),
    deductions REAL NOT NULL DEFAULT 0.0 CHECK(deductions >= 0),
    gross_salary REAL NOT NULL CHECK(gross_salary >= 0),
    net_salary REAL NOT NULL CHECK(net_salary >= 0),
    payment_status TEXT NOT NULL DEFAULT 'Processed' CHECK(payment_status IN ('Processed', 'Paid', 'Pending')),
    payment_date TEXT,
    generated_by INTEGER,
    paid_at TEXT,
    paid_by_user_id INTEGER,
    payment_reference TEXT,
    remarks TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (generated_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    FOREIGN KEY (paid_by_user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    UNIQUE (employee_id, month, year)
);
"""

DDL_PERFORMANCE_REVIEWS = """
CREATE TABLE IF NOT EXISTS performance_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    reviewer_id INTEGER,
    review_period TEXT NOT NULL,
    technical_rating INTEGER NOT NULL CHECK(technical_rating BETWEEN 1 AND 5),
    quality_rating INTEGER NOT NULL CHECK(quality_rating BETWEEN 1 AND 5),
    communication_rating INTEGER NOT NULL CHECK(communication_rating BETWEEN 1 AND 5),
    punctuality_rating INTEGER CHECK(punctuality_rating IS NULL OR (punctuality_rating BETWEEN 1 AND 5)),
    overall_score REAL NOT NULL CHECK(overall_score >= 1.0 AND overall_score <= 5.0),
    feedback TEXT NOT NULL,
    goals TEXT,
    status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft', 'Finalized', 'Acknowledged')),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    UNIQUE (employee_id, review_period)
);
"""

DDL_TASKS = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    assigned_to INTEGER NOT NULL,
    created_by INTEGER,
    priority TEXT NOT NULL DEFAULT 'Medium' CHECK(priority IN ('Low', 'Medium', 'High', 'Critical')),
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending', 'In Progress', 'Completed', 'Cancelled')),
    due_date TEXT,
    deadline_date TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (assigned_to) REFERENCES employees(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_AUDIT_LOGS = """
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER,
    username TEXT NOT NULL,
    actor_role TEXT,
    module TEXT NOT NULL DEFAULT 'System',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    record_id TEXT,
    details TEXT,
    outcome TEXT NOT NULL DEFAULT 'SUCCESS' CHECK(outcome IN ('SUCCESS', 'FAILURE', 'DENIED')),
    severity TEXT NOT NULL DEFAULT 'INFO' CHECK(severity IN ('INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    error_category TEXT,
    event_source TEXT NOT NULL DEFAULT 'SQLITE',
    timestamp TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_SYSTEM_SETTINGS = """
CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""

DDL_ATTENDANCE_CORRECTION_REQUESTS = """
CREATE TABLE IF NOT EXISTS attendance_correction_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attendance_id INTEGER NOT NULL,
    employee_id INTEGER NOT NULL,
    requested_status TEXT NOT NULL CHECK(requested_status IN ('Present', 'Absent', 'Half Day', 'On Leave')),
    requested_check_in TEXT,
    requested_check_out TEXT,
    reason TEXT NOT NULL CHECK(length(trim(reason)) >= 3),
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending', 'Approved', 'Rejected')),
    reviewed_by INTEGER,
    reviewer_remarks TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (attendance_id) REFERENCES attendance(id) ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (reviewed_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_TASK_DEADLINE_REQUESTS = """
CREATE TABLE IF NOT EXISTS task_deadline_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    employee_id INTEGER NOT NULL,
    current_due_date TEXT,
    requested_due_date TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(trim(reason)) >= 3),
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending', 'Approved', 'Rejected')),
    reviewed_by INTEGER,
    reviewer_remarks TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (reviewed_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
);
"""

DDL_INDICES_V3 = [
    "CREATE INDEX IF NOT EXISTS idx_attendance_emp_date ON attendance(employee_id, date);",
    "CREATE INDEX IF NOT EXISTS idx_leaves_emp_status ON leaves(employee_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_payroll_emp_period ON payroll(employee_id, year, month);",
    "CREATE INDEX IF NOT EXISTS idx_performance_emp ON performance_reviews(employee_id);",
    "CREATE INDEX IF NOT EXISTS idx_tasks_assigned_status ON tasks(assigned_to, status);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_actor ON audit_logs(actor_user_id);",
]

DDL_INDICES_V4 = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_departments_code ON departments(department_code) WHERE department_code IS NOT NULL;",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_designations_code ON designations(designation_code) WHERE designation_code IS NOT NULL;",
]

DDL_INDICES_V6 = [
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_module ON audit_logs(module);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_severity ON audit_logs(severity);",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_outcome ON audit_logs(outcome);",
]

DDL_INDICES_V7 = [
    "CREATE INDEX IF NOT EXISTS idx_att_corr_req_status ON attendance_correction_requests(status, employee_id);",
    "CREATE INDEX IF NOT EXISTS idx_task_dl_req_status ON task_deadline_requests(status, employee_id);",
]

_LEGACY_DEMO_DEPARTMENT_CODES = [
    ("D001", "Information Technology", "D001 - Software and IT operations"),
    ("D002", "Human Resources", "D002 - Employee and HR management"),
    ("D003", "Finance", "D003 - Salary and financial management"),
    ("D004", "Operations", "D004 - Daily business operations"),
]


def _get_table_columns(cursor: sqlite3.Cursor, table_name: str) -> set:
    """Return set of column names present on an existing SQLite table."""
    cursor.execute(f"PRAGMA table_info({table_name});")
    return {row["name"] for row in cursor.fetchall()}


def init_database(db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Safely initialize or migrate the SQLite database schema in an idempotent manner.

    Guarantees:
    1. Creates required tables if they do not exist.
    2. Performs atomic migrations across schema versions (e.g. v1 -> v2 -> v3).
    3. Rejects incompatible future schema versions.
    4. Safe to call repeatedly without dropping or modifying existing data.
    5. Does NOT insert mock, fake, or synthetic operational data.
    6. Wraps all DDL operations in an atomic transaction with automatic rollback on error.

    Args:
        db_path: Target database file or ':memory:'. Defaults to config.DEFAULT_DB_PATH.

    Returns:
        bool: True if initialization/migration completed successfully.

    Raises:
        SchemaError: If table creation, indexing, migration, or version logging fails.
    """
    target_path = db_path if db_path is not None else config.DEFAULT_DB_PATH

    try:
        with transaction(db_path=target_path) as conn:
            cursor = conn.cursor()

            # 1. Ensure schema_version tracking table exists
            cursor.execute(DDL_SCHEMA_VERSION)

            # 2. Check current schema version
            cursor.execute("SELECT MAX(version) FROM schema_version;")
            row = cursor.fetchone()
            current_version = row[0] if row and row[0] is not None else 0

            # 3. Guard against unsupported future database schemas
            if current_version > config.SCHEMA_VERSION:
                raise SchemaError(
                    f"Database schema version {current_version} is higher than application supported version {config.SCHEMA_VERSION}. "
                    "Cannot safely run with an incompatible future schema."
                )

            # 4. Apply Version 1 (if not yet applied)
            if current_version < 1:
                cursor.execute(DDL_DEPARTMENTS)
                cursor.execute(DDL_DESIGNATIONS)
                cursor.execute(DDL_EMPLOYEES)
                for index_stmt in DDL_INDICES_V1:
                    cursor.execute(index_stmt)
                cursor.execute(DDL_VIEW_EMPLOYEE_DETAILS)
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (1, 'Initial schema: departments, designations, employees with constraints.');
                    """
                )

            # 5. Apply Version 2 (Authentication & RBAC users table)
            if current_version < 2:
                cursor.execute(DDL_USERS)
                for index_stmt in DDL_INDICES_V2:
                    cursor.execute(index_stmt)
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (2, 'Authentication & RBAC: users table with role and employee constraints.');
                    """
                )

            # 6. Apply Version 3 (Attendance, Leaves, Payroll, Performance, Tasks, Audit Logs, Settings)
            if current_version < 3:
                cursor.execute(DDL_ATTENDANCE)
                cursor.execute(DDL_LEAVES)
                cursor.execute(DDL_PAYROLL)
                cursor.execute(DDL_PERFORMANCE_REVIEWS)
                cursor.execute(DDL_TASKS)
                cursor.execute(DDL_AUDIT_LOGS)
                cursor.execute(DDL_SYSTEM_SETTINGS)
                for index_stmt in DDL_INDICES_V3:
                    cursor.execute(index_stmt)
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (3, 'Full EMS: attendance, leaves, payroll, performance, tasks, audit_logs, settings.');
                    """
                )

            # 7. Apply Version 4 (department_code, designation_code, punctuality_rating, updated view)
            if current_version < 4:
                dept_cols = _get_table_columns(cursor, TABLE_DEPARTMENTS)
                if "department_code" not in dept_cols:
                    cursor.execute("ALTER TABLE departments ADD COLUMN department_code TEXT;")

                desig_cols = _get_table_columns(cursor, TABLE_DESIGNATIONS)
                if "designation_code" not in desig_cols:
                    cursor.execute("ALTER TABLE designations ADD COLUMN designation_code TEXT;")

                perf_cols = _get_table_columns(cursor, TABLE_PERFORMANCE)
                if "punctuality_rating" not in perf_cols:
                    cursor.execute(
                        "ALTER TABLE performance_reviews ADD COLUMN punctuality_rating INTEGER "
                        "CHECK(punctuality_rating IS NULL OR (punctuality_rating BETWEEN 1 AND 5));"
                    )

                for index_stmt in DDL_INDICES_V4:
                    cursor.execute(index_stmt)

                # Safe legacy recovery ONLY for unambiguous Task 14 demo departments (preserves description text)
                for code, name, legacy_desc in _LEGACY_DEMO_DEPARTMENT_CODES:
                    cursor.execute(
                        "SELECT id FROM departments WHERE department_code = ?;",
                        (code,),
                    )
                    if not cursor.fetchone():
                        cursor.execute(
                            """
                            UPDATE departments
                            SET department_code = ?
                            WHERE name = ?
                              AND description = ?
                              AND department_code IS NULL;
                            """,
                            (code, name, legacy_desc),
                        )

                # Rebuild view to expose department_code and designation_code
                cursor.execute("DROP VIEW IF EXISTS v_employee_details;")
                cursor.execute(DDL_VIEW_EMPLOYEE_DETAILS)

                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (4, 'Added department_code, designation_code, punctuality_rating, and updated employee details view.');
                    """
                )

            # 8. Apply Version 5 (payroll paid_at, paid_by_user_id, payment_reference preserving existing data)
            if current_version < 5:
                pay_cols = _get_table_columns(cursor, TABLE_PAYROLL)
                if "paid_at" not in pay_cols:
                    cursor.execute("ALTER TABLE payroll ADD COLUMN paid_at TEXT;")
                if "paid_by_user_id" not in pay_cols:
                    cursor.execute(
                        "ALTER TABLE payroll ADD COLUMN paid_by_user_id INTEGER "
                        "REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE;"
                    )
                if "payment_reference" not in pay_cols:
                    cursor.execute("ALTER TABLE payroll ADD COLUMN payment_reference TEXT;")

                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (5, 'Added paid_at, paid_by_user_id, and payment_reference columns to payroll table.');
                    """
                )

            # 9. Apply Version 6 (richer centralized audit metadata without altering historical rows)
            if current_version < 6:
                aud_cols = _get_table_columns(cursor, TABLE_AUDIT_LOGS)
                if "actor_role" not in aud_cols:
                    cursor.execute("ALTER TABLE audit_logs ADD COLUMN actor_role TEXT;")
                if "module" not in aud_cols:
                    cursor.execute("ALTER TABLE audit_logs ADD COLUMN module TEXT NOT NULL DEFAULT 'System';")
                if "severity" not in aud_cols:
                    cursor.execute("ALTER TABLE audit_logs ADD COLUMN severity TEXT NOT NULL DEFAULT 'INFO';")
                if "error_category" not in aud_cols:
                    cursor.execute("ALTER TABLE audit_logs ADD COLUMN error_category TEXT;")
                if "event_source" not in aud_cols:
                    cursor.execute("ALTER TABLE audit_logs ADD COLUMN event_source TEXT NOT NULL DEFAULT 'SQLITE';")

                cursor.execute(
                    """
                    UPDATE audit_logs
                    SET module = CASE entity_type
                        WHEN 'EMPLOYEE' THEN 'Employee Management'
                        WHEN 'DEPARTMENT' THEN 'Department & Designation'
                        WHEN 'DESIGNATION' THEN 'Department & Designation'
                        WHEN 'ATTENDANCE' THEN 'Attendance'
                        WHEN 'LEAVE' THEN 'Leave Management'
                        WHEN 'PAYROLL' THEN 'Payroll Management'
                        WHEN 'PERFORMANCE' THEN 'Performance'
                        WHEN 'TASK' THEN 'Task Management'
                        WHEN 'USER' THEN 'User & Role Management'
                        WHEN 'AUTH' THEN 'Authentication'
                        WHEN 'REPORT' THEN 'Dashboard & Reporting'
                        ELSE 'Backup & System'
                    END
                    WHERE module = 'System';
                    """
                )
                cursor.execute(
                    """
                    UPDATE audit_logs
                    SET severity = CASE outcome
                        WHEN 'FAILURE' THEN 'ERROR'
                        WHEN 'DENIED' THEN 'WARNING'
                        ELSE 'INFO'
                    END
                    WHERE severity = 'INFO' AND outcome IN ('FAILURE', 'DENIED');
                    """
                )
                for idx_stmt in DDL_INDICES_V6:
                    cursor.execute(idx_stmt)

                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (6, 'Extended audit_logs with actor_role, module, severity, error_category, and event_source.');
                    """
                )

            # 10. Apply Version 7 (employee attendance correction requests & task deadline requests)
            if current_version < 7:
                cursor.execute(DDL_ATTENDANCE_CORRECTION_REQUESTS)
                cursor.execute(DDL_TASK_DEADLINE_REQUESTS)
                for idx_stmt in DDL_INDICES_V7:
                    cursor.execute(idx_stmt)
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (7, 'Added attendance_correction_requests and task_deadline_requests tables.');
                    """
                )

            # 11. Apply Version 8 (tasks.deadline_date preserving existing due_date & task records)
            if current_version < 8:
                task_cols = _get_table_columns(cursor, TABLE_TASKS)
                if "deadline_date" not in task_cols:
                    cursor.execute("ALTER TABLE tasks ADD COLUMN deadline_date TEXT;")
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (8, 'Added deadline_date column to tasks table alongside due_date.');
                    """
                )

            # 12. Apply Version 9 (users.must_change_password for HR-provisioned logins & resets)
            if current_version < 9:
                user_cols = _get_table_columns(cursor, TABLE_USERS)
                if "must_change_password" not in user_cols:
                    cursor.execute(
                        "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0 CHECK(must_change_password IN (0, 1));"
                    )
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (9, 'Added must_change_password column on users table for temporary password enforcement.');
                    """
                )

            # 13. Apply Version 10 (holiday_schedules, working_day_exceptions, notifications)
            if current_version < 10:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS holiday_schedules (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        schedule_type TEXT NOT NULL CHECK(schedule_type IN ('Company Holiday', 'Employee Off-Day')),
                        start_date TEXT NOT NULL,
                        end_date TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        employee_id INTEGER,
                        status TEXT NOT NULL DEFAULT 'Active' CHECK(status IN ('Active', 'Cancelled')),
                        created_by INTEGER,
                        updated_by INTEGER,
                        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE ON UPDATE CASCADE,
                        FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
                        FOREIGN KEY (updated_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
                    );
                    """
                )
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS working_day_exceptions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_id INTEGER NOT NULL,
                        exception_date TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        approved_by INTEGER,
                        status TEXT NOT NULL DEFAULT 'Active' CHECK(status IN ('Active', 'Revoked')),
                        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE ON UPDATE CASCADE,
                        FOREIGN KEY (approved_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
                    );
                    """
                )
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS notifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        recipient_user_id INTEGER NOT NULL,
                        notification_type TEXT NOT NULL,
                        title TEXT NOT NULL,
                        message TEXT NOT NULL,
                        related_module TEXT,
                        related_record_id TEXT,
                        is_read INTEGER NOT NULL DEFAULT 0 CHECK(is_read IN (0, 1)),
                        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        read_at TEXT,
                        event_key TEXT,
                        sender_user_id INTEGER,
                        target_scope TEXT,
                        batch_key TEXT,
                        FOREIGN KEY (recipient_user_id) REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
                        FOREIGN KEY (sender_user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
                    );
                    """
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_holiday_dates_status ON holiday_schedules(start_date, end_date, status);"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_holiday_employee ON holiday_schedules(employee_id, status);"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_work_exc_emp_date ON working_day_exceptions(employee_id, exception_date, status);"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_notifications_recipient ON notifications(recipient_user_id, is_read, id DESC);"
                )
                cursor.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedup
                    ON notifications(recipient_user_id, event_key)
                    WHERE event_key IS NOT NULL;
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (10, 'Added holiday_schedules, working_day_exceptions, and persistent notifications tables.');
                    """
                )

            # 14. Apply Version 11 (sender_user_id, target_scope, batch_key on notifications)
            if current_version < 11:
                existing_n_cols = {
                    row[1] for row in cursor.execute("PRAGMA table_info(notifications);").fetchall()
                }
                if "sender_user_id" not in existing_n_cols:
                    cursor.execute("ALTER TABLE notifications ADD COLUMN sender_user_id INTEGER;")
                if "target_scope" not in existing_n_cols:
                    cursor.execute("ALTER TABLE notifications ADD COLUMN target_scope TEXT;")
                if "batch_key" not in existing_n_cols:
                    cursor.execute("ALTER TABLE notifications ADD COLUMN batch_key TEXT;")
                cursor.execute(
                    """
                    INSERT INTO schema_version (version, description)
                    VALUES (11, 'Added sender_user_id, target_scope, and batch_key columns to notifications.');
                    """
                )

            # 15. Idempotent re-check for existing installations at target version
            if current_version >= 11:
                cursor.execute(DDL_DEPARTMENTS)
                cursor.execute(DDL_DESIGNATIONS)
                cursor.execute(DDL_EMPLOYEES)
                cursor.execute(DDL_USERS)
                cursor.execute(DDL_ATTENDANCE)
                cursor.execute(DDL_LEAVES)
                cursor.execute(DDL_PAYROLL)
                cursor.execute(DDL_PERFORMANCE_REVIEWS)
                cursor.execute(DDL_TASKS)
                cursor.execute(DDL_AUDIT_LOGS)
                cursor.execute(DDL_SYSTEM_SETTINGS)
                cursor.execute(DDL_ATTENDANCE_CORRECTION_REQUESTS)
                cursor.execute(DDL_TASK_DEADLINE_REQUESTS)
                for index_stmt in DDL_INDICES_V1 + DDL_INDICES_V2 + DDL_INDICES_V3 + DDL_INDICES_V4 + DDL_INDICES_V6 + DDL_INDICES_V7:
                    cursor.execute(index_stmt)
                cursor.execute("DROP VIEW IF EXISTS v_employee_details;")
                cursor.execute(DDL_VIEW_EMPLOYEE_DETAILS)

            cursor.close()
        return True

    except SchemaError:
        raise
    except Exception as exc:
        raise SchemaError(
            f"Failed to initialize or migrate database schema for target '{target_path}': {exc}"
        ) from exc


def get_schema_version(conn_or_path: Union[sqlite3.Connection, str, Path]) -> Optional[int]:
    """
    Retrieve the current schema version recorded in the database.

    Args:
        conn_or_path: Open sqlite3.Connection or path to database.

    Returns:
        int: Highest applied schema version number, or None if unversioned.
    """
    close_when_done = False
    if isinstance(conn_or_path, sqlite3.Connection):
        conn = conn_or_path
    else:
        conn = get_connection(conn_or_path)
        close_when_done = True

    try:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version';")
        if not cursor.fetchone():
            return None

        cursor.execute("SELECT MAX(version) FROM schema_version;")
        row = cursor.fetchone()
        return row[0] if row and row[0] is not None else None
    except sqlite3.Error:
        return None
    finally:
        if close_when_done:
            conn.close()


def verify_tables_exist(conn_or_path: Union[sqlite3.Connection, str, Path]) -> Tuple[bool, List[str]]:
    """
    Verify that all mandatory core tables exist in the target database.

    Args:
        conn_or_path: Open sqlite3.Connection or path to database.

    Returns:
        Tuple[bool, List[str]]: (all_exist, list_of_missing_tables)
    """
    close_when_done = False
    if isinstance(conn_or_path, sqlite3.Connection):
        conn = conn_or_path
    else:
        conn = get_connection(conn_or_path)
        close_when_done = True

    try:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        existing_tables = {row[0] for row in cursor.fetchall()}
        missing = [tbl for tbl in CORE_TABLES if tbl not in existing_tables]
        return (len(missing) == 0, missing)
    finally:
        if close_when_done:
            conn.close()
