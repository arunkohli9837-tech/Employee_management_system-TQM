# Fishbone Diagram - Root Cause Analysis

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

A Fishbone (Ishikawa) diagram groups possible causes of a problem. In this project we use it to understand why **security and desktop lifecycle defects** were encountered during development.

## 2. Main effect

**Effect:** Unexpected desktop behavior or unsafe access conditions in the EMS.

```mermaid
flowchart LR
    A[People / Usage] --> Z[Unreliable or unsafe EMS operation]
    B[Process] --> Z
    C[Software code] --> Z
    D[System / Environment] --> Z
    A1[Unclear action expectations] --> A
    B1[Missing negative test cases] --> B
    B2[Incomplete logout checks] --> B
    C1[Callbacks after widget destruction] --> C
    C2[Weak authentication defaults] --> C
    C3[Missing sole-Admin guard] --> C
    D1[Windows maximization differences] --> D
    D2[Tkinter event-loop behavior] --> D
```

The branches represent a **root-cause analysis model**; individual branches are hypotheses unless supported by an observed defect.

## 3. Known evidence and likely causes

| Historical defect | Evidence-supported issue | Corrective direction |
|---|---|---|
| DEF-001 | Callback warnings on widget lifecycle | Clean up scheduled callbacks |
| DEF-002 | Insufficient hashing work factor | Enforce stronger PBKDF2 policy |
| DEF-003 | CLI plaintext password flag | Use secure secret input |
| DEF-004 | Missing last-Admin protection | Validate account role transitions |
| DEF-005 | Login window not maximized | Handle startup window state |
| DEF-006 | Sign Out left protected window | Correct event-loop/session lifecycle |

## 4. Five Whys example - Sign Out

1. **Why** did the user remain on the protected main screen? The sign-out transition did not complete properly.
2. **Why** might the transition fail? Window close and next Login construction were not coordinated.
3. **Why** is coordination required? Tkinter event loops and window destruction must follow a controlled lifecycle.
4. **Why** was the defect found? Live UI and callback checks exposed the flow problem.
5. **Why** did the correction help? Session termination and window transition were handled in the same controlled workflow.

The exact root cause should always be tied to evidence; the numbered questions are a teaching explanation, not an unrecorded diagnostic trace.

## 5. How this supports Q01

Fix the most serious potential causes in the service and UI lifecycle, not merely with a warning label. Validate corrections through tests and keep an audit trail for important changes.
