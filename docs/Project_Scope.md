# Project Scope - Employee Management System

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. What the project includes

EMS is a Windows desktop application for managing employees, daily attendance, leave, payroll, performance, task assignments and secure access. The design uses eight main Admin navigation areas rather than creating a separate sidebar entry for each sub-function.

## 2. Functional scope

| No. | Module | Features included |
|---:|---|---|
| 1 | Dashboard | Role-specific KPIs; Admin/HR analytics and CSV reports; personal Employee summary |
| 2 | Employee Management | Add, view, edit, deactivate employees; Employee can manage permitted own contact details |
| 3 | **Attendance & Leave** | **Attendance**: Clock In/Out, timer, attendance history, correction requests. **Leave Management**: apply, balances, approval/rejection, history |
| 4 | Payroll Management | Salary calculations, pending payroll handling, Admin Mark Paid, paid-payslip history |
| 5 | Department & Designation | Department and designation records, linked staff |
| 6 | **Performance & Tasks** | **Performance Appraisals**: draft/finalized ratings. **Task Management**: work assignments, statuses and deadline requests |
| 7 | User & Role Management | Admin management of accounts, roles and active status |
| 8 | Backup & Audit Logs | Manual and logout backups, integrity check and restore; real activity/error audit |

**Related notification view:** A dedicated Notification page can show inbox and, for authorized Admin/HR, manual sending. In the inspected ZIP, it is entered from the Dashboard bell and is not a sidebar module. Do not describe a planned sidebar change as already implemented.

## 3. User boundaries

| User | Can work with | Cannot do |
|---|---|---|
| Admin | Organizational records, payment confirmation, users, backups and audit | Bypass validation, undo a locked Paid record through normal workflow |
| HR Manager | Employee operations, leave/attendance review, payroll preparation, appraisals and work allocation | Open Admin user-role console; confirm Mark Paid; restore database |
| Employee | Own profile, attendance, leave, finalized reviews, paid payslips, assigned tasks, notifications | Read other employees' protected records; approve own requests; manage system users |

## 4. Q01 reliability scope

1. Backup - verified SQLite snapshot with recovery checks.
2. Audit - real actions, actor, result and timestamp.
3. Validation - correct data types, dates, uniqueness and business boundaries.
4. Error Recovery - transactions and safe exception handling.
5. Roles - permission checks in services as well as visible pages.

## 5. Non-functional scope

- **Usability:** Compact tables, Filter/Actions overlays, readable validation messages.
- **Data integrity:** Unique keys and foreign-key constraints.
- **Security:** PBKDF2 password hashes, scoped account access.
- **Maintainability:** Separate UI, services and database code.
- **Reliability:** Backup verification, audit logs and rollback on failure.

## 6. Out of scope

Recruitment workflows, document repository, external payroll bank transfer, cloud synchronization, native mobile application, SMS/email delivery and online subscription billing.

## 7. Source-of-truth note

The inspected supplied build uses **SQLite schema v11**. It contains `holiday_schedules` and `working_day_exceptions` storage from a migration, but an active company-holiday management screen/service was not verified in this ZIP. These tables alone are not evidence of a completed holiday module. Historical data should not be modified to make documentation fit a plan.
