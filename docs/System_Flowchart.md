# System Flowchart - Employee Management System

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Main user flow

```mermaid
flowchart TD
    A[Start application] --> B[Login screen]
    B --> C{Credentials valid?}
    C -- No --> D[Show safe error] --> B
    C -- Yes --> E{Temporary password?}
    E -- Yes --> F[Change password] --> G[Role-specific Dashboard]
    E -- No --> G
    G --> H[Select permitted module]
    H --> I[Check role and input]
    I --> J{Authorized and valid?}
    J -- No --> K[Show message and do not change data] --> G
    J -- Yes --> L[Perform database transaction]
    L --> M[Refresh data and audit action]
    M --> G
    G --> N[Sign Out]
    N --> O[Automatic SQLite backup attempt]
    O --> P[Clear session and show Login]
```

## 2. Attendance & Leave - two-tab workflow

```mermaid
flowchart TD
    A[Open Attendance and Leave] --> B{Choose tab}
    B -- Attendance --> C[View personal/current attendance]
    C --> D{Action}
    D -- Clock In --> E[Validate and save clock-in]
    E --> F[Display live working timer]
    D -- Clock Out --> G[Validate and save clock-out]
    D -- Request correction --> H[Save request for reviewer]
    B -- Leave Management --> I[Apply for leave]
    I --> J[Validate dates and ownership]
    J --> K[Save Pending leave request]
    K --> L[Admin/HR approval or rejection]
    L --> M[Notify employee of decision]
```

Both functions are inside the **same Attendance & Leave workspace**, separated by tabs for ease of use.

## 3. Payroll status flow

```mermaid
flowchart LR
    A[Prepare payroll] --> B[Pending]
    B --> C{Admin confirms Mark Paid?}
    C -- Yes --> D[Paid and permanently locked]
    C -- No --> B
    D --> E[Employee own Paid payslip]
```

## 4. Performance & Tasks

**Performance tab:** Create Draft -> Review four criteria -> Finalize -> Employee reads own finalized review.  
**Task tab:** Assign work -> Pending -> In Progress -> Completed; optional deadline request reviewed by Admin/HR.

## 5. Failure handling

- Invalid input: reject before any database update.
- Permission denied: no changes to protected data.
- Failed transaction: roll back to last consistent state.
- Backup failure on logout: log failure and still clear the session.

The flowchart represents actual source-supported workflows, not invented historical changes.
