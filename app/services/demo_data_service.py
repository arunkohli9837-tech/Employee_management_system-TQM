"""
Safe, Idempotent Demo Data Seeding Service for Employee Management System.

Implements Admin-only demonstration dataset population aligned with Schema v4
for fictional demonstration company context (Northstar Business Solutions):
- Department Codes D001-D004 stored cleanly in departments.department_code
- Designation Codes DES001-DES006 stored cleanly in designations.designation_code
- Preserves existing manually created core employees (Aarav Sharma, Kabir Verma,
  Meera Joshi) verbatim using their live SQLite IDs, codes, salaries, and DOJs
- Adds the 9 missing demo employees (target 12 total employees across 4 departments)
- Historical completed attendance records across 2026-12-01..2026-12-04 (respects DOJ,
  never interferes with today's clock-in)
- Leave requests covering Pending, Approved, and Rejected workflows with clear
  sample provenance remarks (no fabricated HR approvals or audit events)
- November 2026 payroll slips calculated via Decimal from actual saved SQLite salaries
- November 2026 4-criteria Performance Reviews including Punctuality
- 6 Task Management assignments transitioning through valid lifecycle states
- Optional, separately Admin-authorized CSPRNG user-account provisioning
  (never uses hardcoded passwords and never writes secrets to logs/backups)
"""

from datetime import date, datetime
from pathlib import Path
import re
import secrets
import string
from typing import Any, Dict, List, Optional, Tuple, Union
import sqlite3

from app.core import config
from app.core.security import hash_password, validate_password_complexity
from app.database.connection import get_connection, transaction
from app.services.audit_service import insert_audit_event_in_cursor, log_audit_event
from app.services.backup_service import BackupError, create_backup
from app.services.employee_service import (
    EMAIL_REGEX,
    FULL_NAME_REGEX,
    PHONE_REGEX,
    _validate_date_string,
)
from app.services.leave_service import (
    DEFAULT_ANNUAL_ENTITLEMENTS,
    LEAVE_TYPES,
    _parse_and_validate_dates,
)
from app.services.payroll_service import calculate_salary
from app.services.performance_service import _validate_rating
from app.services.rbac import (
    PERM_SYSTEM_BACKUP,
    PERM_SYSTEM_SETTINGS,
    PermissionDeniedError,
    enforce_permission,
)
from app.services.session import UserSession
from app.services.task_service import PRIORITIES, STATUSES


DEMO_COMPANY_NAME = "Northstar Business Solutions"


class DemoDataError(Exception):
    """Base exception for demo data seeding operations."""
    pass


class DemoDataConflictError(DemoDataError):
    """Raised when a demo identifier conflicts with an existing non-matching record."""
    pass


class DemoDataBackupError(DemoDataError):
    """Raised when the mandatory pre-seed backup fails."""
    pass


# ---------------------------------------------------------------------------
# Canonical Fictional Demonstration Dataset (Northstar Business Solutions)
# ---------------------------------------------------------------------------

DEMO_DEPARTMENTS: List[Dict[str, str]] = [
    {"department_code": "D001", "name": "Information Technology", "description": "Software and IT operations"},
    {"department_code": "D002", "name": "Human Resources", "description": "Employee and HR management"},
    {"department_code": "D003", "name": "Finance", "description": "Salary and financial management"},
    {"department_code": "D004", "name": "Operations", "description": "Daily business operations"},
]

DEMO_DESIGNATIONS: List[Dict[str, str]] = [
    {"designation_code": "DES001", "name": "Software Developer", "department": "Information Technology", "description": "Software design and engineering"},
    {"designation_code": "DES002", "name": "QA Analyst", "department": "Information Technology", "description": "Software quality assurance and testing"},
    {"designation_code": "DES003", "name": "HR Manager", "department": "Human Resources", "description": "Human resource operations leadership"},
    {"designation_code": "DES004", "name": "HR Executive", "department": "Human Resources", "description": "Employee coordination and administration"},
    {"designation_code": "DES005", "name": "Accountant", "department": "Finance", "description": "Payroll accounting and financial records"},
    {"designation_code": "DES006", "name": "Operations Executive", "department": "Operations", "description": "Daily operational execution"},
]

CORE_PRESERVED_KEYS = ("EMP001", "EMP002", "EMP003")

DEMO_EMPLOYEES: List[Dict[str, Any]] = [
    {
        "employee_code": "EMP001",
        "full_name": "Aarav Sharma",
        "department": "Information Technology",
        "designation": "Software Developer",
        "email": "aarav@example.com",
        "phone": "9000001001",
        "date_of_joining": "2026-02-10",
        "basic_salary": 45000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP002",
        "full_name": "Meera Joshi",
        "department": "Human Resources",
        "designation": "HR Manager",
        "email": "meera@example.com",
        "phone": "9000001002",
        "date_of_joining": "2026-03-05",
        "basic_salary": 55000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP003",
        "full_name": "Kabir Verma",
        "department": "Information Technology",
        "designation": "QA Analyst",
        "email": "kabir@example.com",
        "phone": "9000001003",
        "date_of_joining": "2026-05-17",
        "basic_salary": 38000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP004",
        "full_name": "Ananya Singh",
        "department": "Finance",
        "designation": "Accountant",
        "email": "ananya@example.com",
        "phone": "9000001004",
        "date_of_joining": "2026-04-21",
        "basic_salary": 42000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP005",
        "full_name": "Riya Kapoor",
        "department": "Operations",
        "designation": "Operations Executive",
        "email": "riya@example.com",
        "phone": "9000001005",
        "date_of_joining": "2026-06-12",
        "basic_salary": 32000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP006",
        "full_name": "Devika Nair",
        "department": "Information Technology",
        "designation": "Software Developer",
        "email": "devika@example.com",
        "phone": "9000001006",
        "date_of_joining": "2025-08-11",
        "basic_salary": 52000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP007",
        "full_name": "Ishaan Malhotra",
        "department": "Information Technology",
        "designation": "QA Analyst",
        "email": "ishaan@example.com",
        "phone": "9000001007",
        "date_of_joining": "2026-01-19",
        "basic_salary": 41000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP008",
        "full_name": "Nisha Rawat",
        "department": "Human Resources",
        "designation": "HR Executive",
        "email": "nisha@example.com",
        "phone": "9000001008",
        "date_of_joining": "2025-11-03",
        "basic_salary": 36000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP009",
        "full_name": "Saurabh Gupta",
        "department": "Finance",
        "designation": "Accountant",
        "email": "saurabh@example.com",
        "phone": "9000001009",
        "date_of_joining": "2024-07-08",
        "basic_salary": 46000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP010",
        "full_name": "Priya Bansal",
        "department": "Finance",
        "designation": "Accountant",
        "email": "priya@example.com",
        "phone": "9000001010",
        "date_of_joining": "2026-08-17",
        "basic_salary": 39500.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP011",
        "full_name": "Vivek Bisht",
        "department": "Operations",
        "designation": "Operations Executive",
        "email": "vivek@example.com",
        "phone": "9000001011",
        "date_of_joining": "2025-09-15",
        "basic_salary": 34000.00,
        "employment_status": "Active",
    },
    {
        "employee_code": "EMP012",
        "full_name": "Pooja Negi",
        "department": "Operations",
        "designation": "Operations Executive",
        "email": "pooja@example.com",
        "phone": "9000001012",
        "date_of_joining": "2026-07-06",
        "basic_salary": 35500.00,
        "employment_status": "Active",
    },
]

DEMO_ATTENDANCE: List[Dict[str, str]] = [
    {"employee_code": "EMP001", "date": "2026-12-01", "check_in": "09:04:00", "check_out": "18:02:00", "status": "Present"},
    {"employee_code": "EMP003", "date": "2026-12-01", "check_in": "09:16:00", "check_out": "17:48:00", "status": "Present"},
    {"employee_code": "EMP002", "date": "2026-12-02", "check_in": "09:10:00", "check_out": "18:05:00", "status": "Present"},
    {"employee_code": "EMP008", "date": "2026-12-02", "check_in": "09:07:00", "check_out": "17:59:00", "status": "Present"},
    {"employee_code": "EMP010", "date": "2026-12-03", "check_in": "09:22:00", "check_out": "18:10:00", "status": "Present"},
    {"employee_code": "EMP012", "date": "2026-12-04", "check_in": "08:58:00", "check_out": "17:40:00", "status": "Present"},
    {"employee_code": "EMP006", "date": "2026-12-01", "check_in": "09:12:00", "check_out": "18:03:00", "status": "Present"},
    {"employee_code": "EMP007", "date": "2026-12-02", "check_in": "09:19:00", "check_out": "17:58:00", "status": "Present"},
    {"employee_code": "EMP009", "date": "2026-12-03", "check_in": "09:03:00", "check_out": "18:11:00", "status": "Present"},
    {"employee_code": "EMP011", "date": "2026-12-04", "check_in": "09:08:00", "check_out": "18:00:00", "status": "Present"},
]

DEMO_LEAVES: List[Dict[str, Any]] = [
    {
        "employee_code": "EMP001",
        "leave_type": "Earned Leave",
        "start_date": "2026-12-14",
        "end_date": "2026-12-15",
        "reason": "Family function",
        "status": "Pending",
        "decision_remarks": None,
    },
    {
        "employee_code": "EMP003",
        "leave_type": "Sick Leave",
        "start_date": "2026-12-17",
        "end_date": "2026-12-18",
        "reason": "Medical appointment",
        "status": "Approved",
        "decision_remarks": "Approved based on available leave balance.",
    },
    {
        "employee_code": "EMP012",
        "leave_type": "Casual Leave",
        "start_date": "2026-12-21",
        "end_date": "2026-12-21",
        "reason": "Personal appointment",
        "status": "Rejected",
        "decision_remarks": "Requested dates conflict with planned operational coverage.",
    },
    {
        "employee_code": "EMP008",
        "leave_type": "Earned Leave",
        "start_date": "2026-12-24",
        "end_date": "2026-12-25",
        "reason": "Family travel",
        "status": "Pending",
        "decision_remarks": None,
    },
]

