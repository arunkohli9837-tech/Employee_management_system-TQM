"""
Centralized Configuration for Employee Management System.

Contains application metadata, UI window parameters, approved modules specification,
and academic quality goal tracking for BBAT104.
"""

from pathlib import Path
from typing import Dict, List

# Base Paths (dynamically resolved, no hardcoded machine paths)
BASE_DIR: Path = Path(__file__).resolve().parent.parent.parent
APP_DIR: Path = BASE_DIR / "app"
DOCS_DIR: Path = BASE_DIR / "docs"
DATA_DIR: Path = BASE_DIR / "data"
DEFAULT_DB_PATH: Path = DATA_DIR / "ems.db"
BACKUP_DIR: Path = BASE_DIR / "backups"

# Database Configuration
DB_TIMEOUT_SECONDS: float = 10.0
SCHEMA_VERSION: int = 11

# Security & Authentication Configuration
ROLE_ADMIN: str = "Admin"
ROLE_HR_MANAGER: str = "HR Manager"
ROLE_EMPLOYEE: str = "Employee"
APPROVED_ROLES: List[str] = [ROLE_ADMIN, ROLE_HR_MANAGER, ROLE_EMPLOYEE]

# Cryptographic Work Factor: OWASP recommended minimum for PBKDF2-HMAC-SHA256 (600,000 iterations)
PBKDF2_ITERATIONS: int = 600_000
PASSWORD_MIN_LENGTH: int = 8
MAX_LOGIN_ATTEMPTS: int = 5
LOGIN_COOLDOWN_SECONDS: int = 60

# Role-Based Module Access Permissions
ROLE_MODULE_ACCESS: Dict[str, List[str]] = {
    ROLE_ADMIN: [
        "Dashboard",
        "Employee Management",
        "Attendance & Leave",
        "Payroll Management",
        "Department & Designation",
        "Performance & Tasks",
        "User & Role Management",
        "Backup & Audit Logs",
    ],
    ROLE_HR_MANAGER: [
        "Dashboard",
        "Employee Management",
        "Attendance & Leave",
        "Payroll Management",
        "Department & Designation",
        "Performance & Tasks",
    ],
    ROLE_EMPLOYEE: [
        "Dashboard",
        "Employee Management",
        "Attendance & Leave",
        "Payroll Management",
        "Performance & Tasks",
    ],
}

# Application Metadata
APP_TITLE: str = "Employee Management System"
APP_VERSION: str = "0.1.0"
ACADEMIC_SUBJECT: str = "BBAT104 – Fundamentals of Total Quality Management"
ACADEMIC_SESSION: str = "2026–27"
QUALITY_GOAL: str = "Q01 – Improve Reliability"
DEVELOPMENT_STATUS: str = "Foundation Setup"

# UI Geometry & Appearance
DEFAULT_WINDOW_WIDTH: int = 1100
DEFAULT_WINDOW_HEIGHT: int = 700
MIN_WINDOW_WIDTH: int = 900
MIN_WINDOW_HEIGHT: int = 600
APPEARANCE_MODE: str = "System"
COLOR_THEME: str = "blue"

# Sidebar Navigation Specification (Consolidates all 10 approved functional domains cleanly)
MODULES: List[str] = [
    "Dashboard",
    "Employee Management",
    "Attendance & Leave",
    "Payroll Management",
    "Department & Designation",
    "Performance & Tasks",
    "User & Role Management",
    "Backup & Audit Logs",
]

MODULE_DESCRIPTIONS: Dict[str, str] = {
    "Dashboard": (
        "Central command center combining live operational KPI cards, embedded "
        "Reports & Analytics charts with overlay filters, and CSV data export."
    ),
    "Employee Management": (
        "Centralized employee directory table, personal details, professional records, "
        "contact info, and lifecycle status tracking."
    ),
    "Attendance & Leave": (
        "Unified daily attendance tracking (check-in/out, total hours, corrections) "
        "and leave application/approval workflow in tabular form."
    ),
    "Payroll Management": (
        "Salary structure configuration, deduction computations, allowance handling, "
        "payslip generation, and disbursement history."
    ),
    "Department & Designation": (
        "Organizational hierarchy management, department allocations, designations, "
        "and reporting authority structures."
    ),
    "Performance & Tasks": (
        "Unified 4-criteria employee performance appraisals and operational task "
        "assignment/progress tracking."
    ),
    "User & Role Management": (
        "Dedicated user credential provisioning, role assignment (Admin, HR Manager, "
        "Employee), linked employee mapping, and account activation safeguards."
    ),
    "Backup & Audit Logs": (
        "Live SQLite database database backup management, integrity verification, safe rollback "
        "restore, and centralized audit & application error monitoring."
    ),
    "Notifications": (
        "Role-aware Inbox for operational alerts, company holidays, approvals/rejections, "
        "and Admin/HR manual employee announcements."
    ),
}

# Explicitly Excluded Modules (Out of Approved Scope)
EXCLUDED_MODULES: List[str] = [
    "Recruitment Management",
    "Document Management",
]

PLANNED_USER_ROLES: List[str] = [
    "Admin",
    "HR Manager",
    "Employee",
]

PLANNED_RELIABILITY_FEATURES: List[Dict[str, str]] = [
    {
        "id": "Q01-F1",
        "name": "Auto Backup",
        "description": "Scheduled and triggered automated database snapshots with verification.",
    },
    {
        "id": "Q01-F2",
        "name": "Audit Log",
        "description": "Immutable chronological logging of all critical system transactions.",
    },
    {
        "id": "Q01-F3",
        "name": "Input Validation",
        "description": "Comprehensive client- and business-rule validation to prevent corrupted state.",
    },
    {
        "id": "Q01-F4",
        "name": "Error Recovery",
        "description": "Graceful degradation, database transaction rollbacks, and crash recovery.",
    },
    {
        "id": "Q01-F5",
        "name": "User Roles and Permissions",
        "description": "Role-based access control (Admin, HR Manager, Employee) protecting sensitive operations.",
    },
]

