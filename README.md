# Employee Management System (EMS)

**Course:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Assigned Quality Goal:** Q01 - Improve Reliability  
**Platform:** Python 3.13 + CustomTkinter + SQLite3 Windows desktop app

## 1. About the project

EMS keeps employee, attendance, leave, salary and work information in one local database. Three roles have different permissions: Admin, HR Manager and Employee. The five Q01 reliability safeguards are **Auto Backup, Audit Log, Input Validation, Error Recovery and User Roles**.

## 2. Application modules

| Main Admin sidebar | Work area |
|---|---|
| Dashboard | Role-specific KPIs, reports, charts |
| Employee Management | Staff directory and records; Employee My Profile |
| **Attendance & Leave** | One workspace with **Attendance** and **Leave Management** tabs |
| Payroll Management | Salary slips and protected payment status |
| Department & Designation | Department/job structure |
| **Performance & Tasks** | One workspace with **Performance Appraisals** and **Task Management** tabs |
| User & Role Management | Admin account and role operations |
| Backup & Audit Logs | **Backup & Recovery** and **Audit Logs** tabs |

Admin has 8 primary entries, HR has 6 and Employee has 5 based on the role configuration in the uploaded build. Notifications is opened through the **Dashboard bell**, then displayed as a separate full page. It is not a sidebar entry in this ZIP.

## 3. Technology and source files

```text
main.py                 App entry point
bootstrap_admin.py      First Admin setup utility
app/core/               Configuration, security, currency, errors
app/database/           SQLite connection and schema migrations
app/services/           Business logic, access control, backup, audit
app/ui/                 Login, main navigation, tabs, dialogs and tables
  pages/                Module screens (Attendance & Leave, etc.)
  components/           Shared table, scrolling and window helpers
data/ems.db             Local sample database (keep private)
docs/                   Required academic documents
```

## 4. Install and run on Windows

In PowerShell:

```powershell
cd "C:\PROJECTS\Employe-managment-system"
python -m pip install -r requirements.txt
python main.py
```

If this is a fresh database with no Admin, follow the existing `bootstrap_admin.py` setup instructions. Do not put real passwords in a command, source file or public README.

## 5. How the project was developed (simple sequence)

1. Desktop foundation and navigation.
2. Employee/department SQLite tables and data constraints.
3. Login, sessions and three-role access control.
4. Employee, **Attendance & Leave**, payroll, department, **Performance & Tasks**, and reporting workflows.
5. Five Q01 reliability safeguards.
6. Improved role-specific workflows, dashboard, scrolling, Filter/Actions overlays, account onboarding and notifications.
7. TQM risk analysis, defects, corrections and supporting documentation.

The complete evidence-supported sequence is in [`docs/Development_Log.md`](docs/Development_Log.md). It is **not a fabricated Git commit list**.

## 6. Current supplied-project evidence

- SQLite schema version **11**, with read-only `PRAGMA integrity_check` reporting **ok**.
- Provided database snapshot: **12 employees**, **6 users**, **17 tasks**, **9 notifications**.
- Previous reported full automated suite: **175 passed, zero failures**; test files were subsequently removed from the project and stored externally. This is **historical** evidence, not a fresh suite run.
- The uploaded Git repository has **no commits yet**. Do not assign fictitious commit hashes.
- Historical holiday/working-exception tables are not proof that an active holiday UI exists in this supplied build.

## 7. Required academic documents - review order

| Evaluation stage | Documents |
|---|---|
| **Review 1** | [Project Proposal](docs/Project_Proposal.md), [Scope](docs/Project_Scope.md), [SRS](docs/SRS.md), [Architecture](docs/System_Architecture_Diagram.md), [Flowchart](docs/System_Flowchart.md) |
| **Review 2** | Demonstrate working CRUD and Q01 features; use SRS, [Test Report](docs/Test_Report.md) and [Development Log](docs/Development_Log.md) |
| **Review 3** | [CTQ Tree](docs/CTQ_Tree.md), [SIPOC](docs/SIPOC_Diagram.md), [FMEA](docs/FMEA_Matrix.md), [Defect Log](docs/DEFECT_LOG.md) |
| **Review 4** | [Checksheet](docs/Checksheet.md), [Pareto](docs/Pareto_Chart.md), [Fishbone](docs/Fishbone_Diagram.md), [PDCA](docs/PDCA_Log.md) |
| **Final** | [User Manual](docs/User_Manual.md), Test Report, Development Log and this README; live demo/viva |

There are **17 required project documents including this README**. This documentation set does not introduce new optional guides.

## 8. Important safety notes

- Do not publish real employee data, plaintext credentials or the live database to a public repository.
- Keep backup and restore operations authorized.
- Use real defect counts and measured test results in academic work.
- Application code and SQLite data are unchanged by the documents-only package.