DEMO_PAYROLL: List[Dict[str, Any]] = [
    {
        "employee_code": "EMP001",
        "month": 11,
        "year": 2026,
        "allowances": 2500.00,
        "deductions": 800.00,
        "payment_status": "Paid",
        "payment_date": "2026-11-30 17:00:00",
        "remarks": "November 2026 demo salary (fictional adjustment) [Demo Data]",
    },
    {
        "employee_code": "EMP002",
        "month": 11,
        "year": 2026,
        "allowances": 4000.00,
        "deductions": 1600.00,
        "payment_status": "Paid",
        "payment_date": "2026-11-30 17:00:00",
        "remarks": "November 2026 demo salary (fictional adjustment) [Demo Data]",
    },
    {
        "employee_code": "EMP003",
        "month": 11,
        "year": 2026,
        "allowances": 1800.00,
        "deductions": 650.00,
        "payment_status": "Paid",
        "payment_date": "2026-11-30 17:00:00",
        "remarks": "November 2026 demo salary (fictional adjustment) [Demo Data]",
    },
    {
        "employee_code": "EMP010",
        "month": 11,
        "year": 2026,
        "allowances": 2200.00,
        "deductions": 900.00,
        "payment_status": "Paid",
        "payment_date": "2026-11-30 17:00:00",
        "remarks": "November 2026 demo salary (fictional adjustment) [Demo Data]",
    },
    {
        "employee_code": "EMP004",
        "month": 11,
        "year": 2026,
        "allowances": 3000.00,
        "deductions": 1000.00,
        "payment_status": "Paid",
        "payment_date": "2026-11-30 17:00:00",
        "remarks": "November 2026 demo salary (fictional adjustment) [Demo Data]",
    },
]

# 4-criteria equal-weight scoring:
# Aarav: (4 + 5 + 4 + 4) / 4 = 4.25
# Kabir: (3 + 4 + 4 + 5) / 4 = 4.00
# Devika: (5 + 4 + 4 + 4) / 4 = 4.25
# Ananya: (4 + 4 + 5 + 4) / 4 = 4.25
DEMO_PERFORMANCE: List[Dict[str, Any]] = [
    {
        "employee_code": "EMP001",
        "review_period": "November 2026",
        "technical_rating": 4,
        "quality_rating": 5,
        "communication_rating": 4,
        "punctuality_rating": 4,
        "feedback": "Consistently delivered development tasks and collaborated effectively with team members.",
        "goals": "Maintain reliable delivery standards across core portal features",
        "status": "Finalized",
    },
    {
        "employee_code": "EMP003",
        "review_period": "November 2026",
        "technical_rating": 3,
        "quality_rating": 4,
        "communication_rating": 4,
        "punctuality_rating": 5,
        "feedback": "Demonstrated reliable testing practices and should continue improving technical documentation.",
        "goals": "Expand regression coverage for payroll and attendance modules",
        "status": "Finalized",
    },
    {
        "employee_code": "EMP006",
        "review_period": "November 2026",
        "technical_rating": 5,
        "quality_rating": 4,
        "communication_rating": 4,
        "punctuality_rating": 4,
        "feedback": "Showed strong problem-solving ability and dependable project delivery.",
        "goals": "Lead architecture review sessions for service-layer enhancements",
        "status": "Finalized",
    },
    {
        "employee_code": "EMP004",
        "review_period": "November 2026",
        "technical_rating": 4,
        "quality_rating": 4,
        "communication_rating": 5,
        "punctuality_rating": 4,
        "feedback": "Maintained accuracy in financial records and communicated clearly with stakeholders.",
        "goals": "Enhance monthly payroll verification workflow",
        "status": "Finalized",
    },
]

LEGACY_GENERIC_DEMO_TASKS: Tuple[Tuple[str, str, str], ...] = (
    (
        "Employee Portal UI Review",
        "Review employee portal changes and document usability improvements.",
        "2026-12-12",
    ),
    (
        "Payroll Calculation Testing",
        "Validate payroll calculations and report any discrepancies.",
        "2026-12-16",
    ),
    (
        "Employee Records Verification",
        "Verify employee master records and identify incomplete details.",
        "2026-12-18",
    ),
    (
        "Monthly Operations Report",
        "Prepare a summary of monthly operational activities.",
        "2026-12-22",
    ),
    (
        "Code Quality Review",
        "Review code quality and identify maintainability improvements.",
        "2026-12-19",
    ),
    (
        "Financial Reconciliation",
        "Reconcile sample monthly financial records.",
        "2026-12-23",
    ),
    (
        "Update Employee Portal",
        "Improve employee portal layout and usability.",
        "2026-12-15",
    ),
    (
        "Test Payroll Module",
        "Verify payroll calculations and error handling.",
        "2026-12-18",
    ),
    (
        "Monthly Operations Checklist",
        "Complete and verify monthly operations checklist.",
        "2026-11-30",
    ),
)

PROJECT_DEMO_TASKS: List[Dict[str, str]] = [
    {
        "project": "Hospital Management System",
        "department": "Information Technology",
        "designation": "Software Developer",
        "employee_name": "Aarav Sharma",
        "employee_code": "EMP001",
        "title": "Develop Patient Registration & Appointment Module",
        "description": (
            "Implement patient registration, patient profile management, doctor appointment scheduling, "
            "form validation, and database integration for the Hospital Management System."
        ),
        "priority": "High",
        "due_date": "2026-12-18",
        "status": "In Progress",
    },
    {
        "project": "Hospital Management System",
        "department": "Information Technology",
        "designation": "QA Analyst",
        "employee_name": "Kabir Verma",
        "employee_code": "EMP003",
        "title": "Test Patient Registration & Appointment Features",
        "description": (
            "Prepare test cases and verify patient registration, appointment booking, input validation, "
            "duplicate prevention, and expected application behavior. Record any identified issues for "
            "the development team. (Project: Hospital Management System)"
        ),
        "priority": "High",
        "due_date": "2026-12-20",
        "status": "Pending",
    },
    {
        "project": "E-Commerce Website",
        "department": "Information Technology",
        "designation": "Software Developer",
        "employee_name": "Devika Nair",
        "employee_code": "EMP006",
        "title": "Develop Product Catalog & Shopping Cart",
        "description": (
            "Build product listing, category filtering, product details, shopping cart operations, "
            "quantity updates, and cart data persistence for the E-Commerce Website."
        ),
        "priority": "High",
        "due_date": "2026-12-22",
        "status": "In Progress",
    },
    {
        "project": "E-Commerce Website",
        "department": "Information Technology",
        "designation": "QA Analyst",
        "employee_name": "Ishaan Malhotra",
        "employee_code": "EMP007",
        "title": "Test Checkout, Payments & Order Flow",
        "description": (
            "Verify checkout forms, order confirmation, payment status handling, cart calculations, "
            "and negative test cases for the E-Commerce Website."
        ),
        "priority": "High",
        "due_date": "2026-12-24",
        "status": "Pending",
    },
    {
        "project": "New Office Expansion",
        "department": "Human Resources",
        "designation": "HR Manager",
        "employee_name": "Meera Joshi",
        "employee_code": "EMP002",
        "title": "Prepare Staffing & Recruitment Plan",
        "description": (
            "Identify the staffing requirements for the new office, prepare hiring priorities, "
            "estimate workforce needs, and coordinate staffing plans with management. "
            "(Project: New Office Expansion)"
        ),
        "priority": "High",
        "due_date": "2026-12-16",
        "status": "In Progress",
    },
    {
        "project": "New Office Expansion",
        "department": "Human Resources",
        "designation": "HR Executive",
        "employee_name": "Nisha Rawat",
        "employee_code": "EMP008",
        "title": "Coordinate New Employee Onboarding",
        "description": (
            "Prepare onboarding schedules, joining formalities, orientation requirements, employee induction "
            "materials, and departmental coordination for the new office. (Project: New Office Expansion)"
        ),
        "priority": "Medium",
        "due_date": "2026-12-19",
        "status": "Pending",
    },
    {
        "project": "Hospital Management System",
        "department": "Finance",
        "designation": "Accountant",
        "employee_name": "Ananya Singh",
        "employee_code": "EMP004",
        "title": "Prepare Project Budget & Cost Estimates",
        "description": (
            "Prepare the estimated development budget, identify major project expense categories, "
            "calculate projected resource costs, and submit a financial summary for management review. "
            "(Project: Hospital Management System)"
        ),
        "priority": "High",
        "due_date": "2026-12-17",
        "status": "Pending",
    },
    {
        "project": "E-Commerce Website",
        "department": "Finance",
        "designation": "Accountant",
        "employee_name": "Saurabh Gupta",
        "employee_code": "EMP009",
        "title": "Track Development Expenses & Vendor Bills",
        "description": (
            "Maintain project expense records, reconcile vendor invoices, monitor approved spending, "
            "and prepare a periodic cost summary for the E-Commerce Website project."
        ),
        "priority": "Medium",
        "due_date": "2026-12-21",
        "status": "In Progress",
    },
    {
        "project": "New Office Expansion",
        "department": "Finance",
        "designation": "Accountant",
        "employee_name": "Priya Bansal",
        "employee_code": "EMP010",
        "title": "Prepare Office Setup Expense Statement",
        "description": (
            "Compile office setup expenses, organize supplier quotations, prepare the estimated equipment "
            "and infrastructure budget, and report expected costs to management. (Project: New Office Expansion)"
        ),
        "priority": "Medium",
        "due_date": "2026-12-23",
        "status": "Pending",
    },
    {
        "project": "New Office Expansion",
        "department": "Operations",
        "designation": "Operations Executive",
        "employee_name": "Riya Kapoor",
        "employee_code": "EMP005",
        "title": "Coordinate Office Setup & Vendor Deliveries",
        "description": (
            "Coordinate furniture, office equipment, supplier deliveries, installation schedules, "
            "and operational readiness activities for the new office. (Project: New Office Expansion)"
        ),
        "priority": "High",
        "due_date": "2026-12-18",
        "status": "In Progress",
    },
    {
        "project": "New Office Expansion",
        "department": "Operations",
        "designation": "Operations Executive",
        "employee_name": "Vivek Bisht",
        "employee_code": "EMP011",
        "title": "Manage Equipment Installation & Asset Setup",
        "description": (
            "Coordinate installation of workstations, office equipment, internet connectivity, "
            "equipment tagging, and asset handover procedures. (Project: New Office Expansion)"
        ),
        "priority": "Medium",
        "due_date": "2026-12-26",
        "status": "Pending",
    },
    {
        "project": "Hospital Management System",
        "department": "Operations",
        "designation": "Operations Executive",
        "employee_name": "Pooja Negi",
        "employee_code": "EMP012",
        "title": "Coordinate Client Training & Project Handover",
        "description": (
            "Prepare client training schedules, coordinate user orientation sessions, organize handover "
            "documentation, and track operational readiness for the Hospital Management System."
        ),
        "priority": "Medium",
        "due_date": "2026-12-28",
        "status": "Pending",
    },
]

DEMO_TASKS: List[Dict[str, str]] = PROJECT_DEMO_TASKS

