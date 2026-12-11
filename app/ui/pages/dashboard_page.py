"""
Dashboard & Operational Analytics Page for Employee Management System.

Consolidates Module 1 (Dashboard) and Module 9 (Reports & Analytics):
- All KPI category cards arranged in one single horizontal line (1..8 for Admin/HR)
- Embedded live Matplotlib analytics charts directly beneath the KPI strip
- Floating overlay dropdown controls over the chart panel for Graph Selection,
  dynamic context filtering, and CSV report export
- Strict RBAC preservation (Employee views personal metrics only)
"""

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional
import customtkinter as ctk
from tkinter import filedialog, messagebox

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Segoe UI", "Nirmala UI", "Arial", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

from app.core import config
from app.core.currency import format_inr
from app.services.attendance_service import check_in, check_out, compute_elapsed_hms
from app.services.dashboard_service import get_dashboard_metrics
from app.services.notification_service import get_unread_count
from app.services.rbac import PERM_REPORT_VIEW_ALL, has_permission
from app.services.task_service import list_tasks
from app.services.report_service import (
    export_report_to_csv,
    get_attendance_summary_report,
    get_department_distribution_report,
    get_employee_summary_report,
    get_leave_summary_report,
    get_payroll_summary_report,
    get_performance_summary_report,
    get_task_completion_report,
)
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import FilterOverlayPopover
from app.ui.components.scroll_utils import ScrollManager
from app.ui.components.window_utils import atomic_redraw_scope


GRAPH_OPTIONS: List[str] = [
    "Department Distribution",
    "Attendance Breakdown",
    "Leave Summary",
    "Payroll Overview",
    "Performance Ratings",
    "Task Completion",
]


