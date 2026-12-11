"""
Reports & Analytics Service for Employee Management System.

Implements Module 9:
- 7 comprehensive operational reports powered by real SQLite queries:
  1. Employee Summary
  2. Department Distribution
  3. Attendance Summary (with date range filtering)
  4. Leave Summary
  5. Payroll Summary
  6. Performance Review Summary
  7. Task Completion Summary
- Tabular data export to standard CSV format
- Matplotlib chart generation with honest empty-state handling
- Role-based access control (Admin & HR Manager access; Employees denied)
"""

import csv
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import sqlite3

from app.database.connection import get_connection
from app.services.audit_service import log_audit_event
from app.services.leave_service import format_leave_type_label
from app.services.rbac import PERM_REPORT_VIEW_ALL, PermissionDeniedError, enforce_permission
from app.services.session import UserSession


def get_employee_summary_report(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 1: Overall employee workforce metrics and salary statistics."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS total FROM employees;")
        total_emp = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM employees WHERE employment_status = 'Active';")
        active_emp = cursor.fetchone()["cnt"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM employees WHERE employment_status = 'Inactive';")
        inactive_emp = cursor.fetchone()["cnt"]

        cursor.execute(
            """
            SELECT 
                SUM(basic_salary) AS total_salary_cost,
                AVG(basic_salary) AS avg_salary,
                MIN(basic_salary) AS min_salary,
                MAX(basic_salary) AS max_salary
            FROM employees 
            WHERE employment_status = 'Active';
            """
        )
        sal_row = cursor.fetchone()
        cursor.close()

        return {
            "total_employees": total_emp,
            "active_employees": active_emp,
            "inactive_employees": inactive_emp,
            "active_payroll_liability": float(sal_row["total_salary_cost"] or 0.0),
            "average_salary": round(float(sal_row["avg_salary"] or 0.0), 2),
            "min_salary": float(sal_row["min_salary"] or 0.0),
            "max_salary": float(sal_row["max_salary"] or 0.0),
        }
    finally:
        conn.close()


def get_department_distribution_report(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """Report 2: Headcount and salary commitments grouped by department."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 
                d.id AS department_id,
                d.department_code AS department_code,
                d.name AS department_name,
                COUNT(e.id) AS employee_count,
                COUNT(CASE WHEN e.employment_status = 'Active' THEN 1 END) AS active_count,
                COALESCE(SUM(CASE WHEN e.employment_status = 'Active' THEN e.basic_salary ELSE 0 END), 0.0) AS total_salary
            FROM departments d
            LEFT JOIN designations des ON d.id = des.department_id
            LEFT JOIN employees e ON des.id = e.designation_id
            GROUP BY d.id
            ORDER BY employee_count DESC, d.name ASC;
            """
        )
        rows = cursor.fetchall()
        cursor.close()

        return [
            {
                "department_id": r["department_id"],
                "department_code": r["department_code"],
                "department_name": r["department_name"],
                "employee_count": r["employee_count"],
                "active_count": r["active_count"],
                "total_salary": float(r["total_salary"]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def get_attendance_summary_report(
    actor_session: Optional[UserSession],
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 3: Aggregated attendance statistics across an optional date window."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                COUNT(*) AS total_records,
                COUNT(CASE WHEN status = 'Present' THEN 1 END) AS present_count,
                COUNT(CASE WHEN status = 'Half Day' THEN 1 END) AS half_day_count,
                COUNT(CASE WHEN status = 'On Leave' THEN 1 END) AS on_leave_count,
                COUNT(CASE WHEN status = 'Absent' THEN 1 END) AS absent_count
            FROM attendance
            WHERE 1=1
        """
        params: List[Any] = []
        if date_from:
            query += " AND date >= ?"
            params.append(date_from.strip())
        if date_to:
            query += " AND date <= ?"
            params.append(date_to.strip())

        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        cursor.close()

        total = row["total_records"] or 0
        present = row["present_count"] or 0
        half = row["half_day_count"] or 0
        rate = round(((present + (half * 0.5)) / total * 100), 1) if total > 0 else 0.0

        return {
            "total_attendance_records": total,
            "present_count": present,
            "half_day_count": half,
            "on_leave_count": row["on_leave_count"] or 0,
            "absent_count": row["absent_count"] or 0,
            "effective_attendance_rate": rate,
            "date_from": date_from,
            "date_to": date_to,
        }
    finally:
        conn.close()


def get_leave_summary_report(
    actor_session: Optional[UserSession],
    year: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 4: Leave request counts, status breakdown, and type distribution."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                COUNT(*) AS total_requests,
                SUM(days) AS total_days_requested,
                COUNT(CASE WHEN status = 'Approved' THEN 1 END) AS approved_count,
                COUNT(CASE WHEN status = 'Pending' THEN 1 END) AS pending_count,
                COUNT(CASE WHEN status = 'Rejected' THEN 1 END) AS rejected_count,
                COUNT(CASE WHEN status = 'Cancelled' THEN 1 END) AS cancelled_count
            FROM leaves
            WHERE 1=1
        """
        params: List[Any] = []
        if year:
            query += " AND strftime('%Y', start_date) = ?"
            params.append(str(year))

        cursor.execute(query, tuple(params))
        totals = cursor.fetchone()

        type_query = "SELECT leave_type, COUNT(*) AS count, SUM(days) AS total_days FROM leaves WHERE 1=1"
        if year:
            type_query += " AND strftime('%Y', start_date) = ?"
        type_query += " GROUP BY leave_type ORDER BY count DESC"
        cursor.execute(type_query, tuple(params))
        type_rows = cursor.fetchall()
        cursor.close()

        type_breakdown = [
            {
                "leave_type": r["leave_type"],
                "leave_type_label": format_leave_type_label(r["leave_type"]),
                "count": r["count"],
                "days": r["total_days"] or 0,
            }
            for r in type_rows
        ]

        return {
            "total_requests": totals["total_requests"] or 0,
            "total_days_requested": totals["total_days_requested"] or 0,
            "approved": totals["approved_count"] or 0,
            "pending": totals["pending_count"] or 0,
            "rejected": totals["rejected_count"] or 0,
            "cancelled": totals["cancelled_count"] or 0,
            "by_type": type_breakdown,
        }
    finally:
        conn.close()


def get_payroll_summary_report(
    actor_session: Optional[UserSession],
    year: Optional[int] = None,
    month: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 5: Aggregated salary expenditure and deduction totals."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                COUNT(*) AS total_slips,
                COALESCE(SUM(basic_salary), 0.0) AS total_basic,
                COALESCE(SUM(allowances), 0.0) AS total_allowances,
                COALESCE(SUM(deductions), 0.0) AS total_deductions,
                COALESCE(SUM(gross_salary), 0.0) AS total_gross,
                COALESCE(SUM(net_salary), 0.0) AS total_net
            FROM payroll
            WHERE 1=1
        """
        params: List[Any] = []
        if year:
            query += " AND year = ?"
            params.append(year)
        if month:
            query += " AND month = ?"
            params.append(month)

        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        cursor.close()

        return {
            "total_slips_processed": row["total_slips"] or 0,
            "total_basic": float(row["total_basic"]),
            "total_allowances": float(row["total_allowances"]),
            "total_deductions": float(row["total_deductions"]),
            "total_gross": float(row["total_gross"]),
            "total_net": float(row["total_net"]),
        }
    finally:
        conn.close()


def get_performance_summary_report(
    actor_session: Optional[UserSession],
    review_period: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 6: Assessment rating distribution and overall performance score average."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                COUNT(*) AS total_reviews,
                AVG(overall_score) AS average_score,
                AVG(technical_rating) AS avg_technical,
                AVG(quality_rating) AS avg_quality,
                AVG(communication_rating) AS avg_communication,
                AVG(punctuality_rating) AS avg_punctuality
            FROM performance_reviews
            WHERE 1=1
        """
        params: List[Any] = []
        if review_period and review_period.strip():
            query += " AND review_period = ?"
            params.append(review_period.strip())

        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        cursor.close()

        total = row["total_reviews"] or 0
        avg_score = round(float(row["average_score"] or 0.0), 2)
        avg_tech = round(float(row["avg_technical"] or 0.0), 2)
        avg_qual = round(float(row["avg_quality"] or 0.0), 2)
        avg_comm = round(float(row["avg_communication"] or 0.0), 2)
        avg_punct = round(float(row["avg_punctuality"] or 0.0), 2) if row["avg_punctuality"] is not None else None

        return {
            "total_reviews": total,
            "average_overall_score": avg_score,
            "average_technical_rating": avg_tech,
            "average_quality_rating": avg_qual,
            "average_communication_rating": avg_comm,
            "average_punctuality_rating": avg_punct,
        }
    finally:
        conn.close()


def get_task_completion_report(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Report 7: Task status counts and completion percentage."""
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 
                COUNT(*) AS total_tasks,
                COUNT(CASE WHEN status = 'Completed' THEN 1 END) AS completed_count,
                COUNT(CASE WHEN status = 'In Progress' THEN 1 END) AS in_progress_count,
                COUNT(CASE WHEN status = 'Pending' THEN 1 END) AS pending_count,
                COUNT(CASE WHEN status = 'Cancelled' THEN 1 END) AS cancelled_count
            FROM tasks;
            """
        )
        row = cursor.fetchone()

        cursor.execute("SELECT priority, COUNT(*) AS count FROM tasks GROUP BY priority;")
        prio_rows = cursor.fetchall()
        cursor.close()

        total = row["total_tasks"] or 0
        completed = row["completed_count"] or 0
        rate = round((completed / total * 100), 1) if total > 0 else 0.0

        return {
            "total_tasks": total,
            "completed": completed,
            "in_progress": row["in_progress_count"] or 0,
            "pending": row["pending_count"] or 0,
            "cancelled": row["cancelled_count"] or 0,
            "completion_rate": rate,
            "by_priority": {r["priority"]: r["count"] for r in prio_rows},
        }
    finally:
        conn.close()


def export_report_to_csv(
    headers: List[str],
    rows: List[List[Any]],
    output_path: Union[str, Path],
    actor_session: Optional[UserSession] = None,
    report_name: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
    excel_bom: bool = False,
) -> str:
    """Export tabular dataset into CSV file (UTF-8, optional Excel BOM) with audit logging when actor_session is given."""
    path_obj = Path(output_path)
    enc = "utf-8-sig" if excel_bom else "utf-8"
    label = report_name or path_obj.stem
    try:
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        with open(path_obj, "w", newline="", encoding=enc) as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)

        if actor_session is not None:
            log_audit_event(
                actor_session,
                action="REPORT_EXPORTED",
                entity_type="REPORT",
                record_id=label,
                details=f"Exported CSV report '{label}' ({len(rows)} row(s)) to '{path_obj.name}'",
                outcome="SUCCESS",
                db_path=db_path,
            )
        return str(path_obj)
    except Exception as exc:
        if actor_session is not None:
            log_audit_event(
                actor_session,
                action="REPORT_EXPORT_FAILED",
                entity_type="REPORT",
                record_id=label,
                details=f"CSV export failed for '{label}': {exc}",
                outcome="FAILURE",
                db_path=db_path,
            )
        raise


def generate_department_distribution_chart(
    actor_session: Optional[UserSession],
    save_path: Optional[Union[str, Path]] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[str]:
    """
    Generate department distribution bar chart using Matplotlib.
    Returns path to saved image, or None if no departments exist.
    """
    enforce_permission(actor_session, PERM_REPORT_VIEW_ALL)

    data = get_department_distribution_report(actor_session, db_path=db_path)
    if not data or all(d["employee_count"] == 0 for d in data):
        return None  # Honest empty state: no data available

    try:
        import matplotlib
        matplotlib.use("Agg")  # Non-interactive headless backend
        import matplotlib.pyplot as plt

        dept_names = [d["department_name"] for d in data]
        counts = [d["employee_count"] for d in data]

        fig, ax = plt.subplots(figsize=(8, 4.5))
        bars = ax.bar(dept_names, counts, color="#1f77b4", edgecolor="#0f4c81")
        ax.set_ylabel("Employee Count", fontsize=11)
        ax.set_title("Employee Distribution by Department", fontsize=13, fontweight="bold")
        ax.grid(axis="y", linestyle="--", alpha=0.7)
        plt.xticks(rotation=25, ha="right")

        for bar in bars:
            height = bar.get_height()
            ax.annotate(
                f"{height}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontweight="bold",
            )

        plt.tight_layout()

        target = Path(save_path) if save_path else Path("docs") / "charts" / "dept_distribution.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(target, dpi=120)
        plt.close(fig)
        return str(target)
    except Exception:
        return None