DEMO_USER_ACCOUNTS: List[Dict[str, str]] = [
    {
        "username": "hr_meera",
        "role": config.ROLE_HR_MANAGER,
        "employee_code": "EMP002",
        "employee_name": "Meera Joshi",
    },
    {
        "username": "emp_aarav",
        "role": config.ROLE_EMPLOYEE,
        "employee_code": "EMP001",
        "employee_name": "Aarav Sharma",
    },
    {
        "username": "emp_kabir",
        "role": config.ROLE_EMPLOYEE,
        "employee_code": "EMP003",
        "employee_name": "Kabir Verma",
    },
    {
        "username": "emp_pooja",
        "role": config.ROLE_EMPLOYEE,
        "employee_code": "EMP012",
        "employee_name": "Pooja Negi",
    },
]


# ---------------------------------------------------------------------------
# Internal Validation, Dynamic Resolution & Security Helpers
# ---------------------------------------------------------------------------

REQUIRED_TABLES = (
    "schema_version",
    "departments",
    "designations",
    "employees",
    "users",
    "attendance",
    "leaves",
    "payroll",
    "performance_reviews",
    "tasks",
    "audit_logs",
)


def _enforce_demo_admin_access(actor_session: Optional[UserSession]) -> None:
    """Ensure only an authenticated Admin with system settings/backup permissions may proceed."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required to manage demo data.")
    if actor_session.role != config.ROLE_ADMIN:
        raise PermissionDeniedError("Access Denied: Only Administrators may load demo data.")
    enforce_permission(actor_session, PERM_SYSTEM_SETTINGS)
    enforce_permission(actor_session, PERM_SYSTEM_BACKUP)


def _validate_schema(db_path: Path) -> None:
    """Verify target database exists and contains all required v4 tables & columns."""
    if not db_path.is_file():
        raise DemoDataError(f"Database file '{db_path}' does not exist.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        present = {row["name"] for row in cursor.fetchall()}
        missing = [t for t in REQUIRED_TABLES if t not in present]
        if missing:
            raise DemoDataError(f"Schema validation failed. Missing tables: {missing}")

        for tbl, col in (
            ("departments", "department_code"),
            ("designations", "designation_code"),
            ("performance_reviews", "punctuality_rating"),
        ):
            cursor.execute(f"PRAGMA table_info({tbl});")
            cols = {r["name"] for r in cursor.fetchall()}
            if col not in cols:
                raise DemoDataError(f"Schema upgrade required: '{tbl}.{col}' is missing.")
        cursor.close()
    finally:
        conn.close()


def _generate_secure_demo_password(length: int = 14) -> str:
    """
    Generate a cryptographically random password satisfying complexity policy.
    Uses Python's secrets module (CSPRNG). Never persisted in plaintext.
    """
    if length < max(config.PASSWORD_MIN_LENGTH, 12):
        length = 14
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    special = "!@#$%^&*()-_=+"
    all_chars = upper + lower + digits + special

    chars = [
        secrets.choice(upper),
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(digits),
        secrets.choice(special),
        secrets.choice(special),
    ]
    chars.extend(secrets.choice(all_chars) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    pwd = "".join(chars)
    valid, reason = validate_password_complexity(pwd)
    if not valid:
        raise DemoDataError(f"Generated password failed complexity verification: {reason}")
    return pwd


def _next_available_code(prefix: str, used_codes: set, start_num: int = 1, width: int = 3) -> str:
    """Allocate the next unused uppercase code like DES007 or EMP013."""
    num = start_num
    while True:
        candidate = f"{prefix}{num:0{width}d}".upper()
        if candidate not in used_codes:
            used_codes.add(candidate)
            return candidate
        num += 1


def _plan_departments(cursor: sqlite3.Cursor) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """
    Inspect existing departments cleanly without mutating records.
    Returns mapping dept_name -> plan entry and conflict list.
    """
    cursor.execute("SELECT id, department_code, name, description FROM departments;")
    rows = cursor.fetchall()
    by_name = {(r["name"] or "").strip().lower(): r for r in rows}
    by_code = {
        (r["department_code"] or "").strip().upper(): r
        for r in rows
        if r["department_code"]
    }

    plan: Dict[str, Dict[str, Any]] = {}
    conflicts: List[str] = []

    for dept in DEMO_DEPARTMENTS:
        code = dept["department_code"].strip().upper()
        name = dept["name"].strip()
        existing_name = by_name.get(name.lower())
        existing_code = by_code.get(code)

        if existing_code and existing_code["name"].strip().lower() != name.lower():
            conflicts.append(
                f"Department code '{code}' already belongs to existing department '{existing_code['name']}'."
            )
            continue

        if existing_name:
            plan[name] = {
                "action": "preserve",
                "id": existing_name["id"],
                "department_code": existing_name["department_code"],
                "needs_code_backfill": existing_name["department_code"] is None,
                "target_code": code,
                "name": existing_name["name"],
                "description": existing_name["description"],
            }
        else:
            plan[name] = {
                "action": "insert",
                "id": None,
                "department_code": code,
                "name": name,
                "description": dept["description"],
            }

    return plan, conflicts


def _is_variant_or_same_role(existing_name: str, existing_dept: str, target_name: str, target_dept: str) -> str:
    """
    Classify how an existing designation with a matching code relates to a demo designation:
    - 'exact': same name and department
    - 'typo_variant': same department and minor truncation/prefix variant (e.g., 'HR Manage' vs 'HR Manager')
    - 'moved_dept': identical designation name stored under a different department
    - 'conflict': genuinely different entity
    """
    en = existing_name.strip().lower()
    ed = existing_dept.strip().lower()
    tn = target_name.strip().lower()
    td = target_dept.strip().lower()

    if en == tn and ed == td:
        return "exact"
    if ed == td and len(en) >= 5 and (tn.startswith(en) or en.startswith(tn)):
        return "typo_variant"
    if en == tn and ed != td:
        return "moved_dept"
    return "conflict"


def _plan_designations(
    cursor: sqlite3.Cursor,
    dept_plan: Dict[str, Dict[str, Any]],
) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], List[str], List[str]]:
    """
    Inspect designations cleanly. Preserves manual rows verbatim and reports real conflicts.
    """
    cursor.execute(
        """
        SELECT d.id, d.designation_code, d.department_id, d.name, d.description, dept.name AS dept_name
        FROM designations d
        JOIN departments dept ON d.department_id = dept.id;
        """
    )
    rows = cursor.fetchall()

    by_dept_name: Dict[Tuple[str, str], sqlite3.Row] = {
        ((r["dept_name"] or "").strip().lower(), (r["name"] or "").strip().lower()): r
        for r in rows
    }
    by_code: Dict[str, sqlite3.Row] = {
        (r["designation_code"] or "").strip().upper(): r
        for r in rows
        if r["designation_code"]
    }
    used_codes = set(by_code.keys())

    # Track designations referenced by new demo employees EMP004-EMP012
    needed_for_remaining = {
        (e["department"], e["designation"])
        for e in DEMO_EMPLOYEES
        if e["employee_code"] not in CORE_PRESERVED_KEYS
    }

    plan: Dict[Tuple[str, str], Dict[str, Any]] = {}
    conflicts: List[str] = []
    notes: List[str] = []

    for desig in DEMO_DESIGNATIONS:
        code = desig["designation_code"].strip().upper()
        dept_name = desig["department"].strip()
        name = desig["name"].strip()
        key = (dept_name, name)

        existing = by_dept_name.get((dept_name.lower(), name.lower()))
        if existing:
            plan[key] = {
                "action": "preserve",
                "id": existing["id"],
                "designation_code": existing["designation_code"],
                "needs_code_backfill": existing["designation_code"] is None,
                "target_code": code,
                "department": dept_name,
                "name": existing["name"],
            }
            continue

        by_c = by_code.get(code)
        if by_c:
            rel = _is_variant_or_same_role(by_c["name"], by_c["dept_name"], name, dept_name)
            if rel == "conflict":
                conflicts.append(
                    f"Designation code '{code}' already belongs to '{by_c['name']}' ({by_c['dept_name']})."
                )
                continue
            if rel == "typo_variant" and key not in needed_for_remaining:
                # Preserve minor manual label variant (e.g. 'HR Manage' in Human Resources) untouched
                plan[key] = {
                    "action": "preserve",
                    "id": by_c["id"],
                    "designation_code": by_c["designation_code"],
                    "needs_code_backfill": False,
                    "target_code": by_c["designation_code"],
                    "department": by_c["dept_name"],
                    "name": by_c["name"],
                }
                notes.append(
                    f"Preserved existing designation [{by_c['designation_code']}] '{by_c['name']}' "
                    f"({by_c['dept_name']}) without modification."
                )
                continue

            # Same role name in a different department (e.g. DES006 Operations Executive in Finance):
            # Preserve existing row verbatim and insert missing target-department designation with next safe code.
            alt_code = _next_available_code("DES", used_codes, start_num=7)
            plan[key] = {
                "action": "insert",
                "id": None,
                "designation_code": alt_code,
                "department": dept_name,
                "name": name,
                "description": desig["description"],
            }
            notes.append(
                f"Preserved existing [{by_c['designation_code']}] '{by_c['name']}' ({by_c['dept_name']}); "
                f"mapped missing '{name}' under '{dept_name}' to safe code '{alt_code}'."
            )
            continue

        used_codes.add(code)
        plan[key] = {
            "action": "insert",
            "id": None,
            "designation_code": code,
            "department": dept_name,
            "name": name,
            "description": desig["description"],
        }

    return plan, conflicts, notes


def _plan_employees(cursor: sqlite3.Cursor) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str]]:
    """
    Dynamically inspect existing employees.
    Never assumes employee IDs or codes; matches core existing records cleanly by name/code,
    preserves every existing attribute verbatim, and detects ambiguous matches or collisions.
    """
    cursor.execute(
        """
        SELECT e.id, e.employee_code, e.full_name, e.email, e.phone,
               e.date_of_joining, e.designation_id, e.basic_salary, e.employment_status,
               d.name AS designation_name, dept.name AS department_name
        FROM employees e
        JOIN designations d ON e.designation_id = d.id
        JOIN departments dept ON d.department_id = dept.id
        ORDER BY e.id ASC;
        """
    )
    rows = cursor.fetchall()

    rows_by_name: Dict[str, List[sqlite3.Row]] = {}
    rows_by_code: Dict[str, sqlite3.Row] = {}
    rows_by_email: Dict[str, sqlite3.Row] = {}
    used_codes = set()

    for r in rows:
        norm_name = " ".join((r["full_name"] or "").strip().lower().split())
        rows_by_name.setdefault(norm_name, []).append(r)
        code_u = (r["employee_code"] or "").strip().upper()
        if code_u:
            rows_by_code[code_u] = r
            used_codes.add(code_u)
        if r["email"]:
            rows_by_email[r["email"].strip().lower()] = r

    plan: Dict[str, Dict[str, Any]] = {}
    conflicts: List[str] = []
    notes: List[str] = []

    for emp in DEMO_EMPLOYEES:
        key_code = emp["employee_code"].strip().upper()
        name = emp["full_name"].strip()
        norm_name = " ".join(name.lower().split())
        email = emp["email"].strip().lower()
        is_core = key_code in CORE_PRESERVED_KEYS

        # 1. Exact full_name match (supports manual custom codes/IDs/salaries/emails)
        name_matches = rows_by_name.get(norm_name, [])
        if len(name_matches) > 1:
            conflicts.append(
                f"Ambiguous existing employee match: {len(name_matches)} records found for '{name}'."
            )
            continue

        if len(name_matches) == 1:
            matched = name_matches[0]
            email_owner = rows_by_email.get(email)
            if email_owner and email_owner["id"] != matched["id"]:
                conflicts.append(
                    f"Ambiguous employee record for '{name}': template email '{email}' belongs to ID #{email_owner['id']}."
                )
                continue

            plan[key_code] = {
                "action": "preserve",
                "key": key_code,
                "id": matched["id"],
                "employee_code": matched["employee_code"],
                "full_name": matched["full_name"],
                "email": matched["email"],
                "phone": matched["phone"],
                "date_of_joining": matched["date_of_joining"],
                "designation_id": matched["designation_id"],
                "department_name": matched["department_name"],
                "designation_name": matched["designation_name"],
                "basic_salary": float(matched["basic_salary"]),
                "employment_status": matched["employment_status"],
            }
            continue

        # 2. Missing by name -> verify code and email safety before insertion
        code_owner = rows_by_code.get(key_code)
        email_owner = rows_by_email.get(email)

        if email_owner:
            conflicts.append(
                f"Identifier conflict: Email '{email}' already belongs to existing employee "
                f"'{email_owner['employee_code']}' ({email_owner['full_name']})."
            )
            continue

        assigned_code = key_code
        if code_owner:
            if is_core:
                conflicts.append(
                    f"Identifier conflict: Employee code '{key_code}' already belongs to existing "
                    f"employee '{code_owner['full_name']}' ({code_owner['email'] or 'no email'})."
                )
                continue
            assigned_code = _next_available_code("EMP", used_codes, start_num=4)
            notes.append(
                f"Preferred code '{key_code}' already assigned to '{code_owner['full_name']}'; "
                f"assigned non-conflicting code '{assigned_code}' for '{name}'."
            )
        else:
            used_codes.add(assigned_code)

        plan[key_code] = {
            "action": "insert",
            "key": key_code,
            "id": None,
            "employee_code": assigned_code,
            "full_name": name,
            "department": emp["department"],
            "designation": emp["designation"],
            "email": email,
            "phone": emp["phone"].strip(),
            "date_of_joining": emp["date_of_joining"].strip(),
            "basic_salary": round(float(emp["basic_salary"]), 2),
            "employment_status": emp["employment_status"].strip().title(),
        }

    return plan, conflicts, notes


def _build_full_plan(cursor: sqlite3.Cursor) -> Dict[str, Any]:
    """Scan the entire database and classify all entities into preserve / insert / skip / conflicts."""
    dept_plan, dept_conflicts = _plan_departments(cursor)
    desig_plan, desig_conflicts, desig_notes = _plan_designations(cursor, dept_plan)
    emp_plan, emp_conflicts, emp_notes = _plan_employees(cursor)

    conflicts = dept_conflicts + desig_conflicts + emp_conflicts
    notes = desig_notes + emp_notes

    today_str = date.today().isoformat()

    att_plan: List[Dict[str, Any]] = []
    for rec in DEMO_ATTENDANCE:
        emp_info = emp_plan.get(rec["employee_code"])
        if not emp_info:
            continue
        att_date = rec["date"].strip()
        doj = emp_info["date_of_joining"]
        emp_id = emp_info["id"]

        if att_date < doj or att_date == today_str:
            reason = (
                f"Attendance date {att_date} precedes {emp_info['full_name']} joining date ({doj})."
                if att_date < doj
                else f"Attendance date {att_date} matches today ({today_str}); skipped to protect daily clock-in."
            )
            notes.append(reason)
            att_plan.append({"action": "skip", "rec": rec, "reason": reason})
            continue

        if emp_id is not None:
            cursor.execute(
                "SELECT id, check_in, check_out FROM attendance WHERE employee_id = ? AND date = ?;",
                (emp_id, att_date),
            )
            existing = cursor.fetchone()
            if existing:
                if existing["check_in"] == rec["check_in"] and existing["check_out"] == rec["check_out"]:
                    att_plan.append({"action": "already_existing", "rec": rec, "id": existing["id"]})
                else:
                    att_plan.append({"action": "skip", "rec": rec, "reason": f"Manual attendance exists for {emp_info['full_name']} on {att_date}."})
                continue

        att_plan.append({"action": "insert", "rec": rec})

    leave_plan: List[Dict[str, Any]] = []
    for lv in DEMO_LEAVES:
        emp_info = emp_plan.get(lv["employee_code"])
        if not emp_info:
            continue
        emp_id = emp_info["id"]
        leave_type = lv["leave_type"].strip()
        if emp_id is not None:
            cursor.execute(
                """
                SELECT id FROM leaves
                WHERE employee_id = ? AND leave_type = ? AND start_date = ? AND end_date = ?;
                """,
                (emp_id, leave_type, lv["start_date"], lv["end_date"]),
            )
            existing = cursor.fetchone()
            if existing:
                leave_plan.append({"action": "already_existing", "lv": lv, "id": existing["id"]})
                continue

            cursor.execute(
                """
                SELECT id FROM leaves
                WHERE employee_id = ?
                  AND status IN ('Pending', 'Approved')
                  AND NOT (end_date < ? OR start_date > ?);
                """,
                (emp_id, lv["start_date"], lv["end_date"]),
            )
            if cursor.fetchone():
                leave_plan.append(
                    {
                        "action": "skip",
                        "lv": lv,
                        "reason": f"Overlapping active leave exists for {emp_info['full_name']} ({lv['start_date']}..{lv['end_date']}).",
                    }
                )
                continue

        leave_plan.append({"action": "insert", "lv": lv})

    payroll_plan: List[Dict[str, Any]] = []
    for pay in DEMO_PAYROLL:
        emp_info = emp_plan.get(pay["employee_code"])
        if not emp_info:
            continue
        emp_id = emp_info["id"]
        calc = calculate_salary(
            basic_salary=emp_info["basic_salary"],
            allowances=pay["allowances"],
            deductions=pay["deductions"],
        )
        if emp_id is not None:
            cursor.execute(
                """
                SELECT id, basic_salary, allowances, deductions, net_salary
                FROM payroll
                WHERE employee_id = ? AND month = ? AND year = ?;
                """,
                (emp_id, pay["month"], pay["year"]),
            )
            existing = cursor.fetchone()
            if existing:
                if (
                    round(float(existing["allowances"]), 2) == calc["allowances"]
                    and round(float(existing["deductions"]), 2) == calc["deductions"]
                    and round(float(existing["net_salary"]), 2) == calc["net_salary"]
                ):
                    payroll_plan.append({"action": "already_existing", "pay": pay, "calc": calc, "id": existing["id"]})
                else:
                    payroll_plan.append(
                        {
                            "action": "skip",
                            "pay": pay,
                            "calc": calc,
                            "reason": f"Existing {pay['month']:02d}/{pay['year']} payroll preserved for {emp_info['full_name']}.",
                        }
                    )
                continue

        payroll_plan.append({"action": "insert", "pay": pay, "calc": calc})

    perf_plan: List[Dict[str, Any]] = []
    for rev in DEMO_PERFORMANCE:
        emp_info = emp_plan.get(rev["employee_code"])
        if not emp_info:
            continue
        emp_id = emp_info["id"]
        r_tech = _validate_rating(rev["technical_rating"], "Technical")
        r_qual = _validate_rating(rev["quality_rating"], "Quality")
        r_comm = _validate_rating(rev["communication_rating"], "Communication")
        r_punct = _validate_rating(rev["punctuality_rating"], "Punctuality")
        overall = round((r_tech + r_qual + r_comm + r_punct) / 4.0, 2)

        if emp_id is not None:
            cursor.execute(
                """
                SELECT id, technical_rating, quality_rating, communication_rating, punctuality_rating, feedback
                FROM performance_reviews
                WHERE employee_id = ? AND review_period = ?;
                """,
                (emp_id, rev["review_period"]),
            )
            existing = cursor.fetchone()
            if existing:
                if (
                    existing["technical_rating"] == r_tech
                    and existing["quality_rating"] == r_qual
                    and existing["communication_rating"] == r_comm
                    and existing["punctuality_rating"] == r_punct
                ):
                    perf_plan.append({"action": "already_existing", "rev": rev, "overall": overall, "id": existing["id"]})
                else:
                    perf_plan.append(
                        {
                            "action": "skip",
                            "rev": rev,
                            "overall": overall,
                            "reason": f"Existing review for {emp_info['full_name']} ({rev['review_period']}) preserved.",
                        }
                    )
                continue

        perf_plan.append({"action": "insert", "rev": rev, "overall": overall})

    task_plan: List[Dict[str, Any]] = []
    for task in DEMO_TASKS:
        emp_info = emp_plan.get(task["employee_code"])
        if not emp_info:
            continue
        emp_id = emp_info["id"]
        if emp_id is not None:
            cursor.execute(
                "SELECT id, status FROM tasks WHERE title = ? AND assigned_to = ?;",
                (task["title"], emp_id),
            )
            existing = cursor.fetchone()
            if existing:
                task_plan.append({"action": "already_existing", "task": task, "id": existing["id"]})
                continue
        task_plan.append({"action": "insert", "task": task})

    cursor.execute("SELECT id, username, role, employee_id, is_active FROM users;")
    user_rows = cursor.fetchall()
    users_by_name = {(u["username"] or "").strip().lower(): u for u in user_rows}
    users_by_emp_id = {u["employee_id"]: u for u in user_rows if u["employee_id"] is not None}

    user_plan: List[Dict[str, Any]] = []
    for acc in DEMO_USER_ACCOUNTS:
        emp_info = emp_plan.get(acc["employee_code"])
        if not emp_info:
            continue
        emp_id = emp_info["id"]
        uname = acc["username"]
        existing_by_emp = users_by_emp_id.get(emp_id) if emp_id is not None else None
        existing_by_uname = users_by_name.get(uname.lower())

        if existing_by_emp:
            user_plan.append(
                {
                    "action": "preserve",
                    "username": existing_by_emp["username"],
                    "role": existing_by_emp["role"],
                    "employee_name": emp_info["full_name"],
                    "employee_id": emp_id,
                    "reason": f"Employee {emp_info['full_name']} already linked to user '{existing_by_emp['username']}'.",
                }
            )
        elif existing_by_uname:
            user_plan.append(
                {
                    "action": "skip",
                    "username": uname,
                    "role": acc["role"],
                    "employee_name": emp_info["full_name"],
                    "reason": f"Username '{uname}' already exists; existing account preserved without password changes.",
                }
            )
        else:
            user_plan.append(
                {
                    "action": "create",
                    "username": uname,
                    "role": acc["role"],
                    "employee_key": acc["employee_code"],
                    "employee_name": emp_info["full_name"],
                }
            )

    return {
        "dept_plan": dept_plan,
        "desig_plan": desig_plan,
        "emp_plan": emp_plan,
        "att_plan": att_plan,
        "leave_plan": leave_plan,
        "payroll_plan": payroll_plan,
        "perf_plan": perf_plan,
        "task_plan": task_plan,
        "user_plan": user_plan,
        "conflicts": conflicts,
        "notes": notes,
        "existing_admin_users": [
            {"id": u["id"], "username": u["username"], "role": u["role"], "is_active": u["is_active"]}
            for u in user_rows
            if u["role"] == config.ROLE_ADMIN
        ],
    }


def _summarize_plan_counts(plan: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
    """Aggregate exact insert / preserve(already_existing) / skip counts across tables."""
    def _count_dict(items: List[Dict[str, Any]], existing_keys: Tuple[str, ...]) -> Dict[str, int]:
        return {
            "inserted": sum(1 for x in items if x["action"] == "insert"),
            "already_existing": sum(1 for x in items if x["action"] in existing_keys),
            "skipped": sum(1 for x in items if x["action"] == "skip"),
        }

    return {
        "departments": _count_dict(list(plan["dept_plan"].values()), ("preserve",)),
        "designations": _count_dict(list(plan["desig_plan"].values()), ("preserve",)),
        "employees": _count_dict(list(plan["emp_plan"].values()), ("preserve",)),
        "attendance": _count_dict(plan["att_plan"], ("already_existing",)),
        "leaves": _count_dict(plan["leave_plan"], ("already_existing",)),
        "payroll": _count_dict(plan["payroll_plan"], ("already_existing",)),
        "performance_reviews": _count_dict(plan["perf_plan"], ("already_existing",)),
        "tasks": _count_dict(plan["task_plan"], ("already_existing",)),
    }


def preview_demo_data(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Scan the target SQLite database read-only and return an exact preview of what
    will be preserved, inserted, skipped, or flagged as conflicting.
    Does not modify the database or create backups/audit entries.
    """
    _enforce_demo_admin_access(actor_session)
    target_db = Path(db_path) if db_path is not None else config.DEFAULT_DB_PATH
    _validate_schema(target_db)

    conn = get_connection(db_path=target_db)
    try:
        cursor = conn.cursor()
        plan = _build_full_plan(cursor)
        cursor.close()
    finally:
        conn.close()

    counts = _summarize_plan_counts(plan)
    totals = {
        "inserted": sum(v["inserted"] for v in counts.values()),
        "already_existing": sum(v["already_existing"] for v in counts.values()),
        "skipped": sum(v["skipped"] for v in counts.values()),
    }

    preserved_employees = [
        {
            "employee_id": v["id"],
            "employee_code": v["employee_code"],
            "full_name": v["full_name"],
            "email": v["email"],
            "department_name": v.get("department_name"),
            "designation_name": v.get("designation_name"),
            "basic_salary": v["basic_salary"],
        }
        for v in plan["emp_plan"].values()
        if v["action"] == "preserve"
    ]
    employees_to_insert = [
        {
            "employee_code": v["employee_code"],
            "full_name": v["full_name"],
            "department": v["department"],
            "designation": v["designation"],
            "basic_salary": v["basic_salary"],
        }
        for v in plan["emp_plan"].values()
        if v["action"] == "insert"
    ]

    return {
        "can_proceed": len(plan["conflicts"]) == 0,
        "conflicts": plan["conflicts"],
        "notes": plan["notes"],
        "counts": counts,
        "totals": totals,
        "preserved_employees": preserved_employees,
        "employees_to_insert": employees_to_insert,
        "user_accounts_plan": plan["user_plan"],
        "existing_admin_users": plan["existing_admin_users"],
    }