class DashboardPage(ctk.CTkFrame):
    """Unified Dashboard displaying single-row KPI cards and interactive overlay-filtered graphs."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_view_reports = has_permission(self.session, PERM_REPORT_VIEW_ALL)

        self._current_fig: Optional[Figure] = None
        self._mpl_canvas: Optional[FigureCanvasTkAgg] = None
        self._mpl_widget = None
        self.current_headers: List[str] = []
        self.current_rows: List[List[Any]] = []
        self.kpi_cards: List[ctk.CTkFrame] = []
        self._dash_timer_after_id: Optional[str] = None
        self.bind("<Destroy>", lambda _e: self._cancel_dash_timer(), add="+")

        self._setup_layout()
        self.load_data()

    def _cancel_dash_timer(self) -> None:
        if self._dash_timer_after_id is not None:
            try:
                self.after_cancel(self._dash_timer_after_id)
            except Exception:
                pass
            self._dash_timer_after_id = None

    def _start_dash_timer(self, check_in_str: str) -> None:
        self._cancel_dash_timer()

        def _tick() -> None:
            self._dash_timer_after_id = None
            lbl = getattr(self, "dash_timer_label", None)
            if lbl is None or not self.winfo_exists() or not lbl.winfo_exists():
                return
            lbl.configure(text=f"Working Timer: {compute_elapsed_hms(check_in_str, None)}")
            self._dash_timer_after_id = self.after(1000, _tick)

        self._dash_timer_after_id = self.after(1000, _tick)

    def _setup_layout(self) -> None:
        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header_frame = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header_frame.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header_frame.grid_columnconfigure(0, weight=1)

        title_text = (
            "Dashboard & Operational Analytics"
            if self.can_view_reports
            else "Dashboard Overview"
        )
        ctk.CTkLabel(
            header_frame,
            text=title_text,
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle_text = (
            "Real-time single-row KPI strip, interactive analytics charts, and CSV exports"
            if self.can_view_reports
            else "Personal employment summary, daily attendance, and active assignments"
        )
        ctk.CTkLabel(
            header_frame,
            text=subtitle_text,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        btn_hdr = ctk.CTkFrame(header_frame, fg_color="transparent")
        btn_hdr.grid(row=0, column=1, rowspan=2, padx=16, pady=12, sticky="e")

        if self.session and self.session.role == config.ROLE_HR_MANAGER:
            for lbl, mod, tab in [
                ("Leave Approvals", "Attendance & Leave", "Leave Management"),
                ("Dept Directory", "Department & Designation", None),
                ("Change Password", None, None),
            ]:
                cmd = (
                    self._open_change_password_dialog
                    if mod is None
                    else (lambda m=mod, t=tab: self._nav_shortcut(m, t))
                )
                ctk.CTkButton(
                    btn_hdr,
                    text=lbl,
                    width=110,
                    height=30,
                    fg_color=("gray75", "gray26"),
                    hover_color=("gray65", "gray34"),
                    text_color=("black", "white"),
                    font=ctk.CTkFont(size=10, weight="bold"),
                    command=cmd,
                ).pack(side="left", padx=(0, 6))

        self.dash_notif_btn = ctk.CTkButton(
            btn_hdr,
            text="🔔",
            width=72,
            height=32,
            fg_color=("gray75", "gray26"),
            hover_color=("gray65", "gray34"),
            text_color=("black", "white"),
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._open_notifications_view,
        )
        self.dash_notif_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_hdr,
            text="⟳ Refresh",
            width=95,
            height=32,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.load_data,
        ).pack(side="left")

        self.kpi_row_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.kpi_row_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))

        self.lower_container = ctk.CTkFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.lower_container.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.lower_container.grid_rowconfigure(0, weight=1)
        self.lower_container.grid_columnconfigure(0, weight=1)

        if self.can_view_reports:
            self._build_analytics_panel()

    def _build_analytics_panel(self) -> None:
        """Build the embedded graph container with a floating overlay dropdown bar."""
        self.graph_host = ctk.CTkFrame(self.lower_container, fg_color=("gray92", "gray15"), corner_radius=8)
        self.graph_host.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        # Floating Overlay Bar (placed at top-right over the graph canvas)
        self.overlay_controls = ctk.CTkFrame(
            self.graph_host,
            fg_color=("gray84", "gray22"),
            corner_radius=8,
            border_width=1,
            border_color=("gray70", "gray35"),
        )

        ctk.CTkLabel(
            self.overlay_controls,
            text="Graph:",
            font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(side="left", padx=(10, 4), pady=6)

        self.graph_selector = ctk.CTkOptionMenu(
            self.overlay_controls,
            values=GRAPH_OPTIONS,
            width=185,
            height=28,
            command=self._on_graph_changed,
        )
        self.graph_selector.set(GRAPH_OPTIONS[0])
        self.graph_selector.pack(side="left", padx=(0, 8), pady=6)

        self._dash_filter_snapshot: Optional[str] = None

        def _count_graph_filters() -> int:
            opts = self._filter_options_for_graph(self.graph_selector.get())
            return 1 if opts and self.filter_selector.get() != opts[0] else 0

        def _snap_graph_filter() -> None:
            self._dash_filter_snapshot = self.filter_selector.get()

        def _restore_graph_filter() -> None:
            if self._dash_filter_snapshot and self._dash_filter_snapshot in self.filter_selector.cget("values"):
                self.filter_selector.set(self._dash_filter_snapshot)

        def _clear_graph_filter() -> None:
            opts = self._filter_options_for_graph(self.graph_selector.get())
            if opts:
                self.filter_selector.set(opts[0])
            self.render_active_graph()

        self.graph_filter_popover = FilterOverlayPopover(
            button_parent=self.overlay_controls,
            overlay_parent=self.graph_host,
            title="Filter Options",
            on_apply=self.render_active_graph,
            on_clear=_clear_graph_filter,
            count_active=_count_graph_filters,
            panel_width=270,
            button_width=92,
            on_open=_snap_graph_filter,
            on_cancel=_restore_graph_filter,
        )
        self.graph_filter_popover.button.pack(side="left", padx=(0, 8), pady=6)

        ctk.CTkLabel(
            self.graph_filter_popover.body,
            text="Graph Filter View",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 3))
        self.filter_selector = ctk.CTkOptionMenu(
            self.graph_filter_popover.body,
            values=self._filter_options_for_graph(GRAPH_OPTIONS[0]),
            width=235,
            height=28,
        )
        self.filter_selector.set(self._filter_options_for_graph(GRAPH_OPTIONS[0])[0])
        self.filter_selector.pack(fill="x", pady=(0, 4))

        ctk.CTkButton(
            self.overlay_controls,
            text="Export CSV",
            width=84,
            height=28,
            fg_color="#198754",
            hover_color="#157347",
            command=self._export_csv,
        ).pack(side="left", padx=(0, 10), pady=6)

        self.overlay_controls.place(relx=0.985, y=10, anchor="ne")

    @staticmethod
    def _filter_options_for_graph(graph_name: str) -> List[str]:
        if graph_name == "Department Distribution":
            return ["Headcount View", "Active Only", "Salary Commitment (₹)"]
        if graph_name == "Attendance Breakdown":
            return ["All Dates", "Last 30 Days", "December 2026", "November 2026"]
        if graph_name == "Leave Summary":
            return ["All Years", "2026", "2025"]
        if graph_name == "Payroll Overview":
            return ["All Periods", "November 2026", "October 2026", "Current Month"]
        if graph_name == "Performance Ratings":
            return ["All Cycles", "November 2026", "October 2026", "Q4 2026"]
        if graph_name == "Task Completion":
            return ["By Status", "By Priority"]
        return ["All"]

    def _on_graph_changed(self, selected_graph: str) -> None:
        opts = self._filter_options_for_graph(selected_graph)
        self.filter_selector.configure(values=opts)
        self.filter_selector.set(opts[0])
        if hasattr(self, "graph_filter_popover"):
            self.graph_filter_popover.refresh_badge()
        self.render_active_graph()

    def _open_notifications_view(self) -> None:
        """Open the full Notifications panel via MainWindow."""
        try:
            top = self.winfo_toplevel()
            if hasattr(top, "open_notifications"):
                top.open_notifications()
        except Exception:
            pass

    def refresh_notification_badge(self) -> None:
        """Update the Dashboard header notification icon with live unread count."""
        btn = getattr(self, "dash_notif_btn", None)
        if btn is None or not self.winfo_exists() or not btn.winfo_exists():
            return
        try:
            cnt = get_unread_count(self.session) if (self.session and self.session.is_authenticated) else 0
            if cnt > 0:
                btn.configure(
                    text=f"🔔 ({cnt})",
                    width=88,
                    fg_color="#0d6efd",
                    hover_color="#0b5ed7",
                    text_color="white",
                )
            else:
                btn.configure(
                    text="🔔",
                    width=56,
                    fg_color=("gray75", "gray26"),
                    hover_color=("gray65", "gray34"),
                    text_color=("black", "white"),
                )
        except Exception:
            pass

    def load_data(self) -> None:
        """Fetch live SQLite metrics and render single-row KPIs + active analytics chart atomically."""
        self._cancel_dash_timer()
        self.refresh_notification_badge()
        with atomic_redraw_scope(self):
            for widget in self.kpi_row_frame.winfo_children():
                widget.destroy()
            self.kpi_cards.clear()

            try:
                metrics = get_dashboard_metrics(self.session)
            except Exception as exc:
                ctk.CTkLabel(
                    self.kpi_row_frame,
                    text=f"Failed to load metrics: {exc}",
                    text_color=("#dc3545", "#e63946"),
                    font=ctk.CTkFont(size=13, weight="bold"),
                ).pack(padx=12, pady=12)
                return

            if metrics.get("view_type") == "ORGANIZATIONAL":
                self._render_organizational_kpis(metrics)
                if self.can_view_reports and hasattr(self, "graph_host"):
                    self.render_active_graph()
            else:
                self._render_personal_dashboard(metrics)

    def _render_single_row_card(
        self,
        parent: ctk.CTkFrame,
        col: int,
        title: str,
        value: Any,
        subtitle: str,
        color_hex: str,
        on_click: Optional[Callable[[], None]] = None,
    ) -> ctk.CTkFrame:
        base_fg = ("gray90", "gray17")
        hover_fg = ("gray83", "gray23")
        base_border = ("gray78", "gray26")
        card = ctk.CTkFrame(
            parent,
            fg_color=base_fg,
            corner_radius=8,
            border_width=1 if on_click is not None else 0,
            border_color=base_border if on_click is not None else base_fg,
            cursor="hand2" if on_click is not None else "",
        )
        card.grid(row=0, column=col, padx=4, pady=4, sticky="nsew")
        card.on_click = on_click
        self.kpi_cards.append(card)

        title_lbl = ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=("gray45", "gray60"),
            anchor="w",
        )
        title_lbl.pack(fill="x", padx=10, pady=(10, 1))

        val_str = str(value)
        val_font_size = 15 if len(val_str) >= 12 else (17 if len(val_str) >= 9 else 19)
        val_lbl = ctk.CTkLabel(
            card,
            text=val_str,
            font=ctk.CTkFont(size=val_font_size, weight="bold"),
            text_color=color_hex,
            anchor="w",
        )
        val_lbl.pack(fill="x", padx=10, pady=(1, 1))

        sub_lbl = ctk.CTkLabel(
            card,
            text=subtitle,
            font=ctk.CTkFont(size=9),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        sub_lbl.pack(fill="x", padx=10, pady=(0, 10))

        if on_click is not None:
            def _handle_click(_event=None) -> str:
                on_click()
                return "break"

            def _on_enter(_event=None) -> None:
                try:
                    if card.winfo_exists():
                        card.configure(fg_color=hover_fg, border_color=color_hex)
                except Exception:
                    pass

            def _on_leave(_event=None) -> None:
                try:
                    if card.winfo_exists():
                        card.configure(fg_color=base_fg, border_color=base_border)
                except Exception:
                    pass

            for widget in (card, title_lbl, val_lbl, sub_lbl):
                try:
                    widget.configure(cursor="hand2")
                except Exception:
                    pass
                widget.bind("<Button-1>", _handle_click)
                widget.bind("<Enter>", _on_enter)
                widget.bind("<Leave>", _on_leave)

        return card

    def _nav_shortcut(
        self,
        module_name: str,
        tab_name: Optional[str] = None,
        on_arrived: Optional[Callable[[Any], None]] = None,
    ) -> None:
        """Navigate to a module/tab and optionally apply a context filter for Dashboard cards."""
        top = self.winfo_toplevel()
        nav = getattr(top, "navigate_to", None)
        if callable(nav) and nav(module_name):
            frame = getattr(top, "current_page_frame", None)
            if frame is None:
                return
            if tab_name and hasattr(frame, "tabview"):
                try:
                    frame.tabview.set(tab_name)
                except Exception:
                    pass
            if callable(on_arrived):
                try:
                    on_arrived(frame)
                except Exception:
                    pass

    @staticmethod
    def _open_employees_filtered(frame: Any, status_filter: str = "All Statuses") -> None:
        if hasattr(frame, "search_entry"):
            frame.search_entry.delete(0, "end")
        if hasattr(frame, "status_dropdown"):
            frame.status_dropdown.set(status_filter)
        if hasattr(frame, "load_employees"):
            frame.load_employees()

    @staticmethod
    def _open_attendance_today(frame: Any, status_filter: str = "All Statuses") -> None:
        today_iso = date.today().isoformat()
        if hasattr(frame, "att_emp_search_entry"):
            frame.att_emp_search_entry.delete(0, "end")
        if hasattr(frame, "date_from_entry"):
            frame.date_from_entry.delete(0, "end")
            frame.date_from_entry.insert(0, today_iso)
        if hasattr(frame, "date_to_entry"):
            frame.date_to_entry.delete(0, "end")
            frame.date_to_entry.insert(0, today_iso)
        if hasattr(frame, "att_filter_status_opt"):
            frame.att_filter_status_opt.set(status_filter)
        if hasattr(frame, "load_attendance"):
            frame.load_attendance()

    @staticmethod
    def _open_pending_leaves(frame: Any, status_filter: str = "Pending") -> None:
        if hasattr(frame, "leave_status_filter_opt"):
            frame.leave_status_filter_opt.set(status_filter)
        if hasattr(frame, "load_leaves"):
            frame.load_leaves()

    @staticmethod
    def _open_correction_requests(frame: Any) -> None:
        if hasattr(frame, "load_attendance"):
            frame.load_attendance()
        if hasattr(frame, "_open_correction_requests_dialog"):
            frame._open_correction_requests_dialog()

    @staticmethod
    def _open_tasks_filtered(frame: Any, status_filter: str = "All Statuses") -> None:
        if hasattr(frame, "task_status_filter_opt"):
            frame.task_status_filter_opt.set(status_filter)
        if hasattr(frame, "task_priority_filter_opt"):
            frame.task_priority_filter_opt.set("All Priorities")
        if hasattr(frame, "load_tasks"):
            frame.load_tasks()

    @staticmethod
    def _open_payroll_filtered(frame: Any, status_filter: str = "All") -> None:
        if hasattr(frame, "month_filter_opt"):
            frame.month_filter_opt.set("All Months")
        if hasattr(frame, "year_entry"):
            frame.year_entry.delete(0, "end")
            frame.year_entry.insert(0, str(date.today().year))
        if hasattr(frame, "status_filter_opt"):
            frame.status_filter_opt.set(status_filter)
        if hasattr(frame, "load_payroll"):
            frame.load_payroll()

    def _open_change_password_dialog(self) -> ctk.CTkToplevel:
        """Allow any role (Admin, HR Manager, Employee) to change their own password from Dashboard."""
        from app.services.user_service import change_own_password

        dialog = ctk.CTkToplevel(self)
        dialog.title("Change My Password")
        dialog.geometry("420x350")
        dialog.resizable(False, False)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

        frame = ctk.CTkFrame(dialog, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(
            frame,
            text="Password must be >=8 chars with upper, lower, and digit.",
            font=ctk.CTkFont(size=10),
            text_color=("gray45", "gray60"),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(frame, text="Current Password *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        cur_entry = ctk.CTkEntry(frame, show="•")
        cur_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(frame, text="New Password *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        new_entry = ctk.CTkEntry(frame, show="•")
        new_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(frame, text="Confirm New Password *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        conf_entry = ctk.CTkEntry(frame, show="•")
        conf_entry.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(frame, text="", text_color="#dc3545", font=ctk.CTkFont(size=11), wraplength=380)
        err_lbl.pack(fill="x", pady=(0, 8))

        def submit():
            try:
                change_own_password(self.session, cur_entry.get(), new_entry.get(), conf_entry.get())
                dialog.destroy()
                messagebox.showinfo("Password Updated", "Your password has been updated securely.")
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Update Password", fg_color="#198754", hover_color="#157347", command=submit).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _render_organizational_kpis(self, m: Dict[str, Any]) -> None:
        """Render single-row clickable organizational KPIs tailored for Admin vs HR Manager."""
        if m.get("role") == config.ROLE_HR_MANAGER:
            cards = [
                ("1. ACTIVE STAFF", m["active_employees"], f"{m['total_employees']} Total", "#0d6efd", lambda: self._nav_shortcut("Employee Management", on_arrived=lambda f: self._open_employees_filtered(f, "Active"))),
                ("2. PRESENT TODAY", m["present_today"], "Clocked in", "#20c997", lambda: self._nav_shortcut("Attendance & Leave", "Attendance", on_arrived=lambda f: self._open_attendance_today(f, "Present"))),
                ("3. MISSING CLOCK", m["absent_today"], "Unrecorded", "#dc3545", lambda: self._nav_shortcut("Attendance & Leave", "Attendance", on_arrived=lambda f: self._open_attendance_today(f, "All Statuses"))),
                ("4. PENDING LEAVES", m["pending_leaves"], "Needs review", "#ffc107", lambda: self._nav_shortcut("Attendance & Leave", "Leave Management", on_arrived=lambda f: self._open_pending_leaves(f, "Pending"))),
                ("5. CORR. REQUESTS", m.get("pending_correction_requests", 0), "Attendance reqs", "#fd7e14", lambda: self._nav_shortcut("Attendance & Leave", "Attendance", on_arrived=self._open_correction_requests)),
                ("6. DRAFT REVIEWS", m.get("pending_draft_reviews", 0), "Perf pending", "#0dcaf0", lambda: self._nav_shortcut("Performance & Tasks", "Performance Appraisals")),
                ("7. ACTIVE TASKS", m["active_tasks"], "Pending/Prog", "#6f42c1", lambda: self._nav_shortcut("Performance & Tasks", "Task Management", on_arrived=lambda f: self._open_tasks_filtered(f, "All Statuses"))),
                ("8. OVERDUE TASKS", m.get("overdue_tasks", 0), f"{m.get('pending_deadline_requests', 0)} ext reqs", "#dc3545", lambda: self._nav_shortcut("Performance & Tasks", "Task Management", on_arrived=lambda f: self._open_tasks_filtered(f, "All Statuses"))),
            ]
        else:
            cards = [
                ("1. EMPLOYEES", m["total_employees"], f"{m['active_employees']} Active", "#0d6efd", lambda: self._nav_shortcut("Employee Management", on_arrived=lambda f: self._open_employees_filtered(f, "All Statuses"))),
                ("2. DEPARTMENTS", m["total_departments"], "Business units", "#198754", lambda: self._nav_shortcut("Department & Designation", "Departments")),
                ("3. PRESENT TODAY", m["present_today"], "Clocked in", "#20c997", lambda: self._nav_shortcut("Attendance & Leave", "Attendance", on_arrived=lambda f: self._open_attendance_today(f, "Present"))),
                ("4. ABSENT", m["absent_today"], "Unrecorded", "#dc3545", lambda: self._nav_shortcut("Attendance & Leave", "Attendance", on_arrived=lambda f: self._open_attendance_today(f, "All Statuses"))),
                ("5. PENDING LEAVES", m["pending_leaves"], "Needs review", "#ffc107", lambda: self._nav_shortcut("Attendance & Leave", "Leave Management", on_arrived=lambda f: self._open_pending_leaves(f, "Pending"))),
                ("6. ACTIVE TASKS", m["active_tasks"], "Pending/Prog", "#6f42c1", lambda: self._nav_shortcut("Performance & Tasks", "Task Management", on_arrived=lambda f: self._open_tasks_filtered(f, "All Statuses"))),
                ("7. PAYROLL SLIPS", m["payroll_processed_count"], "This month", "#0dcaf0", lambda: self._nav_shortcut("Payroll Management", on_arrived=lambda f: self._open_payroll_filtered(f, "All"))),
                ("8. DISBURSED", format_inr(m["payroll_disbursed_net"]), "Paid monthly", "#198754", lambda: self._nav_shortcut("Payroll Management", on_arrived=lambda f: self._open_payroll_filtered(f, "Paid"))),
            ]
        for col_idx in range(len(cards)):
            self.kpi_row_frame.grid_columnconfigure(col_idx, weight=1, uniform="org_kpi")
            title, val, sub, color, click_cb = cards[col_idx]
            self._render_single_row_card(self.kpi_row_frame, col_idx, title, val, sub, color, on_click=click_cb)

    def _render_personal_dashboard(self, m: Dict[str, Any]) -> None:
        """Render personal KPIs cleanly on one row for standard Employee accounts."""
        for w in self.lower_container.winfo_children():
            w.destroy()

        if not m.get("has_profile"):
            ctk.CTkLabel(
                self.lower_container,
                text="Notice: Your account is not currently linked to an active employee record.\n"
                     "Please contact Human Resources or the Administrator.",
                font=ctk.CTkFont(size=13),
                text_color=("gray40", "gray60"),
            ).pack(expand=True, pady=40)
            return

        score_display = f"{m['latest_score']:.2f}/5" if m["latest_score"] else "Pending"
        period_display = f"Cycle: {m['latest_period']}" if m["latest_period"] else "No Finalized"
        dl_sub = f"Next: {m['next_task_due_date']}" if m.get("next_task_due_date") else "No due date"
        paid_val = format_inr(m["latest_paid_net"]) if m.get("latest_paid_net") is not None else "None Paid"
        paid_sub = f"Period: {m['latest_paid_period']}" if m.get("latest_paid_period") else "Paid slips only"
        cards = [
            ("1. CLOCK STATUS", m["clock_status"], "Today", "#0d6efd", lambda: self._nav_shortcut("Attendance & Leave", "Attendance")),
            ("2. LEAVE BALANCE", f"{m.get('available_leave_days', 0)} Days", f"{m['own_pending_leaves']} pending", "#ffc107", lambda: self._nav_shortcut("Attendance & Leave", "Leave Management")),
            ("3. ACTIVE TASKS", m["own_active_tasks"], dl_sub, "#6f42c1", lambda: self._nav_shortcut("Performance & Tasks", "Task Management")),
            ("4. LATEST RATING", score_display, period_display, "#198754", lambda: self._nav_shortcut("Performance & Tasks", "Performance Appraisals")),
            ("5. PAID PAYSLIP", paid_val, paid_sub, "#0dcaf0", lambda: self._nav_shortcut("Payroll Management")),
        ]
        for col_idx in range(len(cards)):
            self.kpi_row_frame.grid_columnconfigure(col_idx, weight=1, uniform="emp_kpi")
            title, val, sub, color, click_cb = cards[col_idx]
            self._render_single_row_card(self.kpi_row_frame, col_idx, title, val, sub, color, on_click=click_cb)

        prof_card = ctk.CTkFrame(self.lower_container, fg_color=("gray90", "gray17"), corner_radius=8)
        prof_card.pack(fill="x", padx=12, pady=(12, 8))

        top_info = ctk.CTkFrame(prof_card, fg_color="transparent")
        top_info.pack(fill="x", padx=14, pady=(10, 6))
        top_info.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_info,
            text=f"Welcome, {m['full_name']} ({m['employee_code']})  —  {m['designation_name']} ({m['department_name']})",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        shortcuts = ctk.CTkFrame(prof_card, fg_color="transparent")
        shortcuts.pack(fill="x", padx=14, pady=(0, 10))
        for text, mod, tab, bg in [
            ("My Profile", "Employee Management", None, "#0d6efd"),
            ("Attendance & Leave", "Attendance & Leave", "Attendance", "#198754"),
            ("My Paid Payslips", "Payroll Management", None, "#0dcaf0"),
            ("Performance & Tasks", "Performance & Tasks", "Task Management", "#6f42c1"),
        ]:
            fg_t = "black" if bg == "#0dcaf0" else "white"
            ctk.CTkButton(
                shortcuts,
                text=text,
                height=28,
                fg_color=bg,
                text_color=fg_t,
                command=lambda mo=mod, tb=tab: self._nav_shortcut(mo, tb),
            ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            shortcuts,
            text="Change Password",
            height=28,
            fg_color="gray45",
            hover_color="gray35",
            command=self._open_change_password_dialog,
        ).pack(side="left")

        # Two compact summary panels: Today's Attendance (left) + Upcoming Work Read-Only (right)
        panels = ctk.CTkFrame(self.lower_container, fg_color="transparent")
        panels.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        panels.grid_columnconfigure((0, 1), weight=1, uniform="emp_panels")
        panels.grid_rowconfigure(0, weight=1)

        att_box = ctk.CTkFrame(panels, fg_color=("gray90", "gray17"), corner_radius=8)
        att_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(
            att_box,
            text="Today's Attendance",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 4))

        ci_val = m.get("check_in_time")
        co_val = m.get("check_out_time")
        st_color = "#198754" if (ci_val and not co_val) else ("#0d6efd" if co_val else "#dc3545")
        ctk.CTkLabel(
            att_box,
            text=f"Status: {m['clock_status']}",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=st_color,
            anchor="w",
        ).pack(fill="x", padx=14, pady=(2, 2))
        ctk.CTkLabel(
            att_box,
            text=f"Check-In: {ci_val or 'Not recorded'}   |   Check-Out: {co_val or 'Not recorded'}",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 4))

        if ci_val and not co_val:
            timer_text = f"Working Timer: {compute_elapsed_hms(ci_val, None)}"
            timer_color = "#198754"
        elif co_val:
            timer_text = f"Worked Duration: {compute_elapsed_hms(ci_val, co_val)}"
            timer_color = "#0d6efd"
        else:
            timer_text = "Working Timer: 00:00:00"
            timer_color = ("gray40", "gray68")

        self.dash_timer_label = ctk.CTkLabel(
            att_box,
            text=timer_text,
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=timer_color,
            anchor="w",
        )
        self.dash_timer_label.pack(fill="x", padx=14, pady=(0, 6))
        if ci_val and not co_val:
            self._start_dash_timer(ci_val)

        def _dash_clock_in() -> None:
            try:
                check_in(self.session)
                getattr(self.winfo_toplevel(), "refresh_notifications", lambda: None)()
                messagebox.showinfo("Check-In Registered", "You have successfully clocked in for today.")
                self.load_data()
            except Exception as exc:
                messagebox.showerror("Clock Error", str(exc))

        def _dash_clock_out() -> None:
            try:
                check_out(self.session)
                getattr(self.winfo_toplevel(), "refresh_notifications", lambda: None)()
                messagebox.showinfo("Check-Out Registered", "You have successfully clocked out for today.")
                self.load_data()
            except Exception as exc:
                messagebox.showerror("Clock Error", str(exc))

        att_btns = ctk.CTkFrame(att_box, fg_color="transparent")
        att_btns.pack(fill="x", padx=14, pady=(0, 12))
        self.dash_check_in_btn = ctk.CTkButton(
            att_btns,
            text="✔ Clock In",
            width=120,
            height=32,
            fg_color="#198754",
            hover_color="#157347",
            state="normal" if not ci_val else "disabled",
            command=_dash_clock_in,
        )
        self.dash_check_in_btn.pack(side="left", padx=(0, 8))
        self.dash_check_out_btn = ctk.CTkButton(
            att_btns,
            text="✖ Clock Out",
            width=120,
            height=32,
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            state="normal" if (ci_val and not co_val) else "disabled",
            command=_dash_clock_out,
        )
        self.dash_check_out_btn.pack(side="left")

        work_box = ctk.CTkFrame(panels, fg_color=("gray90", "gray17"), corner_radius=8)
        work_box.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        wk_hdr = ctk.CTkFrame(work_box, fg_color="transparent")
        wk_hdr.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            wk_hdr,
            text="Upcoming Work",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).pack(side="left")
        ctk.CTkButton(
            wk_hdr,
            text="Open Tasks →",
            width=105,
            height=24,
            fg_color=("gray76", "gray26"),
            hover_color=("gray66", "gray34"),
            text_color=("black", "white"),
            font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda: self._nav_shortcut("Performance & Tasks", "Task Management"),
        ).pack(side="right")

        try:
            emp_tasks = [
                t for t in list_tasks(self.session)
                if t.get("status") in ("Pending", "In Progress")
            ]
        except Exception:
            emp_tasks = []

        if not emp_tasks:
            ctk.CTkLabel(
                work_box,
                text="No active assigned tasks right now.",
                font=ctk.CTkFont(size=12),
                text_color=("gray45", "gray60"),
                anchor="w",
            ).pack(fill="x", padx=14, pady=(4, 12))
        else:
            prio_hex = {"Critical": "#dc3545", "High": "#fd7e14", "Medium": "#0d6efd", "Low": "#6c757d"}
            for t in emp_tasks[:4]:
                row_f = ctk.CTkFrame(work_box, fg_color=("gray84", "gray21"), corner_radius=6)
                row_f.pack(fill="x", padx=14, pady=(0, 6))
                short_t = " ".join(str(t.get("title") or "").split()[:4])
                due_s = t.get("deadline_date") or t.get("due_date") or "No deadline"
                ctk.CTkLabel(
                    row_f,
                    text=short_t,
                    font=ctk.CTkFont(size=11, weight="bold"),
                    anchor="w",
                ).pack(side="left", padx=(10, 6), pady=6)
                ctk.CTkLabel(
                    row_f,
                    text=t.get("priority", "Medium"),
                    font=ctk.CTkFont(size=10, weight="bold"),
                    text_color="white",
                    fg_color=prio_hex.get(t.get("priority"), "#6c757d"),
                    corner_radius=4,
                    padx=6,
                    pady=1,
                ).pack(side="right", padx=(4, 8), pady=5)
                ctk.CTkLabel(
                    row_f,
                    text=f"{t.get('status')} • {due_s}",
                    font=ctk.CTkFont(size=10),
                    text_color=("gray40", "gray70"),
                    anchor="e",
                ).pack(side="right", padx=6, pady=6)

    def _cleanup_chart(self) -> None:
        if self._mpl_widget is not None:
            try:
                self._mpl_widget.destroy()
            except Exception:
                pass
            self._mpl_widget = None
        self._mpl_canvas = None
        if self._current_fig is not None:
            try:
                plt.close(self._current_fig)
            except Exception:
                pass
            self._current_fig = None

    def render_active_graph(self) -> None:
        """Query report service based on overlay Graph Selection & Filter and render Matplotlib chart."""
        if not self.can_view_reports or not hasattr(self, "graph_selector"):
            return

        self._cleanup_chart()

        graph_name = self.graph_selector.get()
        filter_val = self.filter_selector.get()
        is_dark = ctk.get_appearance_mode().lower() == "dark"

        bg_hex = "#262626" if is_dark else "#ebebeb"
        fg_hex = "#f1f3f5" if is_dark else "#212529"
        grid_hex = "#3d3d3d" if is_dark else "#cccccc"

        fig = Figure(figsize=(9.5, 4.4), dpi=100, facecolor=bg_hex)
        ax = fig.add_subplot(111, facecolor=bg_hex)
        fig.subplots_adjust(top=0.78, bottom=0.18, left=0.09, right=0.96)

        labels: List[str] = []
        values: List[float] = []
        colors: List[str] = []
        y_label = "Count"
        chart_title = graph_name
        self.current_headers = []
        self.current_rows = []

        try:
            if graph_name == "Department Distribution":
                data = get_department_distribution_report(self.session)
                self.current_headers = [
                    "Dept Code",
                    "Department",
                    "Total Staff",
                    "Active Staff",
                    "Salary Liability (INR)",
                    "Formatted Liability (₹)",
                ]
                self.current_rows = [
                    [
                        d.get("department_code") or "N/A",
                        d["department_name"],
                        d["employee_count"],
                        d["active_count"],
                        f"{d['total_salary']:.2f}",
                        format_inr(d["total_salary"]),
                    ]
                    for d in data
                ]
                labels = [
                    f"{d['department_name']}\n({d['department_code']})" if d.get("department_code") else d["department_name"]
                    for d in data
                ]
                if filter_val == "Salary Commitment (₹)":
                    values = [float(d["total_salary"]) for d in data]
                    y_label = "Salary Commitment (₹)"
                    chart_title = "Department Salary Commitment (INR ₹)"
                    colors = ["#198754"] * len(labels)
                elif filter_val == "Active Only":
                    values = [float(d["active_count"]) for d in data]
                    y_label = "Active Employees"
                    chart_title = "Active Workforce by Department"
                    colors = ["#20c997"] * len(labels)
                else:
                    values = [float(d["employee_count"]) for d in data]
                    y_label = "Total Employees"
                    chart_title = "Workforce Distribution by Department"
                    colors = ["#0d6efd"] * len(labels)

            elif graph_name == "Attendance Breakdown":
                d_from, d_to = None, None
                if filter_val == "Last 30 Days":
                    d_to = date.today().isoformat()
                    d_from = (date.today() - timedelta(days=30)).isoformat()
                elif filter_val == "December 2026":
                    d_from, d_to = "2026-12-01", "2026-12-31"
                elif filter_val == "November 2026":
                    d_from, d_to = "2026-11-01", "2026-11-30"
                data = get_attendance_summary_report(self.session, date_from=d_from, date_to=d_to)
                self.current_headers = ["Metric", "Value"]
                self.current_rows = [
                    ["Total Attendance Records", data["total_attendance_records"]],
                    ["Present", data["present_count"]],
                    ["Half Day", data["half_day_count"]],
                    ["On Leave", data["on_leave_count"]],
                    ["Absent", data["absent_count"]],
                    ["Effective Rate", f"{data['effective_attendance_rate']}%"],
                ]
                labels = ["Present", "Half Day", "On Leave", "Absent"]
                values = [
                    float(data["present_count"]),
                    float(data["half_day_count"]),
                    float(data["on_leave_count"]),
                    float(data["absent_count"]),
                ]
                colors = ["#198754", "#ffc107", "#0dcaf0", "#dc3545"]
                y_label = "Attendance Records"
                chart_title = f"Attendance Breakdown ({filter_val}) • Effective Rate: {data['effective_attendance_rate']}%"

            elif graph_name == "Leave Summary":
                yr = int(filter_val) if filter_val.isdigit() else None
                data = get_leave_summary_report(self.session, year=yr)
                self.current_headers = ["Category", "Requests", "Total Days"]
                self.current_rows = [
                    [item["leave_type_label"], item["count"], item["days"]] for item in data["by_type"]
                ]
                labels = [item["leave_type_label"] for item in data["by_type"]]
                values = [float(item["count"]) for item in data["by_type"]]
                colors = ["#0d6efd", "#20c997", "#ffc107", "#6f42c1", "#6c757d"][: len(labels)]
                y_label = "Leave Applications"
                chart_title = f"Leave Distribution ({filter_val}) • Approved: {data['approved']} | Pending: {data['pending']}"

            elif graph_name == "Payroll Overview":
                yr, mo = None, None
                if filter_val == "October 2026":
                    yr, mo = 2026, 10
                elif filter_val == "November 2026":
                    yr, mo = 2026, 11
                elif filter_val == "Current Month":
                    today = date.today()
                    yr, mo = today.year, today.month
                data = get_payroll_summary_report(self.session, year=yr, month=mo)
                self.current_headers = ["Payroll Component", "Amount (INR)", "Formatted Amount (₹)"]
                self.current_rows = [
                    ["Total Slips Processed", data["total_slips_processed"], "-"],
                    ["Basic Salary", f"{data['total_basic']:.2f}", format_inr(data["total_basic"])],
                    ["Allowances", f"{data['total_allowances']:.2f}", format_inr(data["total_allowances"])],
                    ["Deductions", f"{data['total_deductions']:.2f}", format_inr(data["total_deductions"])],
                    ["Gross Salary", f"{data['total_gross']:.2f}", format_inr(data["total_gross"])],
                    ["Net Disbursed", f"{data['total_net']:.2f}", format_inr(data["total_net"])],
                ]
                labels = ["Basic", "Allowances", "Deductions", "Gross", "Net"]
                values = [
                    data["total_basic"],
                    data["total_allowances"],
                    data["total_deductions"],
                    data["total_gross"],
                    data["total_net"],
                ]
                colors = ["#0d6efd", "#20c997", "#dc3545", "#0dcaf0", "#198754"]
                y_label = "Amount (₹)"
                chart_title = f"Payroll Totals in INR ({filter_val}) • Slips: {data['total_slips_processed']}"

            elif graph_name == "Performance Ratings":
                period = None if filter_val == "All Cycles" else filter_val
                data = get_performance_summary_report(self.session, review_period=period)
                self.current_headers = ["Criterion", "Average Rating (1-5)"]
                punct_avg = data["average_punctuality_rating"]
                self.current_rows = [
                    ["Total Reviews", data["total_reviews"]],
                    ["Overall Score", data["average_overall_score"]],
                    ["Technical Skills", data["average_technical_rating"]],
                    ["Work Quality", data["average_quality_rating"]],
                    ["Communication", data["average_communication_rating"]],
                    ["Punctuality & Timeliness", punct_avg if punct_avg is not None else "N/A"],
                ]
                labels = ["Technical", "Work Quality", "Communication", "Punctuality", "Overall"]
                values = [
                    float(data["average_technical_rating"]),
                    float(data["average_quality_rating"]),
                    float(data["average_communication_rating"]),
                    float(punct_avg or 0.0),
                    float(data["average_overall_score"]),
                ]
                colors = ["#0d6efd", "#20c997", "#6f42c1", "#fd7e14", "#198754"]
                y_label = "Score (0 - 5.0)"
                chart_title = f"4-Criteria Appraisal Averages ({filter_val}) • Reviews: {data['total_reviews']}"

            elif graph_name == "Task Completion":
                data = get_task_completion_report(self.session)
                self.current_headers = ["Task Bucket", "Count"]
                if filter_val == "By Priority":
                    self.current_rows = [[k, v] for k, v in data["by_priority"].items()]
                    labels = list(data["by_priority"].keys())
                    values = [float(v) for v in data["by_priority"].values()]
                    prio_palette = {"Critical": "#dc3545", "High": "#fd7e14", "Medium": "#0d6efd", "Low": "#6c757d"}
                    colors = [prio_palette.get(lbl, "#0d6efd") for lbl in labels]
                    chart_title = f"Tasks by Priority • Completion Rate: {data['completion_rate']}%"
                else:
                    self.current_rows = [
                        ["Completed", data["completed"]],
                        ["In Progress", data["in_progress"]],
                        ["Pending", data["pending"]],
                        ["Cancelled", data["cancelled"]],
                    ]
                    labels = ["Completed", "In Progress", "Pending", "Cancelled"]
                    values = [
                        float(data["completed"]),
                        float(data["in_progress"]),
                        float(data["pending"]),
                        float(data["cancelled"]),
                    ]
                    colors = ["#198754", "#0dcaf0", "#ffc107", "#6c757d"]
                    chart_title = f"Tasks by Status • Completion Rate: {data['completion_rate']}%"
                y_label = "Task Count"
        except Exception as exc:
            ax.text(0.5, 0.5, f"Error loading analytics:\n{exc}", ha="center", va="center", color="#dc3545", transform=ax.transAxes)
            labels = []

        is_currency_chart = graph_name == "Payroll Overview" or filter_val == "Salary Commitment (₹)"
        if labels and any(v > 0 for v in values):
            bars = ax.bar(labels, values, color=colors or "#0d6efd", width=0.52, edgecolor="none", zorder=3)
            ax.grid(axis="y", linestyle="--", alpha=0.35, color=grid_hex, zorder=0)
            ax.set_ylabel(y_label, color=fg_hex, fontsize=10, fontweight="bold")
            if is_currency_chart:
                ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _pos: format_inr(x)))
            if graph_name == "Performance Ratings":
                ax.set_ylim(0, 5.6)
            else:
                max_val = max(values) if values else 1.0
                ax.set_ylim(0, max_val * 1.22 if max_val > 0 else 5)
            for bar, val in zip(bars, values):
                if is_currency_chart:
                    label_txt = format_inr(val)
                elif graph_name == "Performance Ratings":
                    label_txt = f"{val:,.2f}"
                else:
                    label_txt = f"{int(val)}"
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    bar.get_height(),
                    label_txt,
                    ha="center",
                    va="bottom",
                    color=fg_hex,
                    fontsize=9,
                    fontweight="bold",
                )
        elif labels:
            ax.text(
                0.5,
                0.5,
                "No data records available for the selected graph & filter.",
                ha="center",
                va="center",
                color=fg_hex,
                fontsize=12,
                transform=ax.transAxes,
            )
            ax.set_xticks([])
            ax.set_yticks([])

        ax.set_title(chart_title, loc="left", color=fg_hex, fontsize=12, fontweight="bold", pad=12)
        ax.tick_params(colors=fg_hex, labelsize=9)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color(grid_hex)

        self._current_fig = fig
        self._mpl_canvas = FigureCanvasTkAgg(fig, master=self.graph_host)
        self._mpl_canvas.draw()
        self._mpl_widget = self._mpl_canvas.get_tk_widget()
        self._mpl_widget.pack(fill="both", expand=True, padx=4, pady=4)

        # Keep the overlay controls floating above the freshly created Matplotlib canvas
        self.overlay_controls.lift()

    def _export_csv(self) -> None:
        if not self.current_headers or not self.current_rows:
            messagebox.showinfo("Export Notice", "No active analytics data to export.")
            return

        graph_slug = self.graph_selector.get().lower().replace(" ", "_")
        out_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile=f"dashboard_{graph_slug}.csv",
        )
        if out_path:
            try:
                export_report_to_csv(
                    self.current_headers,
                    self.current_rows,
                    out_path,
                    actor_session=self.session,
                    report_name=self.graph_selector.get() if hasattr(self, "graph_selector") else "Dashboard",
                    excel_bom=True,
                )
                messagebox.showinfo("Export Successful", f"Saved analytics report to:\n{out_path}")
            except Exception as exc:
                messagebox.showerror("Export Error", str(exc))

    def destroy(self) -> None:
        self._cleanup_chart()
        super().destroy()
