# Checksheet - Documented Defect Tally

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. What is a checksheet?

A checksheet is a simple counting tool. Here it counts the **six distinct defects** already supported by the project's historical defect register.

## 2. Our actual documented sample

| Category | Defect IDs | Tally | Count | Percentage |
|---|---|---|---:|---:|
| Authentication and security | DEF-002, DEF-003, DEF-004 | `|||` | 3 | 50.0% |
| Window opening and logout | DEF-005, DEF-006 | `||` | 2 | 33.3% |
| GUI callback cleanup | DEF-001 | `|` | 1 | 16.7% |
| **Total** | Six distinct IDs | `||||||` | **6** | **100%** |

## 3. How we counted

1. Read each unique issue from `DEFECT_LOG.md`.
2. Give it one main category.
3. Add one tally mark per distinct issue.
4. Divide each category count by six and multiply by 100.

For example, Security has `3 / 6 x 100 = 50.0%`.

## 4. Limitation

This is **not** a daily frequency log or a measurement of every time a bug occurred. Such raw data was not collected systematically. The same 3, 2, 1 counts are reused in the Pareto Chart so the TQM documents agree.

## 5. Review 4 use

Show this checksheet before the Pareto Chart. Explain that it is the evidence table from which the chart was produced.