def _resolve_actor_user_id(cursor: sqlite3.Cursor, actor_session: UserSession) -> Optional[int]:
    """Return actor user_id only if it exists in users table (preserves FK integrity)."""
    if actor_session.user_id is None:
        return None
    cursor.execute("SELECT id FROM users WHERE id = ?;", (actor_session.user_id,))
    row = cursor.fetchone()
    return row["id"] if row else None


def _execute_department_plan(
    cursor: sqlite3.Cursor,
    dept_plan: Dict[str, Dict[str, Any]],
    counts: Dict[str, Dict[str, int]],
) -> Dict[str, int]:
    dept_ids: Dict[str, int] = {}
    for name, info in dept_plan.items():
        if info["action"] == "preserve":
            dept_ids[name] = info["id"]
            if info.get("needs_code_backfill"):
                cursor.execute(
                    "UPDATE departments SET department_code = ? WHERE id = ?;",
                    (info["target_code"], info["id"]),
                )
            counts["departments"]["already_existing"] += 1
        else:
            cursor.execute(
                "INSERT INTO departments (department_code, name, description) VALUES (?, ?, ?);",
                (info["department_code"], info["name"], info["description"]),
            )
            dept_ids[name] = cursor.lastrowid
            counts["departments"]["inserted"] += 1
    return dept_ids


