"""
Unified Attendance & Leave Management Page for Employee Management System.

Consolidates Module 3 (Attendance) and Module 4 (Leave) into one tabbed workspace
with structured multi-column data tables and full role-based workflows:
- Tab 1 (Attendance): Employee daily clock-in/out + personal logs, or Admin/HR KPIs,
  filters, attendance table, and administrative correction modal.
- Tab 2 (Leave Management): Employee leave balances + apply/cancel workflow, or Admin/HR
  status filtering, leave table, and approve/reject decision modals.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.services.attendance_service import (
    check_in,
    check_out,
    compute_elapsed_hms,
    correct_attendance,
    decide_attendance_correction_request,
    get_attendance_today,
    get_daily_summary,
    list_attendance,
    list_attendance_correction_requests,
    submit_attendance_correction_request,
)
from app.services.employee_service import list_employees
from app.services.leave_service import (
    LEAVE_TYPES,
    apply_leave,
    approve_leave,
    cancel_leave,
    format_leave_type_label,
    get_leave_balances,
    list_leaves,
    parse_leave_type_label,
    reject_leave,
)
from app.services.rbac import (
    PERM_ATTENDANCE_MANAGE_ALL,
    PERM_ATTENDANCE_REQUEST_CORRECTION,
    PERM_LEAVE_APPLY_SELF,
    PERM_LEAVE_MANAGE_ALL,
    has_permission,
)
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    close_all_action_overlays,
    close_all_filter_popovers,
    render_data_table,
)
from app.ui.components.window_utils import finish_atomic_dialog, prepare_atomic_tabs


class AttendanceLeavePage(ctk.CTkFrame):
    """Combined tabbed view managing Daily Attendance and Leave Requests in table format."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage_attendance = has_permission(self.session, PERM_ATTENDANCE_MANAGE_ALL)
        self.can_request_att_correction = has_permission(self.session, PERM_ATTENDANCE_REQUEST_CORRECTION)
        self.can_manage_leave = has_permission(self.session, PERM_LEAVE_MANAGE_ALL)
        self.can_apply_leave = has_permission(self.session, PERM_LEAVE_APPLY_SELF)
        self._active_correction_dialog: Optional[ctk.CTkToplevel] = None

        self._att_emp_filter_map: Dict[str, int] = {}
        self._leave_emp_filter_map: Dict[str, int] = {}
        self._att_filter_snap: Dict[str, str] = {}
        self._leave_filter_snap: Dict[str, str] = {}
        self._att_timer_after_id: Optional[str] = None
        self.bind("<Destroy>", lambda _e: self._cancel_att_timer(), add="+")

        self._setup_layout()
        self.load_attendance()
        self.load_leaves()

    def _cancel_att_timer(self) -> None:
        if getattr(self, "_att_timer_after_id", None) is not None:
            try:
                self.after_cancel(self._att_timer_after_id)
            except Exception:
                pass
            self._att_timer_after_id = None

    def _start_att_timer(self, check_in_str: str) -> None:
        self._cancel_att_timer()

        def _tick() -> None:
            self._att_timer_after_id = None
            lbl = getattr(self, "att_timer_label", None)
            if lbl is None or not self.winfo_exists() or not lbl.winfo_exists():
                return
            lbl.configure(text=f"Working Timer: {compute_elapsed_hms(check_in_str, None)}")
            self._att_timer_after_id = self.after(1000, _tick)

        self._att_timer_after_id = self.after(1000, _tick)

    def _notify_shell_refresh(self) -> None:
        try:
            top = self.winfo_toplevel()
            if hasattr(top, "refresh_notifications"):
                top.refresh_notifications()
        except Exception:
            pass

    def _center_dialog(self, dialog: ctk.CTkToplevel, width: int, height: int) -> None:
        """Center modal relative to main application window when mapped geometry is available."""
        try:
            top = self.winfo_toplevel()
            top.update_idletasks()
            tw = top.winfo_width()
            th = top.winfo_height()
            if tw > 100 and th > 100:
                x = top.winfo_rootx() + max(0, (tw - width) // 2)
                y = top.winfo_rooty() + max(0, (th - height) // 2)
                dialog.geometry(f"{width}x{height}+{x}+{y}")
                return
        except Exception:
            pass
        dialog.geometry(f"{width}x{height}")

    def _setup_layout(self) -> None:
        """Create header and two-tab layout for Attendance & Leave."""
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Attendance & Leave Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Monitor daily attendance logs, adjust punch records, and approve or reject staff leave requests."
            if (self.can_manage_attendance or self.can_manage_leave)
            else "Clock in/out for today's shift, track worked hours, view leave balances, and submit leave requests."
        )
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        def _on_tab_change() -> None:
            close_all_filter_popovers(self.winfo_toplevel())
            close_all_action_overlays(self.winfo_toplevel())

        self.tabview = ctk.CTkTabview(
            self, corner_radius=8, command=_on_tab_change
        )
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))

        self.tab_attendance = self.tabview.add("Attendance")
        self.tab_leave = self.tabview.add("Leave Management")

        self._setup_attendance_tab()
        self._setup_leave_tab()
        prepare_atomic_tabs(self.tabview)

    def _setup_attendance_tab(self) -> None:
        self.tab_attendance.grid_rowconfigure(2, weight=1)
        self.tab_attendance.grid_columnconfigure(0, weight=1)

        self.att_upper_frame = ctk.CTkFrame(self.tab_attendance, fg_color=("gray95", "gray14"), corner_radius=8)
        self.att_upper_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        if not self.can_manage_attendance:
            self._build_employee_clock_panel()
        else:
            self._build_admin_summary_panel()

        self.att_active_bar = ActiveFilterSummaryBar(self.tab_attendance)

        self.att_list_scroll = ctk.CTkScrollableFrame(self.tab_attendance, fg_color=("gray95", "gray14"), corner_radius=8)
        self.att_list_scroll.grid(row=2, column=0, sticky="nsew")

    def _build_employee_clock_panel(self) -> None:
        self.att_upper_frame.grid_columnconfigure((0, 1, 2), weight=1)

        self.status_box = ctk.CTkFrame(self.att_upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
        self.status_box.grid(row=0, column=0, padx=12, pady=10, sticky="nsew")

        self.clock_status_label = ctk.CTkLabel(
            self.status_box,
            text="Loading status...",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        )
        self.clock_status_label.pack(fill="x", padx=12, pady=(10, 2))

        self.clock_time_label = ctk.CTkLabel(
            self.status_box,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.clock_time_label.pack(fill="x", padx=12, pady=(0, 2))

        self.att_timer_label = ctk.CTkLabel(
            self.status_box,
            text="Working Timer: 00:00:00",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=("gray40", "gray70"),
            anchor="w",
        )
        self.att_timer_label.pack(fill="x", padx=12, pady=(0, 10))

        btn_box = ctk.CTkFrame(self.att_upper_frame, fg_color="transparent")
        btn_box.grid(row=0, column=1, columnspan=2, padx=12, pady=10, sticky="e")

        self.check_in_btn = ctk.CTkButton(
            btn_box,
            text="✔ Clock In",
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#198754",
            hover_color="#157347",
            height=38,
            width=128,
            command=self._handle_check_in,
        )
        self.check_in_btn.pack(side="left", padx=6)

        self.check_out_btn = ctk.CTkButton(
            btn_box,
            text="✖ Clock Out",
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            height=38,
            width=128,
            command=self._handle_check_out,
        )
        self.check_out_btn.pack(side="left", padx=6)

        if self.can_request_att_correction:
            ctk.CTkButton(
                btn_box,
                text="My Correction Requests",
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color="gray45",
                hover_color="gray35",
                height=38,
                width=158,
                command=self._open_correction_requests_dialog,
            ).pack(side="left", padx=(5, 0))

        emp_toolbar = ctk.CTkFrame(self.att_upper_frame, fg_color="transparent")
        emp_toolbar.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 8))
        emp_toolbar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            emp_toolbar,
            text="Personal Attendance History",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self._build_attendance_filter_popover(emp_toolbar, include_employee=False)
        self.att_filter_popover.button.grid(row=0, column=1, sticky="e")

    def _build_attendance_filter_popover(self, button_parent: ctk.CTkFrame, include_employee: bool) -> None:
        """Build role-aware Attendance FilterOverlayPopover consistently."""
        def _count_att_filters() -> int:
            cnt = 0
            if self.date_from_entry.get().strip():
                cnt += 1
            if self.date_to_entry.get().strip():
                cnt += 1
            if self.att_filter_status_opt.get() != "All Statuses":
                cnt += 1
            if include_employee and hasattr(self, "att_emp_filter_opt") and self.att_emp_filter_opt.get() != "All Employees":
                cnt += 1
            return cnt

        def _snap_att() -> None:
            self._att_filter_snap = {
                "from": self.date_from_entry.get(),
                "to": self.date_to_entry.get(),
                "status": self.att_filter_status_opt.get(),
                "emp": self.att_emp_filter_opt.get() if hasattr(self, "att_emp_filter_opt") else "All Employees",
            }

        def _restore_att() -> None:
            if not self._att_filter_snap:
                return
            self.date_from_entry.delete(0, "end")
            self.date_from_entry.insert(0, self._att_filter_snap.get("from", ""))
            self.date_to_entry.delete(0, "end")
            self.date_to_entry.insert(0, self._att_filter_snap.get("to", ""))
            self.att_filter_status_opt.set(self._att_filter_snap.get("status", "All Statuses"))
            if hasattr(self, "att_emp_filter_opt"):
                self.att_emp_filter_opt.set(self._att_filter_snap.get("emp", "All Employees"))

        self.att_filter_popover = FilterOverlayPopover(
            button_parent=button_parent,
            overlay_parent=self.tab_attendance,
            title="Filter Options",
            on_apply=self.load_attendance,
            on_clear=self._clear_attendance_filters,
            count_active=_count_att_filters,
            panel_width=310,
            on_open=_snap_att,
            on_cancel=_restore_att,
        )

        pop_b = self.att_filter_popover.body
        ctk.CTkLabel(pop_b, text="From Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.date_from_entry = ctk.CTkEntry(pop_b, placeholder_text="YYYY-MM-DD")
        self.date_from_entry.pack(fill="x", pady=(0, 6))
        self.date_from_entry.bind("<Return>", lambda _e: self.att_filter_popover._handle_apply())

        ctk.CTkLabel(pop_b, text="To Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.date_to_entry = ctk.CTkEntry(pop_b, placeholder_text="YYYY-MM-DD")
        self.date_to_entry.pack(fill="x", pady=(0, 6))
        self.date_to_entry.bind("<Return>", lambda _e: self.att_filter_popover._handle_apply())

        ctk.CTkLabel(pop_b, text="Attendance Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.att_filter_status_opt = ctk.CTkOptionMenu(
            pop_b, values=["All Statuses", "Present", "Absent", "Half Day", "On Leave"], width=280
        )
        self.att_filter_status_opt.set("All Statuses")
        self.att_filter_status_opt.pack(fill="x", pady=(0, 6))

        if include_employee:
            emps = list_employees(self.session)
            self._att_emp_filter_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in emps}
            ctk.CTkLabel(pop_b, text="Employee", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
                fill="x", pady=(0, 2)
            )
            self.att_emp_filter_opt = ctk.CTkOptionMenu(
                pop_b, values=["All Employees"] + list(self._att_emp_filter_map.keys()), width=280
            )
            self.att_emp_filter_opt.set("All Employees")
            self.att_emp_filter_opt.pack(fill="x", pady=(0, 4))

    def _build_admin_summary_panel(self) -> None:
        self.att_upper_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self.att_kpi_labels: Dict[str, ctk.CTkLabel] = {}
        kpi_specs = [
            ("active", "ACTIVE STAFF", "#0d6efd"),
            ("present", "PRESENT TODAY", "#198754"),
            ("on_leave", "ON LEAVE", "#ffc107"),
            ("unrecorded", "UNRECORDED / ABSENT", "#dc3545"),
        ]
        for col, (key, title, color) in enumerate(kpi_specs):
            box = ctk.CTkFrame(self.att_upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
            box.grid(row=0, column=col, padx=6, pady=8, sticky="nsew")
            ctk.CTkLabel(box, text=title, font=ctk.CTkFont(size=10, weight="bold"), text_color=("gray50", "gray55")).pack(
                padx=8, pady=(8, 1)
            )
            val_lbl = ctk.CTkLabel(box, text="0", font=ctk.CTkFont(size=18, weight="bold"), text_color=color)
            val_lbl.pack(padx=8, pady=(1, 8))
            self.att_kpi_labels[key] = val_lbl

        filter_bar = ctk.CTkFrame(self.att_upper_frame, fg_color="transparent")
        filter_bar.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(2, 8))
        filter_bar.grid_columnconfigure(0, weight=1)

        search_box = ctk.CTkFrame(filter_bar, fg_color="transparent")
        search_box.grid(row=0, column=0, sticky="w")
        self.att_emp_search_entry = ctk.CTkEntry(search_box, placeholder_text="Search employee name/code...", width=240)
        self.att_emp_search_entry.pack(side="left", padx=(0, 6))
        self.att_emp_search_entry.bind("<Return>", lambda _e: self.load_attendance())
        ctk.CTkButton(search_box, text="Search", width=74, command=self.load_attendance).pack(side="left")

        right_tools = ctk.CTkFrame(filter_bar, fg_color="transparent")
        right_tools.grid(row=0, column=1, sticky="e")

        self._build_attendance_filter_popover(right_tools, include_employee=True)
        self.att_filter_popover.button.pack(side="left", padx=(0, 8))

        self.corr_req_btn = ctk.CTkButton(
            right_tools,
            text="Correction Requests",
            width=155,
            fg_color="#fd7e14",
            hover_color="#e06b0b",
            text_color="white",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._open_correction_requests_dialog,
        )
        self.corr_req_btn.pack(side="left")

    def has_active_filters(self) -> bool:
        """Return True if any non-default tab, search, or filter value is active."""
        if hasattr(self, "tabview"):
            try:
                if self.tabview.get() != "Attendance":
                    return True
            except Exception:
                pass
        for entry_attr in (
            "att_emp_search_entry",
            "date_from_entry",
            "date_to_entry",
            "leave_search_entry",
            "leave_date_from_entry",
            "leave_date_to_entry",
        ):
            if hasattr(self, entry_attr) and getattr(self, entry_attr).get().strip():
                return True
        if hasattr(self, "att_filter_status_opt") and self.att_filter_status_opt.get() != "All Statuses":
            return True
        if hasattr(self, "att_emp_filter_opt") and self.att_emp_filter_opt.get() != "All Employees":
            return True
        if hasattr(self, "leave_type_filter_opt") and self.leave_type_filter_opt.get() != "All Types":
            return True
        if hasattr(self, "leave_status_filter_opt") and self.leave_status_filter_opt.get() != "All Statuses":
            return True
        if hasattr(self, "leave_emp_filter_opt") and self.leave_emp_filter_opt.get() != "All Employees":
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default Attendance & Leave tabs and filters when opened via sidebar."""
        if hasattr(self, "tabview"):
            try:
                self.tabview.set("Attendance")
            except Exception:
                pass
        if hasattr(self, "att_emp_search_entry"):
            self.att_emp_search_entry.delete(0, "end")
        if hasattr(self, "date_from_entry"):
            self.date_from_entry.delete(0, "end")
        if hasattr(self, "date_to_entry"):
            self.date_to_entry.delete(0, "end")
        if hasattr(self, "att_filter_status_opt"):
            self.att_filter_status_opt.set("All Statuses")
        if hasattr(self, "att_emp_filter_opt"):
            self.att_emp_filter_opt.set("All Employees")
        if hasattr(self, "leave_search_entry"):
            self.leave_search_entry.delete(0, "end")
        if hasattr(self, "leave_date_from_entry"):
            self.leave_date_from_entry.delete(0, "end")
        if hasattr(self, "leave_date_to_entry"):
            self.leave_date_to_entry.delete(0, "end")
        if hasattr(self, "leave_type_filter_opt"):
            self.leave_type_filter_opt.set("All Types")
        if hasattr(self, "leave_status_filter_opt"):
            self.leave_status_filter_opt.set("All Statuses")
        if hasattr(self, "leave_emp_filter_opt"):
            self.leave_emp_filter_opt.set("All Employees")
        self.load_attendance()
        self.load_leaves()

    def _clear_attendance_filters(self) -> None:
        if hasattr(self, "att_emp_search_entry"):
            self.att_emp_search_entry.delete(0, "end")
        if hasattr(self, "date_from_entry"):
            self.date_from_entry.delete(0, "end")
        if hasattr(self, "date_to_entry"):
            self.date_to_entry.delete(0, "end")
        if hasattr(self, "att_filter_status_opt"):
            self.att_filter_status_opt.set("All Statuses")
        if hasattr(self, "att_emp_filter_opt"):
            self.att_emp_filter_opt.set("All Employees")
        self.load_attendance()

    def _handle_check_in(self) -> None:
        try:
            check_in(self.session)
            self._notify_shell_refresh()
            messagebox.showinfo("Check-In Registered", "You have successfully clocked in for today.")
            self.load_attendance()
        except Exception as exc:
            messagebox.showerror("Clock Error", str(exc))

    def _handle_check_out(self) -> None:
        try:
            check_out(self.session)
            self._notify_shell_refresh()
            messagebox.showinfo("Check-Out Registered", "You have successfully clocked out for today.")
            self.load_attendance()
        except Exception as exc:
            messagebox.showerror("Clock Error", str(exc))

    def load_attendance(self) -> None:
        """Fetch and display attendance records in structured multi-column table format."""
        self._cancel_att_timer()
        if self.can_manage_attendance and hasattr(self, "att_kpi_labels"):
            try:
                summary = get_daily_summary(self.session)
                self.att_kpi_labels["active"].configure(text=str(summary["total_active_employees"]))
                self.att_kpi_labels["present"].configure(text=str(summary["present"] + summary["half_day"]))
                self.att_kpi_labels["on_leave"].configure(text=str(summary["on_leave"]))
                self.att_kpi_labels["unrecorded"].configure(text=str(summary["unrecorded"]))
            except Exception:
                pass
        elif not self.can_manage_attendance:
            if not (self.session and self.session.employee_id):
                self.clock_status_label.configure(text="Status: No Linked Profile", text_color="#dc3545")
                self.clock_time_label.configure(text="Contact Admin/HR to link your employee profile.")
                self.att_timer_label.configure(text="Working Timer: 00:00:00", text_color=("gray40", "gray70"))
                self.check_in_btn.configure(state="disabled")
                self.check_out_btn.configure(state="disabled")
            else:
                try:
                    today_rec = get_attendance_today(self.session, self.session.employee_id)
                    if not today_rec:
                        self.clock_status_label.configure(text="Status: Not Clocked In", text_color="#dc3545")
                        self.clock_time_label.configure(text="Please clock in to register today's attendance.")
                        self.att_timer_label.configure(text="Working Timer: 00:00:00", text_color=("gray40", "gray70"))
                        self.check_in_btn.configure(state="normal")
                        self.check_out_btn.configure(state="disabled")
                    elif today_rec["check_out"]:
                        self.clock_status_label.configure(text="Status: Checked Out", text_color="#0d6efd")
                        self.clock_time_label.configure(
                            text=f"Clock In: {today_rec['check_in']}  •  Clock Out: {today_rec['check_out']}"
                        )
                        worked_hms = compute_elapsed_hms(today_rec["check_in"], today_rec["check_out"])
                        self.att_timer_label.configure(text=f"Worked Duration: {worked_hms}", text_color="#0d6efd")
                        self.check_in_btn.configure(state="disabled")
                        self.check_out_btn.configure(state="disabled")
                    else:
                        self.clock_status_label.configure(text="Status: Active on Shift", text_color="#198754")
                        self.clock_time_label.configure(text=f"Clocked in at {today_rec['check_in']}")
                        elapsed_hms = compute_elapsed_hms(today_rec["check_in"], None)
                        self.att_timer_label.configure(text=f"Working Timer: {elapsed_hms}", text_color="#198754")
                        self._start_att_timer(today_rec["check_in"])
                        self.check_in_btn.configure(state="disabled")
                        self.check_out_btn.configure(state="normal")
                except Exception:
                    pass

        date_from = (
            self.date_from_entry.get().strip()
            if hasattr(self, "date_from_entry") and self.date_from_entry.get().strip()
            else None
        )
        date_to = (
            self.date_to_entry.get().strip()
            if hasattr(self, "date_to_entry") and self.date_to_entry.get().strip()
            else None
        )
        status = None
        if hasattr(self, "att_filter_status_opt"):
            val = self.att_filter_status_opt.get()
            if val != "All Statuses":
                status = val

        emp_id_filter = None
        if hasattr(self, "att_emp_filter_opt"):
            e_lbl = self.att_emp_filter_opt.get()
            if e_lbl != "All Employees":
                emp_id_filter = self._att_emp_filter_map.get(e_lbl)

        parsed_from = None
        parsed_to = None
        try:
            if date_from:
                parsed_from = datetime.strptime(date_from, "%Y-%m-%d").date()
            if date_to:
                parsed_to = datetime.strptime(date_to, "%Y-%m-%d").date()
            if parsed_from and parsed_to and parsed_from > parsed_to:
                raise ValueError("From Date cannot be later than To Date.")
        except ValueError as exc:
            messagebox.showerror("Invalid Date Filter", f"Please enter valid YYYY-MM-DD dates.\n{exc}")
            return False

        chips = []
        if date_from:
            def _rm_df():
                self.date_from_entry.delete(0, "end")
                self.load_attendance()
            chips.append(("from", f"From: {date_from}", _rm_df))
        if date_to:
            def _rm_dt():
                self.date_to_entry.delete(0, "end")
                self.load_attendance()
            chips.append(("to", f"To: {date_to}", _rm_dt))
        if status:
            def _rm_st():
                self.att_filter_status_opt.set("All Statuses")
                self.load_attendance()
            chips.append(("status", f"Status: {status}", _rm_st))
        if emp_id_filter is not None:
            e_short = self.att_emp_filter_opt.get().split(" (")[0]
            def _rm_emp():
                self.att_emp_filter_opt.set("All Employees")
                self.load_attendance()
            chips.append(("emp", f"Emp: {e_short}", _rm_emp))

        if hasattr(self, "att_filter_popover"):
            self.att_filter_popover.refresh_badge()
        if hasattr(self, "att_active_bar"):
            if chips:
                self.att_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.att_active_bar.set_chips(chips)

        try:
            records = list_attendance(
                self.session,
                employee_id=emp_id_filter,
                date_from=date_from,
                date_to=date_to,
                status=status,
            )
            emp_q = (
                self.att_emp_search_entry.get().strip().lower()
                if hasattr(self, "att_emp_search_entry") and self.att_emp_search_entry.get().strip()
                else None
            )
            if emp_q:
                records = [
                    r for r in records
                    if emp_q in (r.get("full_name") or "").lower() or emp_q in (r.get("employee_code") or "").lower()
                ]
            if self.can_manage_attendance and hasattr(self, "corr_req_btn"):
                try:
                    p_cnt = len(list_attendance_correction_requests(self.session, status="Pending"))
                    self.corr_req_btn.configure(text=f"Correction Requests ({p_cnt})")
                except Exception:
                    pass
        except Exception as exc:
            for w in self.att_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.att_list_scroll, text=f"Error loading attendance: {exc}").pack(padx=20, pady=20)
            return

        if self.can_manage_attendance:
            columns = [
                {"label": "ID", "minsize": 46, "weight": 0, "anchor": "center"},
                {"label": "Date", "minsize": 86, "weight": 0, "anchor": "center"},
                {"label": "Employee", "minsize": 150, "weight": 2, "anchor": "w"},
                {"label": "Department", "minsize": 130, "weight": 2, "anchor": "w"},
                {"label": "Check-In", "minsize": 78, "weight": 0, "anchor": "center"},
                {"label": "Check-Out", "minsize": 78, "weight": 0, "anchor": "center"},
                {"label": "Total Hours", "minsize": 86, "weight": 0, "anchor": "center"},
                {"label": "Notes", "minsize": 140, "weight": 2, "anchor": "w"},
                {"label": "Status", "minsize": 84, "weight": 0, "anchor": "center"},
                {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
            ]
        else:
            columns = [
                {"label": "Date", "minsize": 92, "weight": 0, "anchor": "center"},
                {"label": "Check-In", "minsize": 84, "weight": 0, "anchor": "center"},
                {"label": "Check-Out", "minsize": 84, "weight": 0, "anchor": "center"},
                {"label": "Total Hours", "minsize": 92, "weight": 0, "anchor": "center"},
                {"label": "Notes", "minsize": 180, "weight": 2, "anchor": "w"},
                {"label": "Status", "minsize": 88, "weight": 0, "anchor": "center"},
            ]
            if self.can_request_att_correction:
                columns.append({"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"})

        color_map = {
            "Present": ("#198754", "white"),
            "Half Day": ("#ffc107", "black"),
            "On Leave": ("#0dcaf0", "black"),
            "Absent": ("#dc3545", "white"),
        }

        rows: List[Dict[str, Any]] = []
        for r in records:
            hours_str = f"{r['total_hours']:.2f} hrs" if r.get("total_hours") is not None else "In Progress"
            bg, fg = color_map.get(r["status"], ("#6c757d", "white"))
            if self.can_manage_attendance:
                row_entry: Dict[str, Any] = {
                    "cells": [
                        {"text": f"#{r['id']}", "bold": True},
                        {"text": r["date"]},
                        {"text": f"{r['full_name']} ({r['employee_code']})", "bold": True, "wraplength": 165},
                        {"text": r["department_name"], "wraplength": 140},
                        {"text": r["check_in"] or "—"},
                        {"text": r["check_out"] or "—"},
                        {"text": hours_str, "bold": True},
                        {"text": r["notes"] or "—", "text_color": ("gray35", "gray70"), "wraplength": 160},
                        {"text": r["status"], "badge_bg": bg, "badge_fg": fg},
                    ]
                }
                row_entry["actions"] = [
                    {
                        "text": "Correct",
                        "width": 68,
                        "command": lambda rec=r: self._open_correction_dialog(rec),
                    }
                ]
            else:
                row_entry = {
                    "cells": [
                        {"text": r["date"], "bold": True},
                        {"text": r["check_in"] or "—"},
                        {"text": r["check_out"] or "—"},
                        {"text": hours_str, "bold": True},
                        {"text": r["notes"] or "—", "text_color": ("gray35", "gray70"), "wraplength": 200},
                        {"text": r["status"], "badge_bg": bg, "badge_fg": fg},
                    ]
                }
                if self.can_request_att_correction:
                    row_entry["actions"] = [
                        {
                            "text": "Request Correction",
                            "width": 136,
                            "fg_color": "#0d6efd",
                            "hover_color": "#0b5ed7",
                            "command": lambda rec=r: self._open_request_correction_dialog(rec),
                        }
                    ]
            rows.append(row_entry)

        render_data_table(
            self.att_list_scroll,
            columns,
            rows,
            "No attendance records found for the selected criteria.",
            cell_padx=7,
            cell_pady=7,
        )

    def _open_correction_dialog(self, r: Dict[str, Any]) -> ctk.CTkToplevel:
        """Open responsive attendance correction modal with scrollable form body and pinned footer buttons."""
        if self._active_correction_dialog is not None:
            try:
                if self._active_correction_dialog.winfo_exists():
                    self._active_correction_dialog.lift()
                    self._active_correction_dialog.focus_force()
                    return self._active_correction_dialog
            except Exception:
                self._active_correction_dialog = None

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Correct Attendance - {r['full_name']} ({r['date']})")
        self._center_dialog(dialog, 460, 540)
        dialog.minsize(420, 440)
        dialog.resizable(True, True)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        self._active_correction_dialog = dialog

        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        form_scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        form_scroll.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 4))
        form_scroll.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            form_scroll,
            text="Correct Attendance",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(2, 4))
        ctk.CTkLabel(
            form_scroll,
            text=f"Employee: {r['full_name']} ({r['employee_code']})",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 2))
        ctk.CTkLabel(
            form_scroll,
            text=f"Attendance Date: {r['date']} (Read-only)  •  Record #{r['id']}",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 12))

        ctk.CTkLabel(form_scroll, text="Attendance Status *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", padx=8, pady=(0, 3)
        )
        status_dropdown = ctk.CTkOptionMenu(form_scroll, values=["Present", "Absent", "Half Day", "On Leave"])
        status_dropdown.set(r["status"])
        status_dropdown.pack(fill="x", padx=8, pady=(0, 10))

        ctk.CTkLabel(
            form_scroll,
            text="Check-In Time (HH:MM:SS)",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 3))
        in_entry = ctk.CTkEntry(form_scroll, placeholder_text="09:00:00")
        if r.get("check_in"):
            in_entry.insert(0, r["check_in"])
        in_entry.pack(fill="x", padx=8, pady=(0, 10))

        ctk.CTkLabel(
            form_scroll,
            text="Check-Out Time (HH:MM:SS)",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 3))
        out_entry = ctk.CTkEntry(form_scroll, placeholder_text="18:00:00")
        if r.get("check_out"):
            out_entry.insert(0, r["check_out"])
        out_entry.pack(fill="x", padx=8, pady=(0, 10))

        ctk.CTkLabel(
            form_scroll,
            text="Correction Reason *",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 3))
        notes_entry = ctk.CTkEntry(form_scroll, placeholder_text="e.g. Approved shift adjustment (required)")
        if r.get("notes"):
            notes_entry.insert(0, r["notes"])
        notes_entry.pack(fill="x", padx=8, pady=(0, 8))

        err_label = ctk.CTkLabel(
            dialog,
            text="",
            text_color="#ef4444",
            font=ctk.CTkFont(size=11, weight="bold"),
            wraplength=410,
            anchor="w",
            justify="left",
        )
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(2, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=58)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)

        submit_state = {"in_progress": False}

        def cancel(_event=None) -> str:
            self._active_correction_dialog = None
            if dialog.winfo_exists():
                dialog.destroy()
            return "break"

        def save(_event=None) -> str:
            if submit_state["in_progress"]:
                return "break"
            submit_state["in_progress"] = True
            err_label.configure(text="")
            save_btn.configure(state="disabled")
            try:
                correct_attendance(
                    self.session,
                    r["id"],
                    check_in_time=in_entry.get().strip() or None,
                    check_out_time=out_entry.get().strip() or None,
                    status=status_dropdown.get(),
                    notes=notes_entry.get().strip() or None,
                )
                self._active_correction_dialog = None
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_attendance()
                messagebox.showinfo(
                    "Attendance Corrected",
                    f"Attendance record #{r['id']} for {r['full_name']} has been updated and logged.",
                )
            except Exception as exc:
                submit_state["in_progress"] = False
                if dialog.winfo_exists():
                    save_btn.configure(state="normal")
                    err_label.configure(text=str(exc))
            return "break"

        cancel_btn = ctk.CTkButton(
            footer,
            text="Cancel",
            fg_color="gray45",
            hover_color="gray35",
            height=34,
            command=cancel,
        )
        cancel_btn.grid(row=0, column=0, sticky="ew", padx=(18, 6), pady=12)

        save_btn = ctk.CTkButton(
            footer,
            text="Save Correction",
            fg_color="#198754",
            hover_color="#157347",
            height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=save,
        )
        save_btn.grid(row=0, column=1, sticky="ew", padx=(6, 18), pady=12)

        dialog.bind("<Return>", save)
        dialog.bind("<KP_Enter>", save)
        dialog.bind("<Escape>", cancel)
        dialog.protocol("WM_DELETE_WINDOW", cancel)

        dialog.form_scroll = form_scroll
        dialog.status_dropdown = status_dropdown
        dialog.in_entry = in_entry
        dialog.out_entry = out_entry
        dialog.notes_entry = notes_entry
        dialog.err_label = err_label
        dialog.footer_frame = footer
        dialog.cancel_btn = cancel_btn
        dialog.save_btn = save_btn
        dialog.save_action = save
        dialog.cancel_action = cancel

        in_entry.focus_set()
        return dialog

    def _open_request_correction_dialog(self, r: Dict[str, Any]) -> ctk.CTkToplevel:
        """Employee self-service form to submit a Pending attendance correction request."""
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Request Attendance Correction — {r['date']}")
        self._center_dialog(dialog, 450, 440)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_columnconfigure(0, weight=1)

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            scroll,
            text=f"Attendance Date: {r['date']} (Current: {r['status']} | In: {r['check_in'] or '-'} | Out: {r['check_out'] or '-'})",
            font=ctk.CTkFont(size=11, weight="bold"),
            wraplength=390,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(scroll, text="Requested Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        status_opt = ctk.CTkOptionMenu(scroll, values=["Present", "Half Day", "Absent", "On Leave"])
        status_opt.set(r["status"])
        status_opt.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Requested Check-In (HH:MM:SS)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        in_e = ctk.CTkEntry(scroll, placeholder_text="09:00:00")
        if r.get("check_in"):
            in_e.insert(0, r["check_in"])
        in_e.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Requested Check-Out (HH:MM:SS)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        out_e = ctk.CTkEntry(scroll, placeholder_text="18:00:00")
        if r.get("check_out"):
            out_e.insert(0, r["check_out"])
        out_e.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Explanation / Reason *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        reason_e = ctk.CTkEntry(scroll, placeholder_text="Explain why correction is requested")
        reason_e.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11), wraplength=390)
        err_lbl.pack(fill="x", pady=(0, 4))

        def submit():
            try:
                submit_attendance_correction_request(
                    self.session,
                    r["id"],
                    requested_status=status_opt.get(),
                    requested_check_in=in_e.get().strip() or None,
                    requested_check_out=out_e.get().strip() or None,
                    reason=reason_e.get().strip(),
                )
                dialog.destroy()
                self._notify_shell_refresh()
                messagebox.showinfo("Request Submitted", "Your attendance correction request is Pending HR/Admin review.")
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        footer = ctk.CTkFrame(dialog, fg_color=("gray90", "gray16"))
        footer.grid(row=1, column=0, sticky="ew", padx=16, pady=(6, 14))
        ctk.CTkButton(footer, text="Cancel", fg_color="gray50", width=120, command=dialog.destroy).pack(side="left", padx=6, pady=8)
        ctk.CTkButton(footer, text="Submit Request", fg_color="#0d6efd", width=150, command=submit).pack(side="right", padx=6, pady=8)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _open_correction_requests_dialog(self) -> ctk.CTkToplevel:
        """View Pending & reviewed attendance correction requests (Approve/Reject for Admin/HR)."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Attendance Correction Requests")
        self._center_dialog(dialog, 820, 480)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(1, weight=1)
        dialog.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            dialog,
            text="Attendance Correction Requests (Pending First)",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))

        scroll = ctk.CTkScrollableFrame(dialog, fg_color=("gray95", "gray14"), corner_radius=8)
        scroll.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))

        def render_reqs():
            reqs = list_attendance_correction_requests(self.session)
            cols = [
                {"label": "Req ID", "minsize": 56, "weight": 0, "anchor": "center"},
                {"label": "Date", "minsize": 84, "weight": 0, "anchor": "center"},
                {"label": "Employee", "minsize": 140, "weight": 1, "anchor": "w"},
                {"label": "Requested Change", "minsize": 170, "weight": 2, "anchor": "w"},
                {"label": "Reason / Remarks", "minsize": 170, "weight": 2, "anchor": "w"},
                {"label": "Status", "minsize": 78, "weight": 0, "anchor": "center"},
                {"label": "Actions", "minsize": 140 if self.can_manage_attendance else 80, "weight": 0, "anchor": "center"},
            ]
            st_pal = {"Pending": ("#ffc107", "black"), "Approved": ("#198754", "white"), "Rejected": ("#dc3545", "white")}
            r_rows = []
            for rq in reqs:
                bg, fg = st_pal.get(rq["status"], ("#6c757d", "white"))
                chg = f"{rq['requested_status']} ({rq['requested_check_in'] or '-'} -> {rq['requested_check_out'] or '-'})"
                txt = rq["reason"]
                if rq.get("reviewer_remarks"):
                    txt += f" | Review: {rq['reviewer_remarks']}"
                acts = None
                if self.can_manage_attendance and rq["status"] == "Pending":
                    acts = [
                        {
                            "text": "Approve",
                            "width": 66,
                            "fg_color": "#198754",
                            "hover_color": "#157347",
                            "command": lambda rid=rq["id"]: _decide(rid, True),
                        },
                        {
                            "text": "Reject",
                            "width": 60,
                            "fg_color": "#dc3545",
                            "hover_color": "#bd2130",
                            "command": lambda rid=rq["id"]: _prompt_reject(rid),
                        },
                    ]
                r_rows.append(
                    {
                        "cells": [
                            {"text": f"#{rq['id']}", "bold": True},
                            {"text": rq["attendance_date"]},
                            {"text": f"{rq['full_name']} ({rq['employee_code']})", "wraplength": 145},
                            {"text": chg, "wraplength": 175},
                            {"text": txt, "wraplength": 180},
                            {"text": rq["status"], "badge_bg": bg, "badge_fg": fg},
                            {"text": rq["reviewer_name"] or "—" if not acts else ""},
                        ],
                        "actions": acts,
                    }
                )
            render_data_table(scroll, cols, r_rows, "No attendance correction requests submitted.", cell_padx=6, cell_pady=6)

        def _decide(rid: int, approve: bool, remarks: str = ""):
            try:
                decide_attendance_correction_request(self.session, rid, approve, reviewer_remarks=remarks)
                render_reqs()
                self.load_attendance()
                self._notify_shell_refresh()
            except Exception as exc:
                messagebox.showerror("Decision Error", str(exc))

        def _prompt_reject(rid: int):
            p = ctk.CTkToplevel(dialog)
            p.title(f"Reject Correction #{rid}")
            self._center_dialog(p, 380, 190)
            p.grab_set()
            ctk.CTkLabel(p, text="Rejection Reason *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=16, pady=(14, 4))
            re_e = ctk.CTkEntry(p, placeholder_text="Enter clear reason")
            re_e.pack(fill="x", padx=16, pady=(0, 10))
            def go():
                _decide(rid, False, re_e.get().strip())
                p.destroy()
            ctk.CTkButton(p, text="Confirm Reject", fg_color="#dc3545", command=go).pack(pady=6)

        render_reqs()
        ctk.CTkButton(dialog, text="Close", width=105, command=dialog.destroy).grid(row=2, column=0, pady=(4, 12))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _setup_leave_tab(self) -> None:
        self.tab_leave.grid_rowconfigure(2, weight=1)
        self.tab_leave.grid_columnconfigure(0, weight=1)

        self.leave_upper_frame = ctk.CTkFrame(self.tab_leave, fg_color="transparent")
        self.leave_upper_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.leave_upper_frame.grid_columnconfigure(0, weight=1)

        if not self.can_manage_leave and self.session and self.session.employee_id:
            self._render_leave_balance_cards()

        action_bar = ctk.CTkFrame(self.leave_upper_frame, fg_color="transparent")
        action_bar.pack(fill="x", pady=(2, 0))
        action_bar.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(action_bar, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w")
        self.leave_search_entry = ctk.CTkEntry(
            left_box,
            placeholder_text="Search employee or reason..." if self.can_manage_leave else "Search leave type or reason...",
            width=250,
        )
        self.leave_search_entry.pack(side="left", padx=(0, 6))
        self.leave_search_entry.bind("<Return>", lambda _e: self.load_leaves())
        ctk.CTkButton(left_box, text="Search", width=74, command=self.load_leaves).pack(side="left")

        right_tools = ctk.CTkFrame(action_bar, fg_color="transparent")
        right_tools.grid(row=0, column=1, sticky="e")

        def _count_leave_filters() -> int:
            cnt = 0
            if self.leave_date_from_entry.get().strip():
                cnt += 1
            if self.leave_date_to_entry.get().strip():
                cnt += 1
            if self.leave_type_filter_opt.get() != "All Types":
                cnt += 1
            if self.leave_status_filter_opt.get() != "All Statuses":
                cnt += 1
            if self.can_manage_leave and hasattr(self, "leave_emp_filter_opt") and self.leave_emp_filter_opt.get() != "All Employees":
                cnt += 1
            return cnt

        def _snap_leave() -> None:
            self._leave_filter_snap = {
                "from": self.leave_date_from_entry.get(),
                "to": self.leave_date_to_entry.get(),
                "type": self.leave_type_filter_opt.get(),
                "status": self.leave_status_filter_opt.get(),
                "emp": self.leave_emp_filter_opt.get() if hasattr(self, "leave_emp_filter_opt") else "All Employees",
            }

        def _restore_leave() -> None:
            if not self._leave_filter_snap:
                return
            self.leave_date_from_entry.delete(0, "end")
            self.leave_date_from_entry.insert(0, self._leave_filter_snap.get("from", ""))
            self.leave_date_to_entry.delete(0, "end")
            self.leave_date_to_entry.insert(0, self._leave_filter_snap.get("to", ""))
            self.leave_type_filter_opt.set(self._leave_filter_snap.get("type", "All Types"))
            self.leave_status_filter_opt.set(self._leave_filter_snap.get("status", "All Statuses"))
            if hasattr(self, "leave_emp_filter_opt"):
                self.leave_emp_filter_opt.set(self._leave_filter_snap.get("emp", "All Employees"))

        def _clear_leave_filter() -> None:
            self.leave_date_from_entry.delete(0, "end")
            self.leave_date_to_entry.delete(0, "end")
            self.leave_type_filter_opt.set("All Types")
            self.leave_status_filter_opt.set("All Statuses")
            if hasattr(self, "leave_emp_filter_opt"):
                self.leave_emp_filter_opt.set("All Employees")
            self.load_leaves()

        self.leave_filter_popover = FilterOverlayPopover(
            button_parent=right_tools,
            overlay_parent=self.tab_leave,
            title="Filter Options",
            on_apply=self.load_leaves,
            on_clear=_clear_leave_filter,
            count_active=_count_leave_filters,
            panel_width=310,
            scrollable=True,
            body_max_height=250,
            on_open=_snap_leave,
            on_cancel=_restore_leave,
        )
        self.leave_filter_popover.button.pack(side="left", padx=(0, 8 if self.can_apply_leave else 0))

        pop_l = self.leave_filter_popover.body
        ctk.CTkLabel(pop_l, text="From Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.leave_date_from_entry = ctk.CTkEntry(pop_l, placeholder_text="YYYY-MM-DD")
        self.leave_date_from_entry.pack(fill="x", pady=(0, 6))
        self.leave_date_from_entry.bind("<Return>", lambda _e: self.leave_filter_popover._handle_apply())

        ctk.CTkLabel(pop_l, text="To Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.leave_date_to_entry = ctk.CTkEntry(pop_l, placeholder_text="YYYY-MM-DD")
        self.leave_date_to_entry.pack(fill="x", pady=(0, 6))
        self.leave_date_to_entry.bind("<Return>", lambda _e: self.leave_filter_popover._handle_apply())

        ctk.CTkLabel(pop_l, text="Leave Type", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.leave_type_filter_opt = ctk.CTkOptionMenu(
            pop_l,
            values=["All Types"] + [format_leave_type_label(t) for t in LEAVE_TYPES],
            width=260,
        )
        self.leave_type_filter_opt.set("All Types")
        self.leave_type_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_l, text="Leave Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.leave_status_filter_opt = ctk.CTkOptionMenu(
            pop_l,
            values=["All Statuses", "Pending", "Approved", "Rejected", "Cancelled"],
            width=260,
        )
        self.leave_status_filter_opt.set("All Statuses")
        self.leave_status_filter_opt.pack(fill="x", pady=(0, 6))

        if self.can_manage_leave:
            emps = list_employees(self.session)
            self._leave_emp_filter_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in emps}
            ctk.CTkLabel(pop_l, text="Employee", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
                fill="x", pady=(0, 2)
            )
            self.leave_emp_filter_opt = ctk.CTkOptionMenu(
                pop_l,
                values=["All Employees"] + list(self._leave_emp_filter_map.keys()),
                width=260,
            )
            self.leave_emp_filter_opt.set("All Employees")
            self.leave_emp_filter_opt.pack(fill="x", pady=(0, 4))

        if self.can_apply_leave:
            self.apply_leave_btn = ctk.CTkButton(
                right_tools,
                text="+ Apply for Leave",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_apply_leave_dialog,
            )
            self.apply_leave_btn.pack(side="left")

        self.leave_active_bar = ActiveFilterSummaryBar(self.tab_leave)

        self.leave_list_scroll = ctk.CTkScrollableFrame(self.tab_leave, fg_color=("gray95", "gray14"), corner_radius=8)
        self.leave_list_scroll.grid(row=2, column=0, sticky="nsew")

    def _render_leave_balance_cards(self) -> None:
        try:
            balances = get_leave_balances(self.session, self.session.employee_id)
        except Exception:
            return

        bal_box = ctk.CTkFrame(self.leave_upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
        bal_box.pack(fill="x", pady=(0, 6))

        for l_type, data in list(balances.items())[:3]:
            sub = ctk.CTkFrame(bal_box, fg_color="transparent")
            sub.pack(side="left", expand=True, fill="both", padx=12, pady=8)
            ctk.CTkLabel(
                sub,
                text=format_leave_type_label(l_type).upper(),
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color=("gray50", "gray55"),
            ).pack(anchor="w")
            ctk.CTkLabel(sub, text=f"{data['remaining']} Days", font=ctk.CTkFont(size=16, weight="bold"), text_color="#198754").pack(
                anchor="w"
            )
            ctk.CTkLabel(
                sub,
                text=f"{data['used']} Used / {data['entitled']} Total",
                font=ctk.CTkFont(size=10),
                text_color=("gray40", "gray60"),
            ).pack(anchor="w")

    def load_leaves(self) -> Any:
        """Fetch and render leave requests in structured multi-column table format."""
        status_val = None
        if hasattr(self, "leave_status_filter_opt"):
            val = self.leave_status_filter_opt.get()
            if val != "All Statuses":
                status_val = val

        l_from = self.leave_date_from_entry.get().strip() if hasattr(self, "leave_date_from_entry") and self.leave_date_from_entry.get().strip() else None
        l_to = self.leave_date_to_entry.get().strip() if hasattr(self, "leave_date_to_entry") and self.leave_date_to_entry.get().strip() else None
        l_type_raw = self.leave_type_filter_opt.get() if hasattr(self, "leave_type_filter_opt") else "All Types"
        l_type = None if l_type_raw == "All Types" else l_type_raw
        l_emp_id = None
        if self.can_manage_leave and hasattr(self, "leave_emp_filter_opt"):
            e_lbl = self.leave_emp_filter_opt.get()
            if e_lbl != "All Employees":
                l_emp_id = self._leave_emp_filter_map.get(e_lbl)

        try:
            f_dt = datetime.strptime(l_from, "%Y-%m-%d").date() if l_from else None
            t_dt = datetime.strptime(l_to, "%Y-%m-%d").date() if l_to else None
            if f_dt and t_dt and f_dt > t_dt:
                raise ValueError("From Date cannot be later than To Date.")
        except ValueError as exc:
            messagebox.showerror("Invalid Leave Date Filter", f"Please enter valid YYYY-MM-DD dates.\n{exc}")
            return False

        chips = []
        if l_from:
            def _rm_lf():
                self.leave_date_from_entry.delete(0, "end")
                self.load_leaves()
            chips.append(("from", f"From: {l_from}", _rm_lf))
        if l_to:
            def _rm_lt():
                self.leave_date_to_entry.delete(0, "end")
                self.load_leaves()
            chips.append(("to", f"To: {l_to}", _rm_lt))
        if l_type:
            def _rm_lty():
                self.leave_type_filter_opt.set("All Types")
                self.load_leaves()
            chips.append(("type", f"Type: {l_type}", _rm_lty))
        if status_val:
            def _rm_lst():
                self.leave_status_filter_opt.set("All Statuses")
                self.load_leaves()
            chips.append(("status", f"Status: {status_val}", _rm_lst))
        if l_emp_id is not None:
            e_short = self.leave_emp_filter_opt.get().split(" (")[0]
            def _rm_lemp():
                self.leave_emp_filter_opt.set("All Employees")
                self.load_leaves()
            chips.append(("emp", f"Emp: {e_short}", _rm_lemp))

        if hasattr(self, "leave_filter_popover"):
            self.leave_filter_popover.refresh_badge()
        if hasattr(self, "leave_active_bar"):
            if chips:
                self.leave_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.leave_active_bar.set_chips(chips)

        try:
            leaves = list_leaves(
                self.session,
                employee_id=l_emp_id,
                status=status_val,
                date_from=l_from,
                date_to=l_to,
                leave_type=l_type,
            )
            q = self.leave_search_entry.get().strip().lower() if hasattr(self, "leave_search_entry") and self.leave_search_entry.get().strip() else None
            if q:
                leaves = [
                    lv for lv in leaves
                    if q in (lv.get("full_name") or "").lower()
                    or q in (lv.get("employee_code") or "").lower()
                    or q in (lv.get("leave_type") or "").lower()
                    or q in (lv.get("reason") or "").lower()
                ]
        except Exception as exc:
            for w in self.leave_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.leave_list_scroll, text=f"Error loading leaves: {exc}").pack(padx=20, pady=20)
            return

        columns = [
            {"label": "ID", "minsize": 46, "weight": 0, "anchor": "center"},
            {"label": "Employee", "minsize": 145, "weight": 2, "anchor": "w"},
            {"label": "Leave Type", "minsize": 135, "weight": 1, "anchor": "w"},
            {"label": "Dates", "minsize": 145, "weight": 1, "anchor": "center"},
            {"label": "Days", "minsize": 54, "weight": 0, "anchor": "center"},
            {"label": "Reason", "minsize": 150, "weight": 2, "anchor": "w"},
            {"label": "Review / Remarks", "minsize": 165, "weight": 2, "anchor": "w"},
            {"label": "Status", "minsize": 82, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
        ]

        color_map = {
            "Pending": ("#ffc107", "black"),
            "Approved": ("#198754", "white"),
            "Rejected": ("#dc3545", "white"),
            "Cancelled": ("#6c757d", "white"),
        }

        rows: List[Dict[str, Any]] = []
        for lv in leaves:
            leave_label = lv.get("leave_type_label") or format_leave_type_label(lv["leave_type"])
            bg, fg = color_map.get(lv["status"], ("#6c757d", "white"))

            review_parts = []
            if lv["status"] != "Pending" and lv.get("approved_by_name"):
                review_parts.append(f"By {lv['approved_by_name']}")
            if lv.get("rejection_reason"):
                review_parts.append(lv["rejection_reason"])
            review_text = " — ".join(review_parts) if review_parts else "—"
            remark_color = ("#dc3545", "#ff6b6b") if lv["status"] == "Rejected" else ("gray35", "gray70")

            actions: List[Dict[str, Any]] = []
            if self.can_manage_leave and lv["status"] == "Pending":
                actions = [
                    {
                        "text": "Approve",
                        "width": 62,
                        "fg_color": "#198754",
                        "hover_color": "#157347",
                        "command": lambda l_id=lv["id"]: self._handle_approve(l_id),
                    },
                    {
                        "text": "Reject",
                        "width": 58,
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "command": lambda l_id=lv["id"]: self._open_reject_dialog(l_id),
                    },
                ]
            elif not self.can_manage_leave and lv["status"] == "Pending":
                actions = [
                    {
                        "text": "Cancel",
                        "width": 72,
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "command": lambda l_id=lv["id"]: self._handle_cancel(l_id),
                    }
                ]
            else:
                actions = [
                    {
                        "text": "Details",
                        "width": 68,
                        "fg_color": "#495057",
                        "hover_color": "#343a40",
                        "command": lambda rec=lv: self._open_leave_details_dialog(rec),
                    }
                ]

            row_entry: Dict[str, Any] = {
                "cells": [
                    {"text": f"#{lv['id']}", "bold": True},
                    {"text": f"{lv['full_name']} ({lv['employee_code']})", "bold": True, "wraplength": 160},
                    {"text": leave_label, "wraplength": 140},
                    {"text": f"{lv['start_date']} → {lv['end_date']}"},
                    {"text": str(lv["days"]), "bold": True},
                    {"text": lv["reason"], "wraplength": 170},
                    {"text": review_text, "text_color": remark_color, "wraplength": 180},
                    {"text": lv["status"], "badge_bg": bg, "badge_fg": fg},
                    {"text": "—" if not actions else ""},
                ],
                "actions": actions or None,
            }
            rows.append(row_entry)

        render_data_table(
            self.leave_list_scroll,
            columns,
            rows,
            "No leave applications found matching current criteria.",
            cell_padx=6,
            cell_pady=7,
        )

    def _open_leave_details_dialog(self, lv: Dict[str, Any]) -> None:
        """Display read-only leave decision and audit summary for reviewed/historical requests."""
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Leave Details - #{lv['id']}")
        self._center_dialog(dialog, 440, 360)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

        box = ctk.CTkFrame(dialog, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=20, pady=16)

        leave_label = lv.get("leave_type_label") or format_leave_type_label(lv["leave_type"])
        bal_str = "N/A"
        try:
            bmap = get_leave_balances(self.session, lv["employee_id"])
            if lv["leave_type"] in bmap:
                binfo = bmap[lv["leave_type"]]
                bal_str = f"{binfo['remaining']} / {binfo['quota']} days left"
        except Exception:
            pass
        details = [
            ("Request ID", f"#{lv['id']}"),
            ("Employee", f"{lv['full_name']} ({lv['employee_code']})"),
            ("Leave Type", leave_label),
            ("Remaining Balance", bal_str),
            ("Period", f"{lv['start_date']} to {lv['end_date']} ({lv['days']} days)"),
            ("Status", lv["status"]),
            ("Reason", lv["reason"]),
            ("Reviewed By", lv.get("approved_by_name") or "Recorded Sample / Pending"),
            ("Review Remarks", lv.get("rejection_reason") or "—"),
        ]
        for label, value in details:
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=f"{label}:", width=115, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
            ctk.CTkLabel(row, text=str(value), anchor="w", wraplength=275, justify="left", font=ctk.CTkFont(size=11)).pack(
                side="left", fill="x", expand=True
            )

        ctk.CTkButton(box, text="Close", width=100, command=dialog.destroy).pack(pady=(14, 0))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def _open_apply_leave_dialog(self) -> Optional[ctk.CTkToplevel]:
        """Employee-only leave application modal strictly bound to authenticated linked profile."""
        if not self.can_apply_leave or not self.session or self.session.role != "Employee":
            messagebox.showerror("Access Denied", "Only Employees may submit leave applications.")
            return None
        if not self.session.employee_id:
            messagebox.showerror(
                "Profile Required",
                "Your user account is not linked to an employee profile. Contact an Administrator.",
            )
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title("Apply for Leave")
        self._center_dialog(dialog, 450, 500)
        dialog.minsize(420, 440)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 4))

        ctk.CTkLabel(
            scroll,
            text=f"Applicant: {self.session.username} (Employee ID #{self.session.employee_id})",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(2, 10))

        display_leave_types = [format_leave_type_label(t) for t in LEAVE_TYPES]
        ctk.CTkLabel(scroll, text="Leave Type *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=8, pady=(0, 2))
        type_dropdown = ctk.CTkOptionMenu(scroll, values=display_leave_types)
        type_dropdown.pack(fill="x", padx=8, pady=(0, 8))

        ctk.CTkLabel(scroll, text="Start Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=8, pady=(0, 2))
        start_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        start_entry.pack(fill="x", padx=8, pady=(0, 8))

        ctk.CTkLabel(scroll, text="End Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=8, pady=(0, 2))
        end_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        end_entry.pack(fill="x", padx=8, pady=(0, 8))

        ctk.CTkLabel(scroll, text="Reason *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=8, pady=(0, 2))
        reason_entry = ctk.CTkTextbox(scroll, height=85)
        reason_entry.pack(fill="x", padx=8, pady=(0, 8))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#ef4444", font=ctk.CTkFont(size=11, weight="bold"), wraplength=400, anchor="w")
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(2, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=58)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)

        submit_state = {"in_progress": False}

        def submit(_event=None):
            if submit_state["in_progress"]:
                return
            submit_state["in_progress"] = True
            submit_btn.configure(state="disabled")
            err_label.configure(text="")
            l_type = parse_leave_type_label(type_dropdown.get())
            s_date = start_entry.get().strip()
            e_date = end_entry.get().strip()
            reason = reason_entry.get("1.0", "end").strip()
            try:
                apply_leave(
                    self.session,
                    leave_type=l_type,
                    start_date=s_date,
                    end_date=e_date,
                    reason=reason,
                )
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_leaves()
                self._notify_shell_refresh()
                messagebox.showinfo("Leave Submitted", "Your leave request has been submitted with status Pending.")
            except Exception as exc:
                submit_state["in_progress"] = False
                if dialog.winfo_exists():
                    submit_btn.configure(state="normal")
                    err_label.configure(text=str(exc))

        cancel_btn = ctk.CTkButton(footer, text="Cancel", fg_color="gray45", hover_color="gray35", height=34, command=dialog.destroy)
        cancel_btn.grid(row=0, column=0, sticky="ew", padx=(18, 6), pady=12)

        submit_btn = ctk.CTkButton(
            footer,
            text="Submit Leave Application",
            fg_color="#198754",
            hover_color="#157347",
            height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=submit,
        )
        submit_btn.grid(row=0, column=1, sticky="ew", padx=(6, 18), pady=12)

        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _handle_approve(self, leave_id: int) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("Approve Leave Application")
        self._center_dialog(dialog, 400, 260)
        dialog.minsize(360, 230)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        body = ctk.CTkFrame(dialog, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=20, pady=(16, 4))
        ctk.CTkLabel(body, text="Approval Remarks *", font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", pady=(0, 4))
        remarks_entry = ctk.CTkEntry(body, placeholder_text="Approval remarks")
        remarks_entry.insert(0, "Approved by supervisor")
        remarks_entry.pack(fill="x", pady=(0, 8))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#ef4444", font=ctk.CTkFont(size=11, weight="bold"), wraplength=360, anchor="w")
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=54)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)
        state = {"in_progress": False}

        def confirm(_event=None):
            if state["in_progress"]:
                return
            remarks_text = remarks_entry.get().strip()
            if not remarks_text:
                err_label.configure(text="Approval remarks cannot be blank.")
                return
            state["in_progress"] = True
            confirm_btn.configure(state="disabled")
            try:
                approve_leave(self.session, leave_id, remarks=remarks_text)
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_leaves()
                self._notify_shell_refresh()
            except Exception as exc:
                state["in_progress"] = False
                if dialog.winfo_exists():
                    confirm_btn.configure(state="normal")
                    err_label.configure(text=str(exc))

        ctk.CTkButton(footer, text="Cancel", fg_color="gray45", command=dialog.destroy).grid(row=0, column=0, sticky="ew", padx=(16, 6), pady=10)
        confirm_btn = ctk.CTkButton(
            footer, text="Confirm Approval", fg_color="#198754", hover_color="#157347", font=ctk.CTkFont(size=12, weight="bold"), command=confirm
        )
        confirm_btn.grid(row=0, column=1, sticky="ew", padx=(6, 16), pady=10)
        dialog.bind("<Return>", confirm)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def _open_reject_dialog(self, leave_id: int) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("Reject Leave Application")
        self._center_dialog(dialog, 400, 260)
        dialog.minsize(360, 230)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        body = ctk.CTkFrame(dialog, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=20, pady=(16, 4))
        ctk.CTkLabel(body, text="Rejection Remarks *", font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", pady=(0, 4))
        reason_entry = ctk.CTkEntry(body, placeholder_text="Specify reason for denial (required)...")
        reason_entry.pack(fill="x", pady=(0, 8))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#ef4444", font=ctk.CTkFont(size=11, weight="bold"), wraplength=360, anchor="w")
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=54)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)
        state = {"in_progress": False}

        def reject(_event=None):
            if state["in_progress"]:
                return
            text = reason_entry.get().strip()
            if len(text) < 3:
                err_label.configure(text="Meaningful rejection reason is required (minimum 3 characters).")
                return
            state["in_progress"] = True
            reject_btn.configure(state="disabled")
            try:
                reject_leave(self.session, leave_id, rejection_reason=text)
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_leaves()
                self._notify_shell_refresh()
            except Exception as exc:
                state["in_progress"] = False
                if dialog.winfo_exists():
                    reject_btn.configure(state="normal")
                    err_label.configure(text=str(exc))

        ctk.CTkButton(footer, text="Cancel", fg_color="gray45", command=dialog.destroy).grid(row=0, column=0, sticky="ew", padx=(16, 6), pady=10)
        reject_btn = ctk.CTkButton(
            footer, text="Confirm Rejection", fg_color="#dc3545", hover_color="#bd2130", font=ctk.CTkFont(size=12, weight="bold"), command=reject
        )
        reject_btn.grid(row=0, column=1, sticky="ew", padx=(6, 16), pady=10)
        dialog.bind("<Return>", reject)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def _handle_cancel(self, leave_id: int) -> None:
        if messagebox.askyesno("Cancel Request", "Are you sure you want to cancel this leave application?"):
            try:
                cancel_leave(self.session, leave_id)
                self.load_leaves()
                self._notify_shell_refresh()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))

    # =========================================================================
