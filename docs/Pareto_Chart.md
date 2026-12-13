# Pareto Analysis - Prioritizing Observed Defects

**Project:** Employee Management System (EMS)  
**Subject:** BBAT104 - Fundamentals of Total Quality Management  
**Session:** 2026-27  
**Quality goal:** Q01 - Improve Reliability  
**Application:** Windows desktop | Python 3.13 | CustomTkinter | SQLite3

## 1. Meaning

A Pareto chart sorts problem categories from highest to lowest so we can decide where corrective attention should go first. The 80/20 rule is a helpful principle, **not** a result that must always be forced into a dataset.

## 2. Source of data

The source is the six distinct documented defects in `DEFECT_LOG.md`, counted in `Checksheet.md`.

| Rank | Defect group | Count | Share | Cumulative share |
|---:|---|---:|---:|---:|
| 1 | Authentication and security | 3 | 50.0% | 50.0% |
| 2 | Window opening and logout | 2 | 33.3% | 83.3% |
| 3 | GUI callback cleanup | 1 | 16.7% | 100.0% |
| | **Total** | **6** | **100%** | |

## 3. Pareto chart

![Pareto chart based on six documented distinct defects](charts/pareto_chart.png)

## 4. Interpretation in simple words

- The most common **category of distinct documented defects** is Authentication and Security: 3 out of 6.
- Authentication/Security and Window/Lifecycle together account for 5 out of 6 documented issues (83.3%).
- Therefore those categories were sensible priorities for testing and correction.

This is a small preliminary historical sample. It cannot prove that future failures will have the same distribution, and it is **not** an empirical 80/20 productivity improvement claim.

## 5. Link to actions

| Top issue group | Relevant correction |
|---|---|
| Security | Strong password hashing, safer CLI, prevent last Admin lockout |
| Window lifecycle | Maximized Login and reliable Sign Out |
| GUI callbacks | Cancel stale Tkinter callbacks |

For expected risks that have not happened, use the FMEA rather than adding them as fictitious Pareto events.