def _execute_designation_plan(
    cursor: sqlite3.Cursor,
    desig_plan: Dict[Tuple[str, str], Dict[str, Any]],
    dept_ids: Dict[str, int],
    counts: Dict[str, Dict[str, int]],
) -> Dict[Tuple[str, str], int]:
    desig_ids: Dict[Tuple[str, str], int] = {}
    for key, info in desig_plan.items():
        if info["action"] == "preserve":
            desig_ids[key] = info["id"]
            if info.get("needs_code_backfill"):
                cursor.execute(
                    "UPDATE designations SET designation_code = ? WHERE id = ?;",
                    (info["target_code"], info["id"]),
                )
            counts["designations"]["already_existing"] += 1
        else:
            dept_id = dept_ids[info["department"]]
            cursor.execute(
                "INSERT INTO designations (designation_code, department_id, name, description) VALUES (?, ?, ?, ?);",
                (info["designation_code"], dept_id, info["name"], info["description"]),
            )
            desig_ids[key] = cursor.lastrowid
            counts["designations"]["inserted"] += 1
    return desig_ids


def _execute_employee_plan(
    cursor: sqlite3.Cursor,
    emp_plan: Dict[str, Dict[str, Any]],
    desig_ids: Dict[Tuple[str, str], int],
    counts: Dict[str, Dict[str, int]],
) -> Tuple[Dict[str, int], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Preserve existing employees verbatim and validate/insert missing ones."""
    emp_ids: Dict[str, int] = {}
    preserved_list: List[Dict[str, Any]] = []
    inserted_list: List[Dict[str, Any]] = []

    for key_code, info in emp_plan.items():
        if info["action"] == "preserve":
            emp_ids[key_code] = info["id"]
            counts["employees"]["already_existing"] += 1
            preserved_list.append(
                {
                    "employee_id": info["id"],
                    "employee_code": info["employee_code"],
                    "full_name": info["full_name"],
                    "email": info["email"],
                    "phone": info["phone"],
                    "date_of_joining": info["date_of_joining"],
                    "basic_salary": info["basic_salary"],
                    "department_name": info.get("department_name"),
                    "designation_name": info.get("designation_name"),
                }
            )
            continue

        code = info["employee_code"].strip().upper()
        name = info["full_name"].strip()
        email = info["email"].strip().lower()
        phone = info["phone"].strip()
        doj = info["date_of_joining"].strip()
        salary = round(float(info["basic_salary"]), 2)
        status = info["employment_status"].strip().title()
        desig_id = desig_ids[(info["department"], info["designation"])]

        if not FULL_NAME_REGEX.match(name):
            raise DemoDataError(f"Invalid demo employee name '{name}'.")
        if not EMAIL_REGEX.match(email):
            raise DemoDataError(f"Invalid demo email '{email}'.")
        if not PHONE_REGEX.match(phone):
            raise DemoDataError(f"Invalid demo phone '{phone}'.")
        _validate_date_string(doj, "Date of joining")
        if salary < 0:
            raise DemoDataError("Demo salary cannot be negative.")
        if status not in ("Active", "Inactive"):
            raise DemoDataError(f"Invalid employment status '{status}'.")

        cursor.execute(
            """
            INSERT INTO employees (
                employee_code, full_name, email, phone, date_of_joining,
                designation_id, basic_salary, employment_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (code, name, email, phone, doj, desig_id, salary, status),
        )
        new_id = cursor.lastrowid
        emp_ids[key_code] = new_id
        counts["employees"]["inserted"] += 1
        inserted_list.append(
            {
                "employee_id": new_id,
                "employee_code": code,
                "full_name": name,
                "email": email,
                "phone": phone,
                "date_of_joining": doj,
                "basic_salary": salary,
                "department": info["department"],
                "designation": info["designation"],
            }
        )

    return emp_ids, preserved_list, inserted_list


_DEMO_ATTENDANCE_NOTE_SUFFIX_PATTERN = re.compile(
    r"^(Completed shift \(\d+\.\d{2} hrs\))\s+\[Demo Data\]$"
)


def _strip_demo_attendance_suffix(notes: Optional[str]) -> Optional[str]:
    """Remove only the legacy '[Demo Data]' suffix from auto-generated demo shift notes."""
    if not notes:
        return notes
    match = _DEMO_ATTENDANCE_NOTE_SUFFIX_PATTERN.match(notes.strip())
    if match:
        return match.group(1)
    return notes


def _seed_attendance(
    cursor: sqlite3.Cursor,
    att_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
    counts: Dict[str, Dict[str, int]],
) -> None:
    """Insert historical completed attendance records that never block today's clock-in."""
    today_str = date.today().isoformat()
    for item in att_plan:
        action = item["action"]
        rec = item["rec"]
        if action == "already_existing":
            rec_id = item.get("id")
            if rec_id is not None:
                cursor.execute("SELECT notes FROM attendance WHERE id = ?;", (rec_id,))
                row = cursor.fetchone()
                if row and row["notes"]:
                    cleaned_note = _strip_demo_attendance_suffix(row["notes"])
                    if cleaned_note != row["notes"]:
                        cursor.execute(
                            "UPDATE attendance SET notes = ? WHERE id = ?;",
                            (cleaned_note, rec_id),
                        )
            counts["attendance"]["already_existing"] += 1
            continue
        if action == "skip":
            counts["attendance"]["skipped"] += 1
            continue

        emp_id = emp_ids[rec["employee_code"]]
        att_date = rec["date"].strip()
        check_in_t = rec["check_in"].strip()
        check_out_t = rec["check_out"].strip()

        if att_date == today_str:
            counts["attendance"]["skipped"] += 1
            continue

        t_in = datetime.strptime(check_in_t, "%H:%M:%S")
        t_out = datetime.strptime(check_out_t, "%H:%M:%S")
        if t_out < t_in:
            raise DemoDataError("Attendance check-out cannot precede check-in.")
        hours = round((t_out - t_in).total_seconds() / 3600.0, 2)
        notes = f"Completed shift ({hours:.2f} hrs)"

        cursor.execute(
            """
            INSERT INTO attendance (employee_id, date, check_in, check_out, status, notes)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (emp_id, att_date, check_in_t, check_out_t, rec["status"], notes),
        )
        counts["attendance"]["inserted"] += 1


_DEMO_LEAVE_REMARK_SUFFIX_PATTERN = re.compile(r"^(.*?)\s+\[Demo Data\]$")


def _strip_demo_leave_suffix(remark: Optional[str]) -> Optional[str]:
    """Strip only the terminal '[Demo Data]' suffix from seeded leave remarks."""
    if not remark:
        return remark
    match = _DEMO_LEAVE_REMARK_SUFFIX_PATTERN.match(remark.strip())
    if match:
        return match.group(1).strip()
    return remark


def _seed_leaves(
    cursor: sqlite3.Cursor,
    leave_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
    counts: Dict[str, Dict[str, int]],
) -> None:
    """Validate leave dates/types/balances and insert missing demo leave records."""
    for item in leave_plan:
        action = item["action"]
        lv = item["lv"]
        if action == "already_existing":
            rec_id = item.get("id")
            if rec_id is not None:
                cursor.execute("SELECT rejection_reason FROM leaves WHERE id = ?;", (rec_id,))
                row = cursor.fetchone()
                if row and row["rejection_reason"]:
                    cleaned_rem = _strip_demo_leave_suffix(row["rejection_reason"])
                    if cleaned_rem != row["rejection_reason"]:
                        cursor.execute(
                            "UPDATE leaves SET rejection_reason = ? WHERE id = ?;",
                            (cleaned_rem, rec_id),
                        )
            counts["leaves"]["already_existing"] += 1
            continue
        if action == "skip":
            counts["leaves"]["skipped"] += 1
            continue

        emp_id = emp_ids[lv["employee_code"]]
        leave_type = lv["leave_type"].strip()
        if leave_type not in LEAVE_TYPES:
            raise DemoDataError(f"Invalid leave type '{leave_type}'.")

        days_count = _parse_and_validate_dates(lv["start_date"], lv["end_date"])
        max_entitlement = DEFAULT_ANNUAL_ENTITLEMENTS.get(leave_type, 0)
        if days_count > max_entitlement:
            raise DemoDataError(f"Leave duration ({days_count}d) exceeds entitlement ({max_entitlement}d).")

        # Preserve NULL approved_by so we never fabricate historical HR approval audit events
        cursor.execute(
            """
            INSERT INTO leaves (
                employee_id, leave_type, start_date, end_date, days,
                reason, status, approved_by, rejection_reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?);
            """,
            (
                emp_id,
                leave_type,
                lv["start_date"],
                lv["end_date"],
                days_count,
                lv["reason"],
                lv["status"],
                lv["decision_remarks"],
            ),
        )
        counts["leaves"]["inserted"] += 1


def _seed_payroll(
    cursor: sqlite3.Cursor,
    payroll_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
    actor_user_id: Optional[int],
    counts: Dict[str, Dict[str, int]],
) -> None:
    """Seed November 2026 payroll slips dynamically using actual saved SQLite basic_salary."""
    for item in payroll_plan:
        action = item["action"]
        pay = item["pay"]
        if action == "already_existing":
            counts["payroll"]["already_existing"] += 1
            continue
        if action == "skip":
            counts["payroll"]["skipped"] += 1
            continue

        emp_id = emp_ids[pay["employee_code"]]
        cursor.execute("SELECT basic_salary FROM employees WHERE id = ?;", (emp_id,))
        emp_row = cursor.fetchone()
        if not emp_row:
            raise DemoDataError(f"Employee '{pay['employee_code']}' missing during payroll seed.")

        calc = calculate_salary(
            basic_salary=emp_row["basic_salary"],
            allowances=pay["allowances"],
            deductions=pay["deductions"],
        )

        cursor.execute(
            """
            INSERT INTO payroll (
                employee_id, month, year, basic_salary, allowances, deductions,
                gross_salary, net_salary, payment_status, payment_date, generated_by, remarks
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                emp_id,
                pay["month"],
                pay["year"],
                calc["basic_salary"],
                calc["allowances"],
                calc["deductions"],
                calc["gross_salary"],
                calc["net_salary"],
                pay["payment_status"],
                pay["payment_date"],
                actor_user_id,
                pay["remarks"],
            ),
        )
        counts["payroll"]["inserted"] += 1


def _seed_performance_reviews(
    cursor: sqlite3.Cursor,
    perf_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
    actor_user_id: Optional[int],
    counts: Dict[str, Dict[str, int]],
) -> None:
    """Insert 4-criteria November 2026 performance reviews computed dynamically."""
    for item in perf_plan:
        action = item["action"]
        rev = item["rev"]
        if action == "already_existing":
            counts["performance_reviews"]["already_existing"] += 1
            continue
        if action == "skip":
            counts["performance_reviews"]["skipped"] += 1
            continue

        emp_id = emp_ids[rev["employee_code"]]
        r_tech = _validate_rating(rev["technical_rating"], "Technical")
        r_qual = _validate_rating(rev["quality_rating"], "Quality")
        r_comm = _validate_rating(rev["communication_rating"], "Communication")
        r_punct = _validate_rating(rev["punctuality_rating"], "Punctuality")
        overall = round((r_tech + r_qual + r_comm + r_punct) / 4.0, 2)

        cursor.execute(
            """
            INSERT INTO performance_reviews (
                employee_id, reviewer_id, review_period, technical_rating,
                quality_rating, communication_rating, punctuality_rating,
                overall_score, feedback, goals, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                emp_id,
                actor_user_id,
                rev["review_period"],
                r_tech,
                r_qual,
                r_comm,
                r_punct,
                overall,
                rev["feedback"],
                rev["goals"],
                rev["status"],
            ),
        )
        counts["performance_reviews"]["inserted"] += 1


def _seed_tasks(
    cursor: sqlite3.Cursor,
    task_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
    actor_user_id: Optional[int],
    counts: Dict[str, Dict[str, int]],
) -> None:
    """Insert demo tasks starting at Pending and advancing through valid lifecycle steps."""
    valid_path_from_pending = {
        "Pending": ["Pending"],
        "In Progress": ["Pending", "In Progress"],
        "Completed": ["Pending", "In Progress", "Completed"],
        "Cancelled": ["Pending", "Cancelled"],
    }

    for item in task_plan:
        action = item["action"]
        task = item["task"]
        if action == "already_existing":
            counts["tasks"]["already_existing"] += 1
            continue
        if action == "skip":
            counts["tasks"]["skipped"] += 1
            continue

        emp_id = emp_ids[task["employee_code"]]
        if task["priority"] not in PRIORITIES:
            raise DemoDataError(f"Invalid task priority '{task['priority']}'.")
        target_status = task["status"]
        if target_status not in STATUSES:
            raise DemoDataError(f"Invalid task status '{target_status}'.")
        _validate_date_string(task["due_date"], "Due date")

        cursor.execute(
            """
            INSERT INTO tasks (
                title, description, assigned_to, created_by, priority, status, due_date
            )
            VALUES (?, ?, ?, ?, ?, 'Pending', ?);
            """,
            (
                task["title"],
                task["description"],
                emp_id,
                actor_user_id,
                task["priority"],
                task["due_date"],
            ),
        )
        task_id = cursor.lastrowid

        steps = valid_path_from_pending.get(target_status, ["Pending"])
        for next_state in steps[1:]:
            cursor.execute(
                "UPDATE tasks SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                (next_state, task_id),
            )

        counts["tasks"]["inserted"] += 1


# ---------------------------------------------------------------------------
# Focused Project-Based Task Population & Legacy Demo Task Cleanup (Task 19)
# ---------------------------------------------------------------------------

def _plan_project_tasks_only(cursor: sqlite3.Cursor) -> Dict[str, Any]:
    """
    Scan existing employees and tasks read-only to classify:
    - Existing manual / completed / modified tasks (always preserved)
    - Verified uncompleted legacy generic demo tasks (eligible for opt-in replacement)
    - New project-based task insertions mapped dynamically by employee full_name
    - Missing employees (skipped safely without reassignment)
    - Ambiguous employee matches (conflict aborts safely)
    """
    cursor.execute(
        """
        SELECT COUNT(*) AS cnt FROM audit_logs
        WHERE action = 'SEED_DEMO_DATA' AND outcome = 'SUCCESS';
        """
    )
    has_demo_seed_history = (cursor.fetchone()["cnt"] or 0) > 0

    legacy_fingerprints = set(LEGACY_GENERIC_DEMO_TASKS)
    cursor.execute(
        """
        SELECT t.id, t.title, t.description, t.assigned_to, t.priority, t.status,
               t.due_date, t.created_at, t.updated_at,
               e.employee_code, e.full_name AS assigned_to_name
        FROM tasks t
        JOIN employees e ON t.assigned_to = e.id
        ORDER BY t.id ASC;
        """
    )
    existing_tasks = cursor.fetchall()

    preserved_tasks: List[Dict[str, Any]] = []
    cleanup_candidates: List[Dict[str, Any]] = []

    for r in existing_tasks:
        fp = (r["title"] or "", r["description"] or "", r["due_date"] or "")
        is_unedited = r["created_at"] == r["updated_at"]
        is_uncompleted = r["status"] != "Completed"
        is_verified_legacy_demo = has_demo_seed_history and (fp in legacy_fingerprints) and is_unedited and is_uncompleted

        item_dict = {
            "id": r["id"],
            "title": r["title"],
            "description": r["description"],
            "assigned_to": r["assigned_to"],
            "employee_code": r["employee_code"],
            "assigned_to_name": r["assigned_to_name"],
            "priority": r["priority"],
            "status": r["status"],
            "due_date": r["due_date"],
        }
        if is_verified_legacy_demo:
            cleanup_candidates.append(item_dict)
        else:
            if fp in legacy_fingerprints and r["status"] == "Completed":
                item_dict["preserve_reason"] = "Completed historical record preserved."
            elif fp in legacy_fingerprints and not is_unedited:
                item_dict["preserve_reason"] = "Edited record or custom history preserved."
            elif fp in legacy_fingerprints and not has_demo_seed_history:
                item_dict["preserve_reason"] = "Unverified provenance; preserved safely."
            else:
                item_dict["preserve_reason"] = "Manual or project-based task preserved."
            preserved_tasks.append(item_dict)

    # Match target employees cleanly by full_name without assuming employee_id values
    cursor.execute(
        """
        SELECT e.id, e.employee_code, e.full_name, e.employment_status,
               d.name AS designation_name, dept.name AS department_name
        FROM employees e
        JOIN designations d ON e.designation_id = d.id
        JOIN departments dept ON d.department_id = dept.id
        ORDER BY e.id ASC;
        """
    )
    emp_rows = cursor.fetchall()
    by_norm_name: Dict[str, List[sqlite3.Row]] = {}
    for er in emp_rows:
        norm = " ".join((er["full_name"] or "").strip().lower().split())
        by_norm_name.setdefault(norm, []).append(er)

    conflicts: List[str] = []
    to_insert: List[Dict[str, Any]] = []
    already_present: List[Dict[str, Any]] = []
    skipped_missing: List[Dict[str, Any]] = []

    for pt in PROJECT_DEMO_TASKS:
        emp_name = pt["employee_name"]
        norm = " ".join(emp_name.strip().lower().split())
        matches = by_norm_name.get(norm, [])

        if len(matches) > 1:
            conflicts.append(
                f"Ambiguous employee identity for '{emp_name}': {len(matches)} matching records found."
            )
            continue

        if len(matches) == 0:
            skipped_missing.append(
                {
                    "employee_name": emp_name,
                    "title": pt["title"],
                    "project": pt["project"],
                    "reason": f"Assigned employee '{emp_name}' not found in SQLite.",
                }
            )
            continue

        emp_row = matches[0]
        if emp_row["employment_status"] != "Active":
            skipped_missing.append(
                {
                    "employee_name": emp_name,
                    "title": pt["title"],
                    "project": pt["project"],
                    "reason": f"Employee '{emp_name}' is {emp_row['employment_status']}; active record required.",
                }
            )
            continue

        emp_id = emp_row["id"]
        cursor.execute(
            "SELECT id, status FROM tasks WHERE title = ? AND assigned_to = ?;",
            (pt["title"], emp_id),
        )
        dup = cursor.fetchone()
        if dup:
            already_present.append(
                {
                    "id": dup["id"],
                    "employee_id": emp_id,
                    "employee_code": emp_row["employee_code"],
                    "employee_name": emp_row["full_name"],
                    "project": pt["project"],
                    "title": pt["title"],
                    "status": dup["status"],
                }
            )
        else:
            to_insert.append(
                {
                    "employee_id": emp_id,
                    "employee_code": emp_row["employee_code"],
                    "employee_name": emp_row["full_name"],
                    "project": pt["project"],
                    "title": pt["title"],
                    "description": pt["description"],
                    "priority": pt["priority"],
                    "due_date": pt["due_date"],
                    "status": pt["status"],
                }
            )

    return {
        "has_demo_seed_history": has_demo_seed_history,
        "total_existing_tasks": len(existing_tasks),
        "preserved_tasks": preserved_tasks,
        "cleanup_candidates": cleanup_candidates,
        "to_insert": to_insert,
        "already_present": already_present,
        "skipped_missing": skipped_missing,
        "conflicts": conflicts,
    }


def preview_project_tasks(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Read-only preview of existing tasks, legacy cleanup candidates, and 12 project tasks."""
    _enforce_demo_admin_access(actor_session)
    target_db = Path(db_path) if db_path is not None else config.DEFAULT_DB_PATH
    _validate_schema(target_db)

    conn = get_connection(db_path=target_db)
    try:
        cursor = conn.cursor()
        plan = _plan_project_tasks_only(cursor)
        cursor.close()
    finally:
        conn.close()

    return {
        "can_proceed": len(plan["conflicts"]) == 0,
        **plan,
    }


def format_project_tasks_preview_text(preview: Dict[str, Any]) -> str:
    """Format read-only scan summary for Load Project-Based Tasks confirmation."""
    lines: List[str] = [
        "PROJECT-BASED TASK SCAN PREVIEW (READ-ONLY CHECK COMPLETED)",
        "",
        f"Existing Tasks Found: {preview['total_existing_tasks']}  |  "
        f"To Preserve: {len(preview['preserved_tasks'])}  |  "
        f"Legacy Demo Cleanup Eligible: {len(preview['cleanup_candidates'])}  |  "
        f"New Project Tasks to Insert: {len(preview['to_insert'])}  |  "
        f"Already Present: {len(preview['already_present'])}  |  "
        f"Skipped: {len(preview['skipped_missing'])}",
        "",
    ]
    if preview["preserved_tasks"]:
        lines.append("EXISTING TASKS ALWAYS PRESERVED:")
        for t in preview["preserved_tasks"]:
            lines.append(
                f"  • #{t['id']} '{t['title']}' ({t['assigned_to_name']}, {t['status']}) — {t['preserve_reason']}"
            )
        lines.append("")
    if preview["cleanup_candidates"]:
        lines.append("OLD UNCOMPLETED GENERIC DEMO TASKS (PROPOSED CLEANUP IF CHECKED BELOW):")
        for c in preview["cleanup_candidates"]:
            lines.append(
                f"  • #{c['id']} '{c['title']}' ({c['assigned_to_name']}, {c['status']}, Due: {c['due_date']})"
            )
        lines.append("")
    if preview["to_insert"]:
        lines.append("NEW PROJECT-BASED TASKS TO INSERT:")
        for t in preview["to_insert"]:
            lines.append(
                f"  • [{t['project']}] {t['employee_name']} ({t['employee_code']}) -> "
                f"'{t['title']}' | {t['priority']} | Due: {t['due_date']} | Status: {t['status']}"
            )
        lines.append("")
    if preview["already_present"]:
        lines.append(f"ALREADY PRESENT PROJECT TASKS: {len(preview['already_present'])} skipped safely (no duplicates).")
        lines.append("")
    if preview["skipped_missing"]:
        lines.append("SKIPPED (MISSING OR INACTIVE EMPLOYEES):")
        for s in preview["skipped_missing"]:
            lines.append(f"  • '{s['title']}' ({s['employee_name']}) — {s['reason']}")
    return "\n".join(lines)


def load_project_tasks(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
    backup_dir: Optional[Union[str, Path]] = None,
    cleanup_legacy_demo_tasks: bool = False,
) -> Dict[str, Any]:
    """
    Admin-only atomic loader for the 12 company project-based tasks (Hospital Management System,
    E-Commerce Website, New Office Expansion), with optional explicit confirmation to remove
    only uncompleted, unedited generic legacy demo tasks while preserving all manual & completed work.
    """
    _enforce_demo_admin_access(actor_session)
    target_db = Path(db_path) if db_path is not None else config.DEFAULT_DB_PATH
    _validate_schema(target_db)

    try:
        backup_res = create_backup(
            actor_session,
            target_dir=backup_dir,
            db_path=target_db,
            backup_type="PRE_PROJECT_TASKS_SEED",
        )
        if not backup_res or not backup_res.get("success"):
            raise DemoDataBackupError("Pre-task backup did not complete successfully.")
    except BackupError as exc:
        raise DemoDataBackupError(f"Pre-task backup failed; operation aborted safely: {exc}") from exc
    except Exception as exc:
        if isinstance(exc, DemoDataBackupError):
            raise
        raise DemoDataBackupError(f"Unexpected backup failure; operation aborted safely: {exc}") from exc

    valid_path_from_pending = {
        "Pending": ["Pending"],
        "In Progress": ["Pending", "In Progress"],
        "Completed": ["Pending", "In Progress", "Completed"],
        "Cancelled": ["Pending", "Cancelled"],
    }

    inserted_tasks: List[Dict[str, Any]] = []
    removed_legacy_tasks: List[Dict[str, Any]] = []
    preserved_tasks: List[Dict[str, Any]] = []
    already_present: List[Dict[str, Any]] = []
    skipped_missing: List[Dict[str, Any]] = []

    try:
        with transaction(db_path=target_db) as conn:
            cursor = conn.cursor()
            plan = _plan_project_tasks_only(cursor)
            if plan["conflicts"]:
                raise DemoDataConflictError(" | ".join(plan["conflicts"]))

            preserved_tasks = list(plan["preserved_tasks"])
            already_present = list(plan["already_present"])
            skipped_missing = list(plan["skipped_missing"])
            actor_user_id = _resolve_actor_user_id(cursor, actor_session)

            if cleanup_legacy_demo_tasks and plan["cleanup_candidates"]:
                for cand in plan["cleanup_candidates"]:
                    cursor.execute("DELETE FROM tasks WHERE id = ?;", (cand["id"],))
                    removed_legacy_tasks.append(cand)
                insert_audit_event_in_cursor(
                    cursor,
                    actor_session,
                    action="CLEANUP_LEGACY_DEMO_TASKS",
                    entity_type="TASK",
                    record_id="LEGACY_DEMO_TASKS",
                    details=(
                        f"Admin authorized removal of {len(removed_legacy_tasks)} uncompleted legacy generic demo tasks: "
                        + ", ".join(f"#{c['id']} '{c['title']}'" for c in removed_legacy_tasks)
                    ),
                    outcome="SUCCESS",
                )
            else:
                for cand in plan["cleanup_candidates"]:
                    cand_copy = dict(cand)
                    cand_copy["preserve_reason"] = "Retained (legacy cleanup not selected)."
                    preserved_tasks.append(cand_copy)

            for task in plan["to_insert"]:
                title_clean = task["title"].strip()
                if not title_clean or len(title_clean) > 150:
                    raise DemoDataError(f"Invalid task title '{title_clean}'.")
                if task["priority"] not in PRIORITIES:
                    raise DemoDataError(f"Invalid task priority '{task['priority']}'.")
                if task["status"] not in STATUSES:
                    raise DemoDataError(f"Invalid task status '{task['status']}'.")
                _validate_date_string(task["due_date"], "Due date")

                cursor.execute(
                    """
                    INSERT INTO tasks (
                        title, description, assigned_to, created_by, priority, status, due_date
                    )
                    VALUES (?, ?, ?, ?, ?, 'Pending', ?);
                    """,
                    (
                        title_clean,
                        task["description"].strip(),
                        task["employee_id"],
                        actor_user_id,
                        task["priority"],
                        task["due_date"],
                    ),
                )
                task_id = cursor.lastrowid

                steps = valid_path_from_pending.get(task["status"], ["Pending"])
                for next_state in steps[1:]:
                    cursor.execute(
                        "UPDATE tasks SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                        (next_state, task_id),
                    )

                inserted_item = dict(task)
                inserted_item["id"] = task_id
                inserted_tasks.append(inserted_item)

            insert_audit_event_in_cursor(
                cursor,
                actor_session,
                action="LOAD_PROJECT_TASKS",
                entity_type="TASK",
                record_id="PROJECT_DEMO_TASKS",
                details=(
                    f"Loaded project-based tasks (Backup: {backup_res['filename']}). "
                    f"Inserted={len(inserted_tasks)}, AlreadyPresent={len(already_present)}, "
                    f"RemovedLegacy={len(removed_legacy_tasks)}, Skipped={len(skipped_missing)}"
                ),
                outcome="SUCCESS",
            )
            cursor.close()
    except Exception as exc:
        log_audit_event(
            actor_session,
            action="LOAD_PROJECT_TASKS",
            entity_type="TASK",
            record_id="PROJECT_DEMO_TASKS",
            details=f"Project-based task loading aborted (transaction rolled back): {exc}",
            outcome="FAILURE",
            db_path=target_db,
        )
        if isinstance(exc, DemoDataError):
            raise
        raise DemoDataError(f"Project task population failed and was rolled back: {exc}") from exc

    return {
        "success": True,
        "backup_file": backup_res["filepath"],
        "backup_filename": backup_res["filename"],
        "inserted_count": len(inserted_tasks),
        "already_present_count": len(already_present),
        "removed_legacy_count": len(removed_legacy_tasks),
        "preserved_count": len(preserved_tasks),
        "skipped_count": len(skipped_missing),
        "inserted_tasks": inserted_tasks,
        "already_present": already_present,
        "removed_legacy_tasks": removed_legacy_tasks,
        "preserved_tasks": preserved_tasks,
        "skipped_missing": skipped_missing,
    }


def _seed_user_accounts(
    cursor: sqlite3.Cursor,
    user_plan: List[Dict[str, Any]],
    emp_ids: Dict[str, int],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, Any]]]:
    """
    Create CSPRNG-password user accounts only when Admin explicitly opted in.
    Returns (provisioned_credentials_in_memory, missing_list_unchanged, account_summary_list).
    """
    provisioned_creds: List[Dict[str, str]] = []
    missing_accounts: List[Dict[str, str]] = []
    summary: List[Dict[str, Any]] = []

    for item in user_plan:
        if item["action"] in ("preserve", "skip"):
            summary.append(
                {
                    "username": item["username"],
                    "role": item["role"],
                    "employee_name": item["employee_name"],
                    "status": "PRESERVED" if item["action"] == "preserve" else "SKIPPED",
                    "reason": item["reason"],
                }
            )
            continue

        emp_id = emp_ids[item["employee_key"]]
        raw_password = _generate_secure_demo_password()
        pwd_hash = hash_password(raw_password)
        cursor.execute(
            """
            INSERT INTO users (username, password_hash, role, employee_id, is_active)
            VALUES (?, ?, ?, ?, 1);
            """,
            (item["username"], pwd_hash, item["role"], emp_id),
        )
        user_id = cursor.lastrowid
        provisioned_creds.append(
            {
                "username": item["username"],
                "role": item["role"],
                "employee_name": item["employee_name"],
                "employee_id": str(emp_id),
                "initial_password": raw_password,
            }
        )
        summary.append(
            {
                "username": item["username"],
                "user_id": user_id,
                "role": item["role"],
                "employee_name": item["employee_name"],
                "status": "NEWLY_CREATED",
                "reason": "Created with CSPRNG one-time password.",
            }
        )

    return provisioned_creds, missing_accounts, summary


