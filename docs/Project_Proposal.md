# Project Proposal - Employee Management System

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Problem we are solving

Many small organizations keep employee details, attendance, leave, salaries and work assignments in different files. Searching records, calculating pay, identifying absent staff and keeping evidence of changes become difficult. An incorrect edit or database failure may cause data loss.

Our proposed solution is a single Windows desktop Employee Management System (EMS) backed by an SQLite database. It supports three users: Admin, HR Manager and Employee.

## 2. Project aim

Build a simple, usable employee-management desktop application and improve its **reliability** using five safeguards: automatic backup, audit logging, input validation, error recovery and role-based access control.

## 3. Main objectives

1. Keep organizational and employee records in one database.
2. Provide attendance and leave operations in one **Attendance & Leave** workspace, with two tabs.
3. Calculate salaries and preserve paid-payslip history.
4. Track performance reviews and assigned work in one **Performance & Tasks** workspace, with two tabs.
5. Display meaningful dashboard information and reports.
6. Restrict each operation to its authorized role.
7. Keep genuine evidence of defects, fixes and testing for the TQM reviews.

## 4. Planned desktop layout (final project design)

| Main workspace | Purpose |
|---|---|
| Dashboard | Role-specific overview, charts and reports |
| Employee Management | Employee records; employee self-profile |
| Attendance & Leave | Attendance tab + Leave Management tab |
| Payroll Management | Salary processing and payslips |
| Department & Designation | Organization structure |
| Performance & Tasks | Performance Appraisals tab + Task Management tab |
| User & Role Management | Admin-only account administration |
| Backup & Audit Logs | Admin-only Backup & Recovery tab + Audit Logs tab |

The **Notifications** full page in the inspected build is opened from the Dashboard notification bell. It is not a main sidebar item in that build. The Admin, HR and Employee sidebars show only their permitted modules.

## 5. Tools and resources

| Item | Choice | Why used |
|---|---|---|
| Language | Python 3.13 | Easy-to-read code and built-in SQLite support |
| Interface | CustomTkinter | Desktop forms, tables and dialogs |
| Database | SQLite3 | Local relational storage with transactions |
| Charts | Matplotlib | Dashboard and Pareto visualization |
| Quality method | CTQ, SIPOC, FMEA, checksheet, Pareto, fishbone, PDCA | BBAT104 Review 3 and Review 4 |
| Version control | Git / GitHub | Track real future changes; do not invent commits |

## 6. Q01 - five reliability requirements

| ID | Feature | Expected benefit |
|---|---|---|
| Q01-01 | Automatic backup and controlled restore | Recover safely after problems |
| Q01-02 | Audit Log | Know who changed what and when |
| Q01-03 | Input Validation | Stop incorrect or duplicate data |
| Q01-04 | Error Recovery | Roll back failed changes without partial updates |
| Q01-05 | User Roles | Prevent unauthorized access |

## 7. Development sequence

1. Create the Python desktop foundation and navigation.
2. Build and initialize the SQLite database.
3. Add secure login, accounts and RBAC.
4. Implement the business modules and their input checks.
5. Add Q01 backup, audit and recovery controls.
6. Complete role-specific workflows, dashboards and useful UI controls.
7. Verify behavior; prepare the prescribed TQM tools and documentation.

This sequence explains the work; it does **not** represent Git commits or claim exact implementation dates.

## 8. Success criteria

- Existing employee records survive upgrades and normal operations.
- Attendance, leave, payroll and tasks follow valid status transitions.
- Employees only see their own protected records.
- Backups are verifiable; failing operations do not corrupt existing records.
- Actual tests and defects are recorded honestly in the Test Report and Defect Log.

## 9. Boundaries

Recruitment, candidate interviews, document storage and online payment-gateway integration are outside this project. The supplied ZIP has sample organizational records for demonstration; they are not real company transactions.
