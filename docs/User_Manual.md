# User Manual - Employee Management System

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. What is EMS?

EMS is a Windows desktop application to manage staff and their daily work. Admin, HR Manager and Employee each see the functions allowed for their role. The current project uses a dark CustomTkinter interface.

## 2. Start the software

1. Install Python 3.13 on Windows.
2. Open a terminal in the EMS project folder.
3. Install the required libraries if needed: `python -m pip install -r requirements.txt`.
4. Start the application: `python main.py`.
5. Enter a valid username and password. **Do not publish real credentials in documentation.**

If the user account has a temporary password, EMS requires a password change before normal navigation.

## 3. Main navigation

| Workspace | What you can do |
|---|---|
| Dashboard | See summaries, available charts and shortcuts |
| Employee Management / My Profile | Work with employee records or own profile |
| **Attendance & Leave** | Switch between **Attendance** and **Leave Management** tabs |
| Payroll Management / My Payslips | Work with payroll or view own Paid slips |
| Department & Designation | Work with organizational structure |
| **Performance & Tasks** | Switch between **Performance Appraisals** and **Task Management** tabs |
| User & Role Management | Admin-only account operations |
| Backup & Audit Logs | Admin-only Backup & Recovery and Audit Logs tabs |

The user's role determines which options appear. In the supplied ZIP, Notifications is a full page opened using the **Dashboard bell icon**, not a separate sidebar item.

## 4. Admin user guide

### 4.1 Employee records

1. Select **Employee Management**.
2. Search the directory or open the right-side **Filter** overlay.
3. Choose **Add Employee** to enter a record.
4. Use a row's **Actions** dropdown to perform an authorized edit, account creation or status change.
5. Save valid details. Required fields and duplicate identifiers are checked.

### 4.2 Department and designation

Use **Department & Designation** to manage organizational groups and positions. Deleting a linked record may be blocked to protect employee relationships.

### 4.3 Payroll

1. Open Payroll Management.
2. Process a valid salary slip.
3. Review allowance, deduction and net amount.
4. When genuinely confirmed, Admin uses **Mark Paid**.
5. The Paid record is locked in ordinary workflows; do not attempt to reverse it for a demonstration.

### 4.4 User and reliability controls

**User & Role Management:** Admin manages user accounts and roles. Do not disable the sole remaining Admin.  
**Backup & Audit Logs:** Create/verify backups, inspect real audit records and use restore only when authorized and necessary. Every intentional Sign Out triggers the existing automatic backup path.

## 5. HR Manager guide

1. View the HR-focused Dashboard.
2. Use Employee Management for authorized employee operations.
3. Open **Attendance & Leave**: review attendance/correction requests in the first tab; review employee leave requests in the second tab.
4. Prepare or inspect authorized payroll data, but **Mark Paid is Admin-only**.
5. Create/edit permitted Draft appraisals and manage assigned project work in **Performance & Tasks**.
6. In Employee Management, HR can create or reset an eligible **Employee** login. HR cannot create Admin or HR Manager accounts through this scoped workflow.
7. For temporary credentials, the employee changes the password on first login.

## 6. Employee guide

### 6.1 My Profile

Open **My Profile** to see employment details. Use **Edit Contact Info** for permitted phone/email changes and **Change Password** for account security. Salary, role and designation are not self-editable.

### 6.2 Attendance (first tab)

1. Open **Attendance & Leave** -> **Attendance**.
2. Click **Clock In** at the beginning of work, when permitted.
3. The live elapsed timer begins and follows the saved Clock In timestamp.
4. Click **Clock Out** when work is finished. The system saves the worked duration.
5. Use the available **Request Correction** action when a permitted record needs a review.

**Signing Out does not mean Clock Out**; use the actual attendance action to finish a shift. The timer uses stored timestamps, so page changes should not reset elapsed time.

### 6.3 Leave Management (second tab)

1. In the same **Attendance & Leave** page open **Leave Management**.
2. Select **Apply Leave**, dates, leave type and reason.
3. Submit a valid request and check status in the leave history.
4. Admin/HR reviews Pending requests.
5. Approval or rejection can be communicated using Notifications.

Employee cannot approve or reject their own leave request.

### 6.4 My Payslips

Open **My Payslips** to view only your own **Paid** records. Open payslip details for allowance, deduction and final salary. Pending payroll is not available to the Employee account.

### 6.5 Performance & Tasks

**Performance Appraisals tab:** See only your own Finalized reviews and manager feedback.  
**Task Management tab:** View assigned tasks and take permitted status/deadline-request actions.

## 7. Notifications

In this supplied build, click the Dashboard **bell** to open the Notifications page. Employee sees own inbox; authorized Admin/HR can compose and send a notification to actual eligible employee accounts. Mark messages as read when reviewed. Request approval/rejection notices are kept in the same notification storage.

## 8. Common problems and solutions

| Problem | What to check |
|---|---|
| Login denied | Username, password and account status |
| Protected page inaccessible | Logged-in role does not have permission |
| Employee has no payroll results | Only Paid slips are visible; check pay period |
| Clock In unavailable | Existing attendance state or service validation |
| Form refuses Save | Required values, date format, duplicate code or invalid input |
| Backup fails | Database accessibility, target folder and integrity checks |
| Data table is too wide | Horizontal scrollbar; Actions dropdown rather than many inline buttons |

Do not work around a validation error by changing the database directly. Contact an authorized user or inspect the actual error/audit record.

## 9. Safety for demonstration

- Use test/demonstration records, not real employee personal data.
- Back up the database before any destructive operation.
- Do not share passwords or live database files publicly.
- The ZIP contains sample records and a historical Test Report; current GUI acceptance should be checked on the student's Windows machine.
