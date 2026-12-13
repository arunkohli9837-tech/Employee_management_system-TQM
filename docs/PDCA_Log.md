# PDCA Log - Continuous Improvement

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

**PDCA = Plan - Do - Check - Act.** It means identify a problem, make a limited fix, check the result and keep the reliable approach.

## 2. Cycle A - GUI callback reliability

| Phase | What happened |
|---|---|
| Plan | Prevent callbacks running after a page/window was destroyed (DEF-001). |
| Do | Introduce callback/window lifecycle cleanup. |
| Check | Previous Task 02A verification reported callback warnings resolved. |
| Act | Retain lifecycle cleanup and retest after later UI changes. |

## 3. Cycle B - Authentication and access security

| Phase | What happened |
|---|---|
| Plan | Address weak work factor, exposed CLI password input and sole-Admin lockout risk (DEF-002 to DEF-004). |
| Do | Use PBKDF2 600k iterations, safe bootstrap and account safeguards. |
| Check | Earlier security regression tests reported passing; safeguards remain in the source. |
| Act | Apply service-level authorization consistently to new features. |

## 4. Cycle C - Login and Sign Out experience

| Phase | What happened |
|---|---|
| Plan | Resolve unmaximized Login and failed Sign Out (DEF-005, DEF-006). |
| Do | Update startup geometry and coordinated logout handling. |
| Check | Historical automated GUI tests reported success; student later reported normal application use. |
| Act | Keep repeated Login -> Sign Out -> Login testing on the manual checklist. |

## 5. Cycle D - Reliable business records

| Phase | What happened |
|---|---|
| Plan | Avoid incorrect financial, attendance, leave and performance transitions. |
| Do | Use transaction rollback, input checks, Paid locking and Finalized-only review rules. |
| Check | Previous integrated 175-test suite passed before the tests folder was removed. |
| Act | Preserve records, use isolated databases for future regression and maintain the Test Report. |

## 6. Review 4 conclusion

The project uses documented problems to choose corrective actions. PDCA is continuous: the next change should be inspected, tested and recorded. Historical test results are not a substitute for current manual acceptance.
