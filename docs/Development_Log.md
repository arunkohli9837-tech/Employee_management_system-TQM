# Development Log - Actual Project Building Sequence

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## How to read this log

This is a **feature-by-feature development record**, arranged in the order the project evolved from basic setup to the current desktop application. The main evidence is the source code, database migrations and previously recorded verification. These stages are **not Git commits**: the uploaded `.git` repository contains no commit history. We do not assign fictional commit IDs, dates, authors or hashes.

The final user-facing design has one **Attendance & Leave** workspace with an Attendance tab and a Leave Management tab. It is documented as one functional module throughout the final requirements and architecture. The same principle applies to Performance & Tasks.

## Stage 01 - Desktop foundation (Review 1)

**Goal:** Start a usable Windows EMS shell.  
**Work:** Python/CustomTkinter structure, Login and Main Windows, navigation, dark UI and page layout.  
**Evidence:** `main.py`, `app/ui/main_window.py`, `app/core/config.py`.  
**Quality check:** Pages route through the central window and navigation rules.

## Stage 02 - Database foundation (Review 1 / Review 2)

**Goal:** Store employee information reliably.  
**Work:** Departments, designations, employees, key constraints, database initialization.  
**Evidence:** `app/database/schema.py`; schema migration **v1**, recorded **15 November 2026**.  
**Quality check:** Foreign keys and unique employee identifiers.

## Stage 03 - User authentication and roles (Review 2)

**Goal:** Make the system secure for multiple types of users.  
**Work:** Users table, PBKDF2 password hashing, Admin/HR/Employee sessions and role checks.  
**Evidence:** `auth_service.py`, `rbac.py`, `user_service.py`; migration **v2** on **15 November 2026**.  
**Quality check:** Invalid passwords rejected; restricted services guarded.

## Stage 04 - Main employee workflows (Review 2)

**Goal:** Connect the desktop screens to useful daily operations.  
**Work:** Employee, attendance, leave, payroll, performance, tasks, audit and settings data tables/services.  
**Evidence:** Corresponding `app/services/` files; migration **v3**, **15 November 2026**.  
**UI model:** **Attendance & Leave** is presented as one two-tab work area; **Performance & Tasks** is another two-tab work area.

## Stage 05 - Data consistency and forms (Review 2)

**Goal:** Make records easier to manage without losing relationships.  
**Work:** Department/designation codes, punctuality rating and employee detail view updates.  
**Evidence:** Migration **v4**, **3 December 2026**; `department_service.py`, `employee_service.py`, `performance_service.py`.  
**Quality check:** Required values, identifier uniqueness and relationship rules.

## Stage 06 - Payroll payment safety (Review 2 / Q01)

**Goal:** Keep salary slips accurate and final payments protected.  
**Work:** Payroll processed/paid metadata, Admin confirmation, permanent Paid lock and INR display.  
**Evidence:** Migration **v5**, **6 December 2026**; `payroll_service.py`, `currency.py`.  
**Quality check:** No ordinary reversal/edit/delete of Paid slips; Employee views own Paid slips.

## Stage 07 - Full activity audit and backup controls (Q01)

**Goal:** Recover data and track important changes.  
**Work:** Richer audit fields, manual backup/restore and automatic verified backup on logout.  
**Evidence:** Migration **v6**, **6 December 2026**; `audit_service.py`, `backup_service.py`.  
**Quality check:** Restore checks, fallback error logging and role permissions.

## Stage 08 - Employee self-service and HR requests

**Goal:** Give Employee and HR separate everyday responsibilities.  
**Work:** Employee self-profile/password changes, attendance correction requests and task deadline requests.  
**Evidence:** Migration **v7** and `attendance_service.py`, `task_service.py`, `user_service.py`.

## Stage 09 - Detailed task and account workflow

**Goal:** Improve task scheduling and new employee account onboarding.  
**Work:** Task `deadline_date`, HR-scoped Employee login creation/reset and first-login password change.  
**Evidence:** Migrations **v8** and **v9**, **13 December 2026**; relevant services.

## Stage 10 - Responsive desktop interaction

**Goal:** Keep navigation and tables easy to use.  
**Work:** Shared Filter and Actions overlays, desktop scrolling, stable page switching and role-specific dashboards.  
**Evidence:** `app/ui/components/data_table.py`, `scroll_utils.py`, `window_utils.py`, `main_window.py`.  
**Quality check:** Manual Windows mouse/touchpad and navigation verification remains important.

## Stage 11 - Live time and notification data

**Goal:** Show working time and communicate request decisions.  
**Work:** Live elapsed attendance timer; persistent notifications; associated database tables.  
**Evidence:** Migrations **v10** and **v11** on **14 December 2026**; `notification_service.py`, `notifications_page.py`.  
**Current UI detail:** Notifications page is launched from the Dashboard bell in the supplied build. Holiday schedule tables exist, but active holiday management cannot be claimed merely from storage tables.

## Stage 12 - Verification and academic TQM documents

**Goal:** Prepare evidence for all four reviews.  
**Work:** The five Q01 safeguards, documented 6-defect baseline, FMEA, CTQ, SIPOC, checksheet, Pareto, fishbone, PDCA and User Manual.  
**Evidence:** `docs/`, `README.md`, historical Test Report.  
**Test evidence:** Prior full suite **175 tests, all passed** (reported before the `tests/` folder was removed). No fresh full suite can be run from this archive without restoring its external backup.

## Project review mapping

| Review | Development stages | Evidence to show |
|---|---|---|
| Review 1 | 01-02 | Proposal, scope, SRS, architecture, flowchart |
| Review 2 | 03-09 | Working CRUD, combined tabs, Admin/HR/Employee roles, five Q01 features |
| Review 3 | Reliability analysis | CTQ, SIPOC, FMEA, Defect Log |
| Review 4 | Defect and improvement analysis | Checksheet, Pareto, Fishbone, PDCA |
| Final | Application demonstration | README, User Manual, real test/bug evidence |

## Git history: separate from the Development Log

At archive inspection, the local `master` branch has **no commits**. These stages are **not** 12 commits or 30 commits. A meaningful Git history must be created through genuine future code/document changes, not through invented historical backdating. Record real commit hashes only after they exist.
