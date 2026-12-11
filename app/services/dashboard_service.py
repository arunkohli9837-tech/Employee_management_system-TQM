"""
Dashboard Service for Employee Management System.

Implements Module 1:
- Real-time aggregated statistics from genuine SQLite tables
- Role-based visibility differentiation:
  * Admin / HR Manager: Organizational metrics (headcount, today's attendance, pending leaves, active tasks, payroll summary)
  * Employee: Personal summary (today's clock status, assigned tasks, pending leaves, review score)
- Clean empty-state data structures when zero records exist
"""

from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional, Union
import sqlite3

from app.database.connection import get_connection
from app.services.rbac import PermissionDeniedError
from app.services.session import UserSession


def get_dashboard_metrics(
    actor_session: Optional[UserSession],
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Retrieve real dashboard statistics tailored to the caller's role.
    """
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required to access Dashboard metrics.")

    today_str = date.today().isoformat()
    current_month = date.today().month
    current_year = date.today().year

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()

        if actor_session.role in ("Admin", "HR Manager"):
            cursor.execute("SELECT COUNT(*) AS total FROM employees;")
            total_employees = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS active FROM employees WHERE employment_status = 'Active';")
            active_employees = cursor.fetchone()["active"]

            cursor.execute("SELECT COUNT(*) AS total FROM departments;")
            total_departments = cursor.fetchone()["total"]

            cursor.execute(
                """
                SELECT 
                    COUNT(CASE WHEN status IN ('Present', 'Half Day') THEN 1 END) AS present_count,
                    COUNT(CASE WHEN status = 'On Leave' THEN 1 END) AS leave_count,
                    COUNT(CASE WHEN status = 'Absent' THEN 1 END) AS recorded_absent
                FROM attendance
                WHERE date = ?;
                """,
                (today_str,),
            )
            att_row = cursor.fetchone()
            present_today = att_row["present_count"] or 0
            on_leave_today = att_row["leave_count"] or 0
            absent_today = att_row["recorded_absent"] or 0
            unrecorded_today = max(0, active_employees - (present_today + on_leave_today + absent_today))

            cursor.execute("SELECT COUNT(*) AS cnt FROM leaves WHERE status = 'Pending';")
            pending_leaves = cursor.fetchone()["cnt"]

            cursor.execute("SELECT COUNT(*) AS cnt FROM tasks WHERE status IN ('Pending', 'In Progress');")
            active_tasks = cursor.fetchone()["cnt"]

            # Payroll processed current month — Disbursed MUST sum Paid records ONLY!
            cursor.execute(
                """
                SELECT
                    COUNT(*) AS cnt,
                    COALESCE(SUM(CASE WHEN payment_status = 'Paid' THEN net_salary ELSE 0 END), 0.0) AS paid_net
                FROM payroll
                WHERE month = ? AND year = ?;
                """,
                (current_month, current_year),
            )
            pay_row = cursor.fetchone()
            payroll_processed_count = pay_row["cnt"] or 0
            payroll_disbursed_net = pay_row["paid_net"] or 0.0

            # Additional HR / Organizational operational counters (SQLite-backed)
            cursor.execute("SELECT COUNT(*) AS cnt FROM attendance_correction_requests WHERE status = 'Pending';")
            pending_correction_requests = cursor.fetchone()["cnt"]

            cursor.execute("SELECT COUNT(*) AS cnt FROM performance_reviews WHERE status = 'Draft';")
            pending_draft_reviews = cursor.fetchone()["cnt"]

            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM tasks
                WHERE status IN ('Pending', 'In Progress')
                  AND due_date IS NOT NULL
                  AND due_date != ''
                  AND due_date < ?;
                """,
                (today_str,),
            )
            overdue_tasks = cursor.fetchone()["cnt"]

            cursor.execute("SELECT COUNT(*) AS cnt FROM task_deadline_requests WHERE status = 'Pending';")
            pending_deadline_requests = cursor.fetchone()["cnt"]

            cursor.close()

            return {
                "view_type": "ORGANIZATIONAL",
                "role": actor_session.role,
                "total_employees": total_employees,
                "active_employees": active_employees,
                "total_departments": total_departments,
                "present_today": present_today,
                "absent_today": unrecorded_today + absent_today,
                "on_leave_today": on_leave_today,
                "pending_leaves": pending_leaves,
                "active_tasks": active_tasks,
                "payroll_processed_count": payroll_processed_count,
                "payroll_disbursed_net": float(payroll_disbursed_net),
                "pending_correction_requests": pending_correction_requests,
                "pending_draft_reviews": pending_draft_reviews,
                "overdue_tasks": overdue_tasks,
                "pending_deadline_requests": pending_deadline_requests,
            }

        emp_id = actor_session.employee_id
        if not emp_id:
            cursor.close()
            return {
                "view_type": "PERSONAL",
                "role": "Employee",
                "has_profile": False,
                "message": "User account is not linked to an employee profile.",
            }

        cursor.execute(
            """
            SELECT e.employee_code, e.full_name, e.date_of_joining, e.employment_status,
                   d.name AS department_name, des.name AS designation_name
            FROM employees e
            JOIN designations des ON e.designation_id = des.id
            JOIN departments d ON des.department_id = d.id
            WHERE e.id = ?;
            """,
            (emp_id,),
        )
        emp_row = cursor.fetchone()

        cursor.execute(
            "SELECT check_in, check_out, status FROM attendance WHERE employee_id = ? AND date = ?;",
            (emp_id, today_str),
        )
        att_row = cursor.fetchone()
        clock_status = "Not Clocked In"
        check_in_time = None
        check_out_time = None
        if att_row:
            check_in_time = att_row["check_in"]
            check_out_time = att_row["check_out"]
            if check_out_time:
                clock_status = f"Checked Out at {check_out_time}"
            elif check_in_time:
                clock_status = f"Checked In at {check_in_time}"
            else:
                clock_status = att_row["status"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM leaves WHERE employee_id = ? AND status = 'Pending';", (emp_id,))
        own_pending_leaves = cursor.fetchone()["cnt"]

        # Own Assigned Active Tasks & Earliest Deadline
        cursor.execute("SELECT COUNT(*) AS cnt FROM tasks WHERE assigned_to = ? AND status IN ('Pending', 'In Progress');", (emp_id,))
        own_active_tasks = cursor.fetchone()["cnt"]

        cursor.execute(
            """
            SELECT due_date FROM tasks
            WHERE assigned_to = ? AND status IN ('Pending', 'In Progress')
              AND due_date IS NOT NULL AND due_date != ''
            ORDER BY due_date ASC LIMIT 1;
            """,
            (emp_id,),
        )
        next_dl_row = cursor.fetchone()
        next_task_due_date = next_dl_row["due_date"] if next_dl_row else None

        # Own Available Leave Balance (standard annual paid quotas: Casual, Sick, Earned)
        from app.services.leave_service import DEFAULT_ANNUAL_ENTITLEMENTS
        cursor.execute(
            """
            SELECT leave_type, COALESCE(SUM(days), 0) AS used_days
            FROM leaves
            WHERE employee_id = ?
              AND status = 'Approved'
              AND strftime('%Y', start_date) = ?
            GROUP BY leave_type;
            """,
            (emp_id, str(current_year)),
        )
        used_map = {r["leave_type"]: int(r["used_days"] or 0) for r in cursor.fetchall()}
        available_leave_days = sum(
            max(0, DEFAULT_ANNUAL_ENTITLEMENTS.get(lt, 0) - used_map.get(lt, 0))
            for lt in ("Casual Leave", "Sick Leave", "Earned Leave")
        )

        # Latest Performance Review Score (Finalized ONLY)
        cursor.execute(
            "SELECT overall_score, review_period FROM performance_reviews WHERE employee_id = ? AND status = 'Finalized' ORDER BY id DESC LIMIT 1;",
            (emp_id,),
        )
        perf_row = cursor.fetchone()
        latest_score = perf_row["overall_score"] if perf_row else None
        latest_period = perf_row["review_period"] if perf_row else None

        # Latest Paid Payslip Availability (Paid ONLY — Pending slips never exposed)
        cursor.execute(
            """
            SELECT id, month, year, net_salary FROM payroll
            WHERE employee_id = ? AND payment_status = 'Paid'
            ORDER BY year DESC, month DESC, id DESC LIMIT 1;
            """,
            (emp_id,),
        )
        paid_row = cursor.fetchone()
        latest_paid_slip_id = paid_row["id"] if paid_row else None
        latest_paid_period = f"{paid_row['month']:02d}/{paid_row['year']}" if paid_row else None
        latest_paid_net = float(paid_row["net_salary"]) if paid_row else None

        cursor.close()

        return {
            "view_type": "PERSONAL",
            "role": "Employee",
            "has_profile": True,
            "employee_id": emp_id,
            "employee_code": emp_row["employee_code"] if emp_row else "N/A",
            "full_name": emp_row["full_name"] if emp_row else "N/A",
            "department_name": emp_row["department_name"] if emp_row else "N/A",
            "designation_name": emp_row["designation_name"] if emp_row else "N/A",
            "clock_status": clock_status,
            "check_in_time": check_in_time,
            "check_out_time": check_out_time,
            "own_pending_leaves": own_pending_leaves,
            "available_leave_days": available_leave_days,
            "own_active_tasks": own_active_tasks,
            "next_task_due_date": next_task_due_date,
            "latest_score": latest_score,
            "latest_period": latest_period,
            "latest_paid_slip_id": latest_paid_slip_id,
            "latest_paid_period": latest_paid_period,
            "latest_paid_net": latest_paid_net,
        }
    finally:
        conn.close()
