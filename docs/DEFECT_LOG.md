# Defect Log - Observed EMS Problems

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

A defect is a problem found while developing or checking the application. This document lists **only issues for which previous project notes contain evidence**. We do not create artificial bugs to make the report longer.

## 2. Historical defect register

| ID | Development area | Observed problem | Corrective action | Evidence/status |
|---|---|---|---|---|
| DEF-2026-001 | Tkinter callbacks | Scheduled callbacks produced warnings after UI lifecycle changes | Clean callback cancellation | Recorded Task 02A; earlier verification indicated fixed |
| DEF-2026-002 | Password hashing | Hashing work factor below 600,000 PBKDF2 iterations | Strengthen work factor | Recorded security review; code now sets 600,000 |
| DEF-2026-003 | Admin bootstrap CLI | Plaintext `--password` argument could be exposed | Use safer secret input, reject unsafe flag | Recorded security review; fixed in code |
| DEF-2026-004 | Admin account safeguards | Last active Admin could be deactivated | Block sole-Admin lockout | Recorded security review; safeguard present |
| DEF-2026-005 | Login window | Login started without maximized layout | Apply maximized startup behavior | Recorded UI review; fix in source |
| DEF-2026-006 | Sign Out | Protected main page remained after Sign Out | Correct window/session lifecycle | Recorded Task 03C; automated fix previously reported |

## 3. Why only six?

These are **six distinct documented early defects**, not the total number of errors the application will ever have. We have no reliable per-day defect-occurrence tally. One bug appearing multiple times is still one distinct defect unless occurrences are separately documented.

## 4. Root cause groups

| Group | Defect IDs | Distinct count |
|---|---|---:|
| Authentication and user security | 002, 003, 004 | 3 |
| Window startup and logout | 005, 006 | 2 |
| GUI callback cleanup | 001 | 1 |
| **Total** | **001-006** | **6** |

## 5. Corrective-action evidence

The latest Python source includes updated security policy, session handling and callback management. The previous full-suite report recorded **175/175 passing tests** before test files were removed. That historical result does not prove that all future builds have been tested.

## 6. How to record future defects

For every new issue write: unique ID, observed date, screen/service, clear steps to reproduce, expected result, actual result, severity, corrective code file, verification and whether it is open/closed. Do not add an issue merely because it is a possible FMEA risk.
