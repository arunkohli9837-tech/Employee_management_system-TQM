# SIPOC Diagram - EMS Processes

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

SIPOC is a process map: **Suppliers - Inputs - Process - Outputs - Customers**. It helps identify where mistakes could enter and who receives the result.

## 2. Overall EMS SIPOC

| Suppliers | Inputs | Process | Outputs | Customers |
|---|---|---|---|---|
| Admin, HR, Employee | Records, dates, salaries, credentials, tasks | Authenticate -> validate -> perform business action -> save -> audit | Updated staff information, attendance, payslips, review status, alerts | Admin, HR Manager, Employee |

## 3. Attendance & Leave SIPOC (one work area)

| Step | Example |
|---|---|
| Suppliers | Employee entering attendance/leave information; HR/Admin reviewer |
| Inputs | Employee ID, attendance time, leave dates, reason |
| Process | **Attendance tab:** Clock In/Out, calculate hours, request correction. **Leave Management tab:** apply, validate, review, decide |
| Outputs | Saved attendance, worked duration, approved/rejected leave, notifications |
| Customers | Employee, HR Manager, Admin |

```mermaid
flowchart LR
    A[Employee request or shift action] --> B[Validate identity and data]
    B --> C[Attendance or Leave service]
    C --> D[SQLite transaction]
    D --> E[Saved record and audit]
    E --> F[Updated page or notification]
```

## 4. Payroll SIPOC

| Suppliers | Inputs | Process | Outputs | Customers |
|---|---|---|---|---|
| Admin/authorized HR, employee salary record | Basic salary, allowance, deduction, month | Validate amounts -> calculate -> create Pending -> Admin Mark Paid | Paid payslip with locked history | Employee and Admin |

**Quality risk:** wrong pay or double payment. **Control:** `Decimal` arithmetic, duplicate-period checks and Paid lock.

## 5. Employee login SIPOC

| Suppliers | Inputs | Process | Outputs | Customers |
|---|---|---|---|---|
| Admin/HR Manager | Eligible employee record | Create Employee-only account -> hash temporary password -> first-login change | Secure linked Employee account | New Employee |

**Quality risk:** credential leakage or HR creating Admin accounts. **Control:** scoped service permissions and password hashing.

## 6. Backup SIPOC

| Suppliers | Inputs | Process | Outputs | Customers |
|---|---|---|---|---|
| System/Admin | Live SQLite database | SQLite backup -> integrity check -> audit | Verifiable backup file | Admin and system recovery workflow |

## 7. How SIPOC helps Q01

SIPOC identifies input validation points, responsible actors, possible failures and expected outputs. It links directly to the FMEA risk register and the Test Report.
