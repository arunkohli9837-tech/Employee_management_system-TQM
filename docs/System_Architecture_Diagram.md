# System Architecture - Employee Management System

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Architecture idea

We divided the program into three clear layers: the user interface, business services and database. Each layer has one job. This makes mistakes easier to locate and helps the Q01 reliability goal.

## 2. Three-layer design

```mermaid
flowchart TD
    A[Windows User] --> B[CustomTkinter: Login and Main Window]
    B --> C[Dashboard and Employee Management]
    B --> D[Attendance and Leave: two tabs]
    B --> E[Payroll and Department/Designation]
    B --> F[Performance and Tasks: two tabs]
    B --> G[User/Role and Backup/Audit]
    B --> H[Notifications view via Dashboard bell]
    C --> I[Python Service Layer]
    D --> I
    E --> I
    F --> I
    G --> I
    H --> I
    I --> J[RBAC and Business Validation]
    J --> K[SQLite Connection and Transactions]
    K --> L[(SQLite ems.db)]
    I --> M[Audit and Backup Services]
    M --> L
```

## 3. Where the code is stored

| Layer | Directory / example | Responsibility |
|---|---|---|
| Presentation | `app/ui/login_window.py` and `main_window.py` | Login, navigation, window lifecycle |
| Presentation | `app/ui/pages/attendance_leave_page.py` | Unified Attendance/Leave workspace |
| Presentation | `app/ui/pages/performance_tasks_page.py` | Unified Performance/Tasks workspace |
| Presentation | `app/ui/components/data_table.py` | Reusable tables, Filters and Actions |
| Services | `app/services/*.py` | Business rules, permissions, validation |
| Security | `app/core/security.py`, `app/services/rbac.py` | Password hashing and authorization |
| Data | `app/database/connection.py`, `schema.py` | SQLite connections, transactions, migrations |
| Reliability | `backup_service.py`, `audit_service.py`, `error_logger.py` | Snapshot, audit and error records |

## 4. Database organization

```mermaid
flowchart LR
    DEPT[departments] --> DES[designations]
    DES --> EMP[employees]
    EMP --> ATT[attendance]
    EMP --> LEAVE[leaves]
    EMP --> PAY[payroll]
    EMP --> PERF[performance_reviews]
    EMP --> TASK[tasks]
    EMP --> USR[users: linked accounts]
    USR --> NOTIF[notifications]
    USR --> AUD[audit_logs]
```

## 5. One request through the system

1. User clicks an action, such as **Apply Leave**.
2. The page collects dates and reason.
3. The service checks authentication, role and ownership.
4. The service validates the input and performs an SQLite transaction.
5. An appropriate real audit and notification event is recorded on success.
6. The page refreshes the current record status.

If validation fails, the transaction must not leave partial changes.

## 6. Reliability design decisions

- Password hashes are generated with PBKDF2-HMAC-SHA256, 600,000 iterations in config.
- SQLite foreign keys and transaction handling protect related records.
- Admin backup/restore and all-role logout backup use the existing backup service.
- Errors and sensitive operations are recorded without plaintext credentials.
- Pages are role filtered, but actual service permission checks remain necessary.

**Current inspected build:** schema version 11; the separate Notifications page opens through the Dashboard bell. The final module design deliberately presents attendance and leave as one two-tab workspace.
