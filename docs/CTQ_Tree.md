# CTQ Tree - Critical to Quality

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

CTQ means **Critical to Quality**. It translates a user's broad expectation ("the EMS should be reliable") into small requirements that we can inspect or test.

## 2. Our main quality goal

**Q01 - Improve Reliability** means protect employee information, prevent wrong actions and recover safely after errors.

```mermaid
flowchart TD
    A[Q01: Reliable EMS] --> B[Safe and correct data]
    A --> C[Secure access]
    A --> D[Recoverable system]
    A --> E[Stable workflows]
    B --> B1[Input validation and database constraints]
    B --> B2[Transactions with rollback]
    C --> C1[PBKDF2 password hashing]
    C --> C2[Role and ownership checks]
    D --> D1[Verified SQLite backups]
    D --> D2[Restore checks and audit]
    E --> E1[Correct attendance and leave status]
    E --> E2[Paid payroll and finalized-review locks]
```

## 3. CTQ requirement table

| User need | Measurable quality requirement | How we check | Evidence in EMS |
|---|---|---|---|
| Correct employee data | No duplicate employee codes | Try a duplicate ID in isolated DB | SQLite uniqueness and `employee_service.py` |
| Secure access | Unauthorized request rejected | Call protected service with wrong role | `rbac.py` and service checks |
| Trustworthy salary slips | Do not reverse a Paid slip | Try changing Paid status | `payroll_service.py` lock |
| Safe logout | Session ends even if backup fails | Inject backup failure in isolated check | `backup_service.py`, logout handling |
| Data recovery | Backup integrity check succeeds | `PRAGMA integrity_check` | `backup_service.py` |
| Traceability | Critical actions recorded with timestamp | Inspect `audit_logs` | `audit_service.py` |
| Correct shifts | One valid Clock In/Clock Out transition | Test duplicate/invalid actions | `attendance_service.py` |
| Clear leave processing | Only valid decision transitions accepted | Review Pending vs decided leave | `leave_service.py` |

## 4. Five Q01 controls and CTQ relationship

1. **Backup** supports recoverability.
2. **Audit logging** supports traceability.
3. **Input validation** supports data correctness.
4. **Error recovery** supports transactional safety.
5. **Role permissions** support access security.

## 5. Evidence limit

These are design targets and check methods. A test pass is not a guarantee of zero future failures. Historical tests are listed in the Test Report. A new GUI session must be verified manually before claiming a fresh manual pass.
