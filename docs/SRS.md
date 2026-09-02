# Software Requirements Specification (SRS)

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Introduction

**System name:** Employee Management System (EMS).  
**Purpose:** Manage employee operations through a secure, reliable desktop application.  
**Target users:** Admin, HR Manager and Employee.  
**Quality goal:** Q01 - Improve Reliability.

The SRS documents the current final system design. The attendance and leave functions share one workspace called **Attendance & Leave**, with two tabs. Performance reviews and tasks also share one workspace. This is the functional organization, not a claim about the dates of earlier implementation decisions.

## 2. System environment

- Windows desktop; Python 3.13 and CustomTkinter GUI.
- SQLite3 relational database and schema migrations.
- Matplotlib for dashboard visualization.
- Local authentication and sessions, with service-level role permissions.

## 3. User requirements

| Role | Main responsibility |
|---|---|
| Admin | Manage the complete organization and system reliability controls |
| HR Manager | Operate employee records, attendance/leave review, payroll preparation and performance/tasks |
| Employee | Self-service: own attendance, leave, contacts, paid payslips, finalized reviews, tasks |

## 4. Functional requirements

Each ID is useful for academic requirement traceability. **Implemented** means source code is present in the supplied ZIP; live manual demonstrations are separate from code inspection.

| ID | Requirement | Main implementation file(s) |
|---|---|---|
| FR-01 | Log in with valid credentials and reject invalid attempts | `auth_service.py`, `login_window.py` |
| FR-02 | Prevent unauthorized page and service actions by role | `rbac.py`, `main_window.py` |
| FR-03 | Create, view, edit, deactivate authorized employee records | `employee_service.py`, `employee_page.py` |
| FR-04 | Manage departments and designations linked to employees | `department_service.py`, `department_page.py` |
| FR-05 | Check In/Out and calculate working time | `attendance_service.py`, `attendance_leave_page.py` |
| FR-06 | Display live elapsed shift time using saved Clock In | `compute_elapsed_hms`, `attendance_leave_page.py`, `dashboard_page.py` |
| FR-07 | Submit and review attendance correction requests | `attendance_service.py`, `attendance_leave_page.py` |
| FR-08 | Apply for own leave and cancel eligible Pending leave | `leave_service.py`, `leave_page.py` |
| FR-09 | HR/Admin approve or reject leave with protected transitions | `leave_service.py` |
| FR-10 | Calculate allowances/deductions and process payroll | `payroll_service.py` |
| FR-11 | Let Admin confirm payment and lock Paid payroll records | `payroll_service.py` |
| FR-12 | Restrict Employee payslips to own Paid records | `payroll_service.py`, `payroll_page.py` |
| FR-13 | Manage draft/finalized performance reviews | `performance_service.py`, `performance_page.py` |
| FR-14 | Restrict Employee reviews to own Finalized records | `performance_service.py` |
| FR-15 | Assign tasks and manage status/deadline requests | `task_service.py`, `task_page.py` |
| FR-16 | Display role-specific dashboard metrics and authorized charts/reports | `dashboard_service.py`, `report_service.py`, `dashboard_page.py` |
| FR-17 | Let Admin manage user roles/accounts with safeguards | `user_service.py`, `user_management_page.py` |
| FR-18 | Let HR create/reset **Employee** login credentials only | `user_service.py`, `employee_page.py` |
| FR-19 | Require first-login password change for temporary credentials | `auth_service.py`, `user_service.py` |
| FR-20 | Create manual and logout backups and verify their integrity | `backup_service.py` |
| FR-21 | Record authorized actions/errors with audit details | `audit_service.py`, `error_logger.py` |
| FR-22 | Show role-aware notification inbox and authorized manual sending | `notification_service.py`, `notifications_page.py` |
| FR-23 | Display one floating Filter button and row-specific Actions overlay where used | `data_table.py` and relevant UI pages |
| FR-24 | Display completed pages without progressive/staged painting where supported | `main_window.py`, `window_utils.py` |

## 5. Functional workflows

### 5.1 Attendance & Leave (one workspace, two tabs)

**Attendance tab:** Employee selects Clock In -> system validates current attendance -> saves check-in -> live `HH:MM:SS` timer displays -> Employee Clock Out saves final duration. Employee may submit correction request; HR/Admin can review.

**Leave Management tab:** Employee chooses dates and leave type -> submits request -> status Pending -> Admin/HR approves or rejects -> employee sees new status and related notification.

### 5.2 Payroll

Authorized user prepares a payroll slip -> calculations are validated -> Admin confirms **Mark Paid** -> record becomes locked -> Employee views own Paid payslip.

### 5.3 Performance & Tasks (one workspace, two tabs)

**Performance Appraisals tab:** HR/Admin creates or edits Draft review -> finalizes -> Employee can view own Finalized review.

**Task Management tab:** HR/Admin assigns work -> Employee starts/completes authorized task -> deadline request may be reviewed if submitted.

## 6. Data requirements

| Table | Main stored information |
|---|---|
| `departments`, `designations`, `employees` | Organizational records |
| `users` | Usernames, hashed passwords, roles and employee links |
| `attendance`, `attendance_correction_requests` | Daily attendance and correction workflow |
| `leaves` | Leave dates, balances/decisions and remarks |
| `payroll` | Salary amounts and payment status |
| `performance_reviews`, `tasks`, `task_deadline_requests` | Reviews and assigned work |
| `notifications` | Recipient-scoped messages and read status |
| `audit_logs`, `system_settings` | Reliability evidence and system settings |

The database also contains historical holiday/working-exception tables, but no active holiday-management feature is claimed on table presence alone.

## 7. Non-functional requirements

| ID | Quality requirement | Acceptance approach |
|---|---|---|
| NFR-01 | No partially committed database updates | Transaction/rollback checks |
| NFR-02 | Private data isolated by role and employee ID | Direct service permission checks |
| NFR-03 | Passwords stored as secure hashes | Verify PBKDF2 policy in code |
| NFR-04 | Backup is valid before restore | SQLite integrity verification |
| NFR-05 | Duplicate identifiers and invalid values rejected | Validation and constraint checks |
| NFR-06 | Clear UI after login, navigation and sign out | Manual Windows walkthrough |
| NFR-07 | Readable errors without secret data in logs | Review audit/error paths |

## 8. Q01 required safeguards

- **Q01-F1 Auto Backup:** `create_logout_backup()` and native SQLite backup service.
- **Q01-F2 Audit Log:** `audit_logs` captures actual actions and results.
- **Q01-F3 Input Validation:** Employee, date, time, salary and status checks in services.
- **Q01-F4 Error Recovery:** Database `transaction()` and restore safety checks.
- **Q01-F5 User Roles:** Admin, HR Manager, Employee service authorization.

## 9. Constraints and exclusions

Offline/local desktop architecture. Recruitment and Document Management are not included. Actual Git commits, test execution and live demonstration evidence are tracked separately and must not be invented.
