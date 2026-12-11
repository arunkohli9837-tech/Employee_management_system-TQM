"""
Reports & Analytics Page for Employee Management System.

Implements Module 9:
- 7 comprehensive operational reports
- Dynamic tabular presentation with CSV export functionality
- Matplotlib distribution chart generation
- Role-based privacy (Admin & HR Manager access; Employees blocked)
"""

from pathlib import Path
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import filedialog, messagebox

from app.core import config
from app.core.currency import format_inr
from app.services.rbac import PERM_REPORT_VIEW_ALL, has_permission
from app.services.report_service import (
    export_report_to_csv,
    generate_department_distribution_chart,
    get_attendance_summary_report,
    get_department_distribution_report,
    get_employee_summary_report,
    get_leave_summary_report,
    get_payroll_summary_report,
    get_performance_summary_report,
    get_task_completion_report,
)
from app.services.session import SessionManager, UserSession


class ReportsPage(ctk.CTkFrame):
    """View rendering operational analytics, reports, and CSV exports."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_view = has_permission(self.session, PERM_REPORT_VIEW_ALL)

        self.current_headers: List[str] = []
        self.current_rows: List[List[Any]] = []

        self._setup_layout()
        if self.can_view:
            self.load_report("Employee Summary")

    def _setup_layout(self) -> None:
        """Initialize frame layout."""
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Reports & Analytics",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Aggregate workforce statistics, evaluate performance trends, and export verified audit reports.",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        if not self.can_view:
            unauth_box = ctk.CTkFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
            unauth_box.grid(row=1, column=0, rowspan=2, sticky="nsew", padx=16, pady=(0, 16))
            ctk.CTkLabel(
                unauth_box,
                text="Access Restricted: Organizational analytics and report summaries\n"
                     "are restricted to Administrator and Human Resources Manager roles.",
                font=ctk.CTkFont(size=13),
                text_color=("gray40", "gray60"),
            ).pack(expand=True, pady=60)
            return

        ctrl_bar = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        report_options = [
            "Employee Summary",
            "Department Distribution",
            "Attendance Summary",
            "Leave Summary",
            "Payroll Summary",
            "Performance Summary",
            "Task Completion Summary",
        ]
        self.report_selector = ctk.CTkOptionMenu(
            ctrl_bar, values=report_options, width=220, command=self.load_report
        )
        self.report_selector.pack(side="left", padx=(0, 8))

        ctk.CTkButton(ctrl_bar, text="⟳ Refresh", width=80, command=lambda: self.load_report(self.report_selector.get())).pack(side="left", padx=(0, 8))

        export_btn = ctk.CTkButton(
            ctrl_bar, text="⬇ Export CSV", fg_color="#198754", hover_color="#157347", width=110, command=self._export_csv
        )
        export_btn.pack(side="right", padx=(8, 0))

        chart_btn = ctk.CTkButton(
            ctrl_bar, text="📊 Save Chart", fg_color="#0d6efd", hover_color="#0b5ed7", width=100, command=self._save_chart
        )
        chart_btn.pack(side="right")

        self.display_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.display_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def load_report(self, report_name: str) -> None:
        """Fetch and render selected report."""
        for w in self.display_scroll.winfo_children():
            w.destroy()

        if report_name == "Employee Summary":
            self._render_employee_summary()
        elif report_name == "Department Distribution":
            self._render_department_distribution()
        elif report_name == "Attendance Summary":
            self._render_attendance_summary()
        elif report_name == "Leave Summary":
            self._render_leave_summary()
        elif report_name == "Payroll Summary":
            self._render_payroll_summary()
        elif report_name == "Performance Summary":
            self._render_performance_summary()
        elif report_name == "Task Completion Summary":
            self._render_task_summary()

    def _render_employee_summary(self) -> None:
        data = get_employee_summary_report(self.session)
        self.current_headers = ["Metric", "Value"]
        self.current_rows = [
            ["Total Registered Employees", data["total_employees"]],
            ["Active Employees", data["active_employees"]],
            ["Inactive Employees", data["inactive_employees"]],
            ["Monthly Salary Commitment", format_inr(data["active_payroll_liability"])],
            ["Average Base Salary", format_inr(data["average_salary"])],
            ["Minimum Base Salary", format_inr(data["min_salary"])],
            ["Maximum Base Salary", format_inr(data["max_salary"])],
        ]
        self._render_key_value_table("Workforce Summary & Compensation Metrics", self.current_rows)

    def _render_department_distribution(self) -> None:
        data = get_department_distribution_report(self.session)
        self.current_headers = ["Dept ID", "Dept Code", "Department Name", "Total Staff", "Active Staff", "Total Salary (₹)"]
        self.current_rows = [
            [
                d["department_id"],
                d.get("department_code") or "UNASSIGNED",
                d["department_name"],
                d["employee_count"],
                d["active_count"],
                format_inr(d["total_salary"]),
            ]
            for d in data
        ]
        self._render_grid_table("Department Allocation & Budget Breakdown", self.current_headers, self.current_rows)

    def _render_attendance_summary(self) -> None:
        data = get_attendance_summary_report(self.session)
        self.current_headers = ["Attendance Metric", "Total Records"]
        self.current_rows = [
            ["Total Recorded Attendance", data["total_attendance_records"]],
            ["Present Days", data["present_count"]],
            ["Half Day Records", data["half_day_count"]],
            ["On Leave Records", data["on_leave_count"]],
            ["Absent Days", data["absent_count"]],
            ["Effective Attendance Rate", f"{data['effective_attendance_rate']}%"],
        ]
        self._render_key_value_table("Organizational Attendance Metrics", self.current_rows)

    def _render_leave_summary(self) -> None:
        data = get_leave_summary_report(self.session)
        self.current_headers = ["Metric / Leave Type", "Applications", "Total Days"]
        self.current_rows = [
            ["Total Requests", data["total_requests"], data["total_days_requested"]],
            ["Approved", data["approved"], "-"],
            ["Pending", data["pending"], "-"],
            ["Rejected", data["rejected"], "-"],
            ["Cancelled", data["cancelled"], "-"],
        ]
        for t in data["by_type"]:
            self.current_rows.append([f"Type: {t.get('leave_type_label', t['leave_type'])}", t["count"], t["days"]])
        self._render_grid_table("Leave Applications & Balance Utilization", self.current_headers, self.current_rows)

    def _render_payroll_summary(self) -> None:
        data = get_payroll_summary_report(self.session)
        self.current_headers = ["Financial Metric", "Amount (₹)"]
        self.current_rows = [
            ["Total Slips Processed", data["total_slips_processed"]],
            ["Total Base Salary", format_inr(data["total_basic"])],
            ["Total Allowances Paid", format_inr(data["total_allowances"])],
            ["Total Deductions Withheld", format_inr(data["total_deductions"])],
            ["Gross Payroll Cost", format_inr(data["total_gross"])],
            ["Net Disbursed Amount", format_inr(data["total_net"])],
        ]
        self._render_key_value_table("Cumulative Payroll Disbursement Summary", self.current_rows)

    def _render_performance_summary(self) -> None:
        data = get_performance_summary_report(self.session)
        punct_avg = (
            f"{data['average_punctuality_rating']:.2f} / 5.0"
            if data.get("average_punctuality_rating") is not None
            else "N/A (Legacy 3-criteria)"
        )
        self.current_headers = ["Evaluation Metric", "Average Score (1-5)"]
        self.current_rows = [
            ["Total Finalized / Draft Reviews", data["total_reviews"]],
            ["Composite Overall Score", f"{data['average_overall_score']:.2f} / 5.0"],
            ["Technical Competency", f"{data['average_technical_rating']:.2f} / 5.0"],
            ["Quality & Reliability", f"{data['average_quality_rating']:.2f} / 5.0"],
            ["Communication & Teamwork", f"{data['average_communication_rating']:.2f} / 5.0"],
            ["Punctuality & Timeliness", punct_avg],
        ]
        self._render_key_value_table("Appraisal & Competency Performance Summary", self.current_rows)

    def _render_task_summary(self) -> None:
        data = get_task_completion_report(self.session)
        self.current_headers = ["Task Parameter", "Count"]
        self.current_rows = [
            ["Total Tasks Created", data["total_tasks"]],
            ["Completed Tasks", data["completed"]],
            ["In Progress Tasks", data["in_progress"]],
            ["Pending Tasks", data["pending"]],
            ["Cancelled Tasks", data["cancelled"]],
            ["Overall Completion Rate", f"{data['completion_rate']}%"],
        ]
        for p, count in data["by_priority"].items():
            self.current_rows.append([f"Priority: {p}", count])
        self._render_key_value_table("Operational Task Completion Progress", self.current_rows)

    def _render_key_value_table(self, title: str, rows: List[List[Any]]) -> None:
        """Render two-column key-value report table."""
        ctk.CTkLabel(
            self.display_scroll, text=title, font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
        ).pack(fill="x", padx=12, pady=(8, 12))

        table_box = ctk.CTkFrame(self.display_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        table_box.pack(fill="x", padx=8, pady=4)

        for idx, row in enumerate(rows):
            r_frame = ctk.CTkFrame(table_box, fg_color="transparent")
            r_frame.pack(fill="x", padx=12, pady=6)
            r_frame.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(r_frame, text=str(row[0]), font=ctk.CTkFont(size=12), anchor="w").grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(r_frame, text=str(row[1]), font=ctk.CTkFont(size=12, weight="bold"), anchor="e").grid(row=0, column=1, sticky="e")

    def _render_grid_table(self, title: str, headers: List[str], rows: List[List[Any]]) -> None:
        """Render multi-column grid table."""
        ctk.CTkLabel(
            self.display_scroll, text=title, font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
        ).pack(fill="x", padx=12, pady=(8, 12))

        table_box = ctk.CTkFrame(self.display_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        table_box.pack(fill="x", padx=8, pady=4)

        head_frame = ctk.CTkFrame(table_box, fg_color=("gray80", "gray25"), corner_radius=4)
        head_frame.pack(fill="x", padx=6, pady=(6, 4))
        for col_idx, h in enumerate(headers):
            head_frame.grid_columnconfigure(col_idx, weight=1)
            ctk.CTkLabel(head_frame, text=h, font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=col_idx, padx=6, pady=4)

        if not rows:
            ctk.CTkLabel(table_box, text="No data records available.", text_color=("gray40", "gray60")).pack(pady=20)
            return

        for row in rows:
            r_frame = ctk.CTkFrame(table_box, fg_color="transparent")
            r_frame.pack(fill="x", padx=6, pady=2)
            for col_idx, val in enumerate(row):
                r_frame.grid_columnconfigure(col_idx, weight=1)
                ctk.CTkLabel(r_frame, text=str(val), font=ctk.CTkFont(size=11)).grid(row=0, column=col_idx, padx=6, pady=2)

    def _export_csv(self) -> None:
        """Export current report to CSV file."""
        if not self.current_headers or not self.current_rows:
            messagebox.showinfo("Export Notice", "No active report data to export.")
            return

        out_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile=f"report_{self.report_selector.get().lower().replace(' ', '_')}.csv",
        )
        if out_path:
            try:
                export_report_to_csv(self.current_headers, self.current_rows, out_path)
                messagebox.showinfo("Export Successful", f"Saved report to:\n{out_path}")
            except Exception as exc:
                messagebox.showerror("Export Error", str(exc))

    def _save_chart(self) -> None:
        """Generate and save Matplotlib chart image."""
        try:
            chart_path = generate_department_distribution_chart(self.session)
            if chart_path:
                messagebox.showinfo("Chart Generated", f"Chart image generated successfully at:\n{chart_path}")
            else:
                messagebox.showwarning("Chart Notice", "Insufficient department/workforce data to plot chart.")
        except Exception as exc:
            messagebox.showerror("Chart Error", str(exc))