def load_demo_data(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
    backup_dir: Optional[Union[str, Path]] = None,
    include_user_accounts: bool = False,
) -> Dict[str, Any]:
    """
    Safely and idempotently load remaining demonstration data into the EMS database.

    Workflow Guarantees:
    1. Enforces authenticated Admin role at the service layer.
    2. Validates schema v4 presence before modifying state.
    3. Executes a verified SQLite backup prior to seeding; aborts cleanly on failure.
    4. Detects identifier conflicts / ambiguous employee matches before inserts.
    5. Preserves existing departments, designations, and core employees verbatim.
    6. Executes all seeding (and optional account provisioning) within one atomic transaction.
    7. Records genuine Admin-only audit log entries without secrets or fabricated approvals.
    """
    _enforce_demo_admin_access(actor_session)

    target_db = Path(db_path) if db_path is not None else config.DEFAULT_DB_PATH
    _validate_schema(target_db)

    try:
        backup_res = create_backup(
            actor_session,
            target_dir=backup_dir,
            db_path=target_db,
            backup_type="PRE_DEMO_SEED",
        )
        if not backup_res or not backup_res.get("success"):
            raise DemoDataBackupError("Pre-seed backup did not complete successfully.")
    except BackupError as exc:
        raise DemoDataBackupError(f"Pre-seed backup failed; seeding aborted safely: {exc}") from exc
    except Exception as exc:
        if isinstance(exc, DemoDataBackupError):
            raise
        raise DemoDataBackupError(f"Unexpected backup failure; seeding aborted safely: {exc}") from exc

    entity_keys = (
        "departments",
        "designations",
        "employees",
        "attendance",
        "leaves",
        "payroll",
        "performance_reviews",
        "tasks",
    )
    counts: Dict[str, Dict[str, int]] = {
        k: {"inserted": 0, "already_existing": 0, "skipped": 0}
        for k in entity_keys
    }

    preserved_employees: List[Dict[str, Any]] = []
    inserted_employees: List[Dict[str, Any]] = []
    provisioned_credentials: List[Dict[str, str]] = []
    missing_recommended_accounts: List[Dict[str, str]] = []
    user_accounts_summary: List[Dict[str, Any]] = []
    notes: List[str] = []

    try:
        with transaction(db_path=target_db) as conn:
            cursor = conn.cursor()

            plan = _build_full_plan(cursor)
            if plan["conflicts"]:
                raise DemoDataConflictError(" | ".join(plan["conflicts"]))

            notes = plan["notes"]
            actor_user_id = _resolve_actor_user_id(cursor, actor_session)

            dept_ids = _execute_department_plan(cursor, plan["dept_plan"], counts)
            desig_ids = _execute_designation_plan(cursor, plan["desig_plan"], dept_ids, counts)
            emp_ids, preserved_employees, inserted_employees = _execute_employee_plan(
                cursor, plan["emp_plan"], desig_ids, counts
            )

            _seed_attendance(cursor, plan["att_plan"], emp_ids, counts)
            _seed_leaves(cursor, plan["leave_plan"], emp_ids, counts)
            _seed_payroll(cursor, plan["payroll_plan"], emp_ids, actor_user_id, counts)
            _seed_performance_reviews(cursor, plan["perf_plan"], emp_ids, actor_user_id, counts)
            _seed_tasks(cursor, plan["task_plan"], emp_ids, actor_user_id, counts)

            if include_user_accounts:
                provisioned_credentials, _, user_accounts_summary = _seed_user_accounts(
                    cursor, plan["user_plan"], emp_ids
                )
            else:
                for u_item in plan["user_plan"]:
                    if u_item["action"] == "create":
                        missing_recommended_accounts.append(
                            {
                                "username": u_item["username"],
                                "role": u_item["role"],
                                "employee_name": u_item["employee_name"],
                            }
                        )
                        user_accounts_summary.append(
                            {
                                "username": u_item["username"],
                                "role": u_item["role"],
                                "employee_name": u_item["employee_name"],
                                "status": "NOT_PROVISIONED",
                                "reason": "Requires explicit Admin confirmation or manual creation in User & Role Management.",
                            }
                        )
                    else:
                        user_accounts_summary.append(
                            {
                                "username": u_item["username"],
                                "role": u_item["role"],
                                "employee_name": u_item["employee_name"],
                                "status": "PRESERVED" if u_item["action"] == "preserve" else "SKIPPED",
                                "reason": u_item["reason"],
                            }
                        )

            cursor.close()
    except Exception as exc:
        log_audit_event(
            actor_session,
            action="SEED_DEMO_DATA",
            entity_type="SYSTEM",
            record_id="DEMO_DATASET",
            details=f"Demo data seeding aborted (transaction rolled back): {exc}",
            outcome="FAILURE",
            db_path=target_db,
        )
        if isinstance(exc, DemoDataError):
            raise
        raise DemoDataError(f"Demo data seeding failed and was rolled back: {exc}") from exc

    totals = {
        "inserted": sum(v["inserted"] for v in counts.values()),
        "already_existing": sum(v["already_existing"] for v in counts.values()),
        "skipped": sum(v["skipped"] for v in counts.values()),
    }

    log_audit_event(
        actor_session,
        action="SEED_DEMO_DATA",
        entity_type="SYSTEM",
        record_id="DEMO_DATASET",
        details=(
            f"Populated remaining demo data safely (Backup: {backup_res['filename']}). "
            f"Inserted={totals['inserted']}, Preserved/Existing={totals['already_existing']}, "
            f"Skipped={totals['skipped']}"
        ),
        outcome="SUCCESS",
        db_path=target_db,
    )

    if include_user_accounts and provisioned_credentials:
        created_summary = ", ".join(
            f"{c['username']} ({c['role']})" for c in provisioned_credentials
        )
        log_audit_event(
            actor_session,
            action="PROVISION_DEMO_USERS",
            entity_type="USER",
            record_id="DEMO_USERS",
            details=(
                f"Admin explicitly authorized CSPRNG initial account provisioning for demo roles: "
                f"{created_summary}"
            ),
            outcome="SUCCESS",
            db_path=target_db,
        )

    return {
        "success": True,
        "backup_file": backup_res["filepath"],
        "backup_filename": backup_res["filename"],
        "counts": counts,
        "totals": totals,
        "preserved_employees": preserved_employees,
        "inserted_employees": inserted_employees,
        "notes": notes,
        "user_accounts_summary": user_accounts_summary,
        "provisioned_credentials": provisioned_credentials,
        "missing_recommended_accounts": missing_recommended_accounts,
    }
