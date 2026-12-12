# FMEA - Failure Mode and Effects Analysis

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning and formula

FMEA asks: **What can fail, how serious is it, and what control lowers the risk?** Each problem is rated using:

- **S (Severity)**: Impact if the problem happens; 1 = small, 10 = severe.
- **O (Occurrence)**: Estimated likelihood; 1 = rare, 10 = frequent.
- **D (Detection)**: Difficulty detecting before harm; 1 = easy, 10 = hard.

**RPN = S x O x D**. A higher Risk Priority Number means the issue should receive more attention.

## 2. Applied FMEA matrix

The scores below are an **engineering assessment of potential risk**, not counts of actual production defects. Initial and residual ratings come from the project's documented FMEA baseline.

| ID | Possible failure | Effect | Before S/O/D | Before RPN | Control implemented | After S/O/D | After RPN |
|---|---|---|---:|---:|---|---:|---:|
| FM01 | Logout leaves protected page open | Unauthorized access | 8/6/5 | 240 | Logout and window lifecycle handling | 8/1/2 | 16 |
| FM02 | Last Admin deactivated | Admin lockout | 9/4/6 | 216 | Sole-Admin safeguard | 9/1/1 | 9 |
| FM03 | Partial database update | Incorrect business records | 10/4/5 | 200 | Transaction rollback and backup | 5/1/2 | 10 |
| FM04 | Password passed in CLI argument | Credential exposure | 9/5/4 | 180 | Secure password input | 9/1/1 | 9 |
| FM05 | Invalid backup restored | Data loss | 9/4/5 | 180 | Integrity checks and safety snapshot | 4/1/2 | 8 |
| FM06 | Tk callbacks fire after window closes | GUI errors | 5/7/4 | 140 | Cancel stale callbacks | 5/1/1 | 5 |
| FM07 | Delete linked department | Orphan staff records | 7/5/3 | 105 | Foreign keys / restrict deletion | 7/1/1 | 7 |
| FM08 | Weak password hashing | Higher password risk | 8/3/5 | 120 | PBKDF2 with 600,000 iterations | 8/1/1 | 8 |
| FM09 | Invalid salary deduction | Wrong net salary | 7/5/3 | 105 | Payroll validation and Decimal | 7/1/1 | 7 |
| FM10 | Duplicate Clock In | Wrong attendance | 6/5/3 | 90 | One daily record and state checks | 6/1/1 | 6 |
| FM11 | Overlapping leave dates | Wrong leave balance | 6/5/3 | 90 | Date-range validation | 6/1/1 | 6 |
| FM12 | Finalized review edited | Unfair/changed rating | 6/4/3 | 72 | Finalized review lock | 6/1/1 | 6 |
| FM13 | Login screen not maximized | Poor usability | 4/7/2 | 56 | Window startup handling | 4/1/2 | 8 |

## 3. Worked example

FM01 has **S = 8, O = 6, D = 5**, so initial **RPN = 8 x 6 x 5 = 240**. With better logout control, assessed residual ratings **8 x 1 x 2 = 16**.

## 4. Summary

- 13 failure modes assessed.
- Sum of initial RPNs: **1,794**; mean **138.00**.
- Sum of residual estimated RPNs: **105**; mean **8.08**.
- Assessed reduction in modelled RPN score: **94.1%**.

**Important:** 94.1% is a change in *estimated risk scores*, **not** a measured 94.1% decrease in real-world defects. Do not mix FMEA scores with the separate observed defect counts.

## 5. Priority and action

The highest initial RPNs concerned logout, Admin lockout, partial database changes and credential exposure. The matching software safeguards exist in `main_window.py`, `user_service.py`, `connection.py` and `security.py`/`auth_service.py`.

Further Windows GUI checks and restored automated testing may be needed after future code updates.
