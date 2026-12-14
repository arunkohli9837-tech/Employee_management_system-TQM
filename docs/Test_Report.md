# Test Report - EMS Reliability Verification

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Why testing matters

Our assigned quality goal is **Q01 - Improve Reliability**. Tests should show that records are valid, access is restricted, and a failed operation does not break the database.

## 2. Test environment and current evidence

| Item | Evidence |
|---|---|
| Application | Python 3.13, CustomTkinter, SQLite3 on Windows |
| Database in supplied ZIP | SQLite schema **v11**, integrity check `ok` during document preparation |
| Historical full regression | **175 tests executed, 175 passed, 0 failed, 0 errors, 0 skipped** |
| Historical execution time | **261.485 seconds** (reported by the development tool during cleanup) |
| Test source | `tests/` removed from the submitted project after external backup |
| Fresh full test run for this document update | **Not performed** - test source not present in uploaded ZIP |
| Manual GUI testing for this document update | **Not performed** - requires student Windows walkthrough |

The 175-test result is **historical**, not a test of a new documentation ZIP or a claim that the removed test files are still present.

## 3. Development verification milestones

These earlier results were reported while implementing the project. They describe different snapshots and must not be added together.

| Development milestone | Previously recorded result |
|---|---|
| Database foundation | 29 tests passing |
| Secure authentication and hardening | 59 tests passing |
| Login/Logout lifecycle fixes | 65 tests passing |
| Integrated project modules and test expansion | 129 tests passing |
| Extended role/filter/HR account and UI testing | 175 tests passing |

## 4. Key scenarios that need to work

| Case | Expected result | Verification source |
|---|---|---|
| Valid Admin login | Opens Admin dashboard | `auth_service.py` and historical tests |
| Wrong password | Securely rejects login | `auth_service.py` and historical tests |
| Employee opens Admin backup | Access denied | `rbac.py` and historical role tests |
| Duplicate employee code | No duplicate saved | `employee_service.py` / SQLite constraint |
| Duplicate attendance Check In | Reject duplicate daily shift | `attendance_service.py` |
| Attendance Clock Out | Saves correct duration | `attendance_service.py` |
| Leave with invalid/overlap dates | Reject invalid request | `leave_service.py` |
| Payroll becomes Paid | Record cannot be normally edited/reversed | `payroll_service.py` |
| Employee requests another employee's payslip | Access denied | `payroll_service.py` |
| Employee sees a Draft review | Not visible | `performance_service.py` |
| Invalid role/account action | Access denied | `rbac.py` / `user_service.py` |
| Backup integrity | SQLite check reports valid backup | `backup_service.py` |
| Failed transaction | No partial records remain | `connection.py` |
| Notifications | Only intended recipient can read message | `notification_service.py` |

This table lists expected behaviors and code locations, **not** fresh test passes in the current session.

## 5. Database and data preservation review

For the **provided uploaded ZIP** the read-only database check showed:

- Schema version: **11**.
- Employees: **12**.
- User accounts: **6**.
- Attendance records: **13**.
- Payroll records: **7**.
- Performance reviews: **5**.
- Tasks: **17**.
- Notifications: **9**.
- Audit events: **208**.
- `PRAGMA integrity_check`: **ok**.

These counts are an uploaded data snapshot. They are not a claim about the student's newer local database.

## 6. Student manual demonstration checklist

- [ ] Login as Admin, HR Manager and Employee.
- [ ] Check only authorized sidebar entries appear.
- [ ] Open both **Attendance** and **Leave Management** tabs in one workspace.
- [ ] Clock In, observe timer, then Clock Out in a safe demo dataset.
- [ ] Submit leave and view actual approval or rejection.
- [ ] Check Employee sees only own Paid payslips and Finalized reviews.
- [ ] Check Task Management and existing task actions.
- [ ] Open Filter and Actions dropdowns without clipping.
- [ ] Open Notifications from the Dashboard bell in this supplied build.
- [ ] Verify automatic backup and secure Sign Out.
- [ ] Check Windows mouse-wheel/touchpad scrolling and page switching.

Record check marks **after** manual testing, not in advance. Use a backup/test database for actions that modify records.

## 7. Relation to the TQM documents

- Observed problems: `DEFECT_LOG.md`.
- Distinct defect tally: `Checksheet.md`.
- Chart of those counts: `Pareto_Chart.md`.
- Potential risk assessment: `FMEA_Matrix.md`.
- Corrective cycles: `PDCA_Log.md`.

Do not invent additional defects, Git commits, pass counts or dates.
