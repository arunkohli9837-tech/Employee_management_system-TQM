"""
Attendance Management Page for Employee Management System.

Implements Module 3:
- Dual-mode interface tailored to user role:
  * Employee: Personal daily Check-In / Check-Out controls, today's status card, personal history log
  * Admin / HR: Live daily summary KPIs, date filtering, full attendance roster, correction dialog
- Validated state transitions and accurate clock timings
"""

from datetime import date, datetime
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.attendance_service import (
    AttendanceValidationError,
    check_in,
    check_out,
    correct_attendance,
    get_attendance_today,
    get_daily_summary,
    list_attendance,
)
from app.services.employee_service import list_employees
from app.services.rbac import PERM_ATTENDANCE_MANAGE_ALL, has_permission
from app.services.session import SessionManager, UserSession


class AttendancePage(ctk.CTkFrame):
    """View managing daily staff attendance and personal clock events."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_ATTENDANCE_MANAGE_ALL)

        self._setup_layout()
        self.load_attendance()

    def _setup_layout(self) -> None:
        """Configure page layout."""
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Attendance Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Review organizational daily attendance, missing records, and apply authorized corrections."
            if self.can_manage
            else "Clock in for today's work shift, register check-out, and review personal attendance logs."
        )
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        self.upper_frame = ctk.CTkFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.upper_frame.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))

        if not self.can_manage:
            self._build_employee_clock_panel()
        else:
            self._build_admin_summary_panel()

        self.list_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.list_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def _build_employee_clock_panel(self) -> None:
        """Render personal clock in / clock out buttons and status card."""
        self.upper_frame.grid_columnconfigure((0, 1, 2), weight=1)

        self.status_box = ctk.CTkFrame(self.upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
        self.status_box.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")

        self.clock_status_label = ctk.CTkLabel(
            self.status_box,
            text="Loading status...",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        )
        self.clock_status_label.pack(fill="x", padx=12, pady=(12, 4))

        self.clock_time_label = ctk.CTkLabel(
            self.status_box,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.clock_time_label.pack(fill="x", padx=12, pady=(0, 12))

        btn_box = ctk.CTkFrame(self.upper_frame, fg_color="transparent")
        btn_box.grid(row=0, column=1, columnspan=2, padx=12, pady=12, sticky="e")

        self.check_in_btn = ctk.CTkButton(
            btn_box,
            text="✔ Clock In",
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#198754",
            hover_color="#157347",
            height=40,
            width=130,
            command=self._handle_check_in,
        )
        self.check_in_btn.pack(side="left", padx=6)

        self.check_out_btn = ctk.CTkButton(
            btn_box,
            text="✖ Clock Out",
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            height=40,
            width=130,
            command=self._handle_check_out,
        )
        self.check_out_btn.pack(side="left", padx=6)

    def _build_admin_summary_panel(self) -> None:
        """Render daily KPIs and date/filter controls for Admin and HR Manager."""
        self.upper_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        try:
            summary = get_daily_summary(self.session)
        except Exception:
            summary = {"total_active_employees": 0, "present": 0, "half_day": 0, "on_leave": 0, "unrecorded": 0}

        def add_kpi(col, title, val, color):
            box = ctk.CTkFrame(self.upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
            box.grid(row=0, column=col, padx=6, pady=8, sticky="nsew")
            ctk.CTkLabel(box, text=title, font=ctk.CTkFont(size=10, weight="bold"), text_color=("gray50", "gray55")).pack(padx=8, pady=(8, 1))
            ctk.CTkLabel(box, text=str(val), font=ctk.CTkFont(size=18, weight="bold"), text_color=color).pack(padx=8, pady=(1, 8))

        add_kpi(0, "ACTIVE STAFF", summary["total_active_employees"], "#0d6efd")
        add_kpi(1, "PRESENT TODAY", summary["present"] + summary["half_day"], "#198754")
        add_kpi(2, "ON LEAVE", summary["on_leave"], "#ffc107")
        add_kpi(3, "UNRECORDED / ABSENT", summary["unrecorded"], "#dc3545")

        filter_bar = ctk.CTkFrame(self.upper_frame, fg_color="transparent")
        filter_bar.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(4, 8))

        self.date_from_entry = ctk.CTkEntry(filter_bar, placeholder_text="From: YYYY-MM-DD", width=140)
        self.date_from_entry.pack(side="left", padx=(0, 6))

        self.date_to_entry = ctk.CTkEntry(filter_bar, placeholder_text="To: YYYY-MM-DD", width=140)
        self.date_to_entry.pack(side="left", padx=(0, 6))

        self.filter_status_opt = ctk.CTkOptionMenu(
            filter_bar, values=["All Statuses", "Present", "Absent", "Half Day", "On Leave"], width=130
        )
        self.filter_status_opt.pack(side="left", padx=(0, 6))

        ctk.CTkButton(filter_bar, text="Apply Filter", width=90, command=self.load_attendance).pack(side="left", padx=(0, 6))
        ctk.CTkButton(filter_bar, text="Clear", width=60, fg_color="gray50", command=self._clear_filters).pack(side="left")

    def _clear_filters(self) -> None:
        """Clear filter inputs."""
        if hasattr(self, "date_from_entry"):
            self.date_from_entry.delete(0, "end")
        if hasattr(self, "date_to_entry"):
            self.date_to_entry.delete(0, "end")
        if hasattr(self, "filter_status_opt"):
            self.filter_status_opt.set("All Statuses")
        self.load_attendance()

    def _handle_check_in(self) -> None:
        """Execute employee check-in."""
        try:
            check_in(self.session)
            messagebox.showinfo("Check-In Registered", "You have successfully clocked in for today.")
            self.load_attendance()
        except Exception as exc:
            messagebox.showerror("Clock Error", str(exc))

    def _handle_check_out(self) -> None:
        """Execute employee check-out."""
        try:
            check_out(self.session)
            messagebox.showinfo("Check-Out Registered", "You have successfully clocked out for today.")
            self.load_attendance()
        except Exception as exc:
            messagebox.showerror("Clock Error", str(exc))

    def load_attendance(self) -> None:
        """Fetch and display attendance records."""
        if not self.can_manage and self.session.employee_id:
            try:
                today_rec = get_attendance_today(self.session, self.session.employee_id)
                if not today_rec:
                    self.clock_status_label.configure(text="Status: Not Clocked In", text_color="#dc3545")
                    self.clock_time_label.configure(text="Please clock in to register today's attendance.")
                    self.check_in_btn.configure(state="normal")
                    self.check_out_btn.configure(state="disabled")
                elif today_rec["check_out"]:
                    self.clock_status_label.configure(text="Status: Checked Out", text_color="#0d6efd")
                    self.clock_time_label.configure(
                        text=f"Clock In: {today_rec['check_in']}  •  Clock Out: {today_rec['check_out']}"
                    )
                    self.check_in_btn.configure(state="disabled")
                    self.check_out_btn.configure(state="disabled")
                else:
                    self.clock_status_label.configure(text="Status: Active on Shift", text_color="#198754")
                    self.clock_time_label.configure(text=f"Clocked in at {today_rec['check_in']}")
                    self.check_in_btn.configure(state="disabled")
                    self.check_out_btn.configure(state="normal")
            except Exception:
                pass

        for w in self.list_scroll.winfo_children():
            w.destroy()

        date_from = self.date_from_entry.get().strip() if hasattr(self, "date_from_entry") and self.date_from_entry.get().strip() else None
        date_to = self.date_to_entry.get().strip() if hasattr(self, "date_to_entry") and self.date_to_entry.get().strip() else None
        status = None
        if hasattr(self, "filter_status_opt"):
            val = self.filter_status_opt.get()
            if val != "All Statuses":
                status = val

        try:
            records = list_attendance(self.session, date_from=date_from, date_to=date_to, status=status)
        except Exception as exc:
            ctk.CTkLabel(self.list_scroll, text=f"Error loading attendance: {exc}").pack(padx=20, pady=20)
            return

        if not records:
            ctk.CTkLabel(
                self.list_scroll,
                text="No attendance records found for the selected criteria.",
                font=ctk.CTkFont(size=12),
                text_color=("gray40", "gray60"),
            ).pack(padx=20, pady=30)
            return

        for r in records:
            self._render_attendance_row(r)

    def _render_attendance_row(self, r: Dict[str, Any]) -> None:
        """Render a single attendance record card."""
        row_frame = ctk.CTkFrame(self.list_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        row_frame.pack(fill="x", padx=4, pady=3)
        row_frame.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(row_frame, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w", padx=12, pady=6)

        title_line = ctk.CTkFrame(left_box, fg_color="transparent")
        title_line.pack(fill="x", anchor="w")

        ctk.CTkLabel(
            title_line,
            text=f"ID #{r['id']}  |  {r['date']}  —  {r['full_name']} ({r['employee_code']})",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(side="left")

        color_map = {
            "Present": "#198754",
            "Half Day": "#ffc107",
            "On Leave": "#0dcaf0",
            "Absent": "#dc3545",
        }
        status_color = color_map.get(r["status"], "#6c757d")
        status_pill = ctk.CTkLabel(
            title_line,
            text=f" {r['status']} ",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="black" if r["status"] == "Half Day" else "white",
            fg_color=status_color,
            corner_radius=4,
        )
        status_pill.pack(side="left", padx=8)

        hours_str = f"{r['total_hours']:.2f} hrs" if r.get("total_hours") is not None else "In Progress"
        clock_info = f"In: {r['check_in'] or 'None'}  •  Out: {r['check_out'] or 'None'}  •  Total Hours: {hours_str}"
        notes_info = f"  |  Notes: {r['notes']}" if r["notes"] else ""
        ctk.CTkLabel(
            left_box,
            text=f"{r['department_name']}  |  {clock_info}{notes_info}",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).pack(anchor="w")

        if self.can_manage:
            ctk.CTkButton(
                row_frame,
                text="Correct",
                width=65,
                height=26,
                command=lambda rec=r: self._open_correction_dialog(rec),
            ).grid(row=0, column=1, sticky="e", padx=12, pady=6)

    def _open_correction_dialog(self, r: Dict[str, Any]) -> None:
        """Modal dialog for administrative attendance correction."""
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Correct Attendance - {r['full_name']} ({r['date']})")
        dialog.geometry("400x380")
        dialog.resizable(False, False)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text=f"Employee: {r['full_name']} ({r['employee_code']})", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(16, 2))
        ctk.CTkLabel(dialog, text=f"Date: {r['date']}", font=ctk.CTkFont(size=11), text_color=("gray40", "gray60")).pack(anchor="w", padx=20, pady=(0, 8))

        ctk.CTkLabel(dialog, text="Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        status_dropdown = ctk.CTkOptionMenu(dialog, values=["Present", "Absent", "Half Day", "On Leave"])
        status_dropdown.set(r["status"])
        status_dropdown.pack(fill="x", padx=20, pady=(0, 8))

        ctk.CTkLabel(dialog, text="Check-In Time (HH:MM:SS)", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=20, pady=(0, 2))
        in_entry = ctk.CTkEntry(dialog)
        if r["check_in"]:
            in_entry.insert(0, r["check_in"])
        in_entry.pack(fill="x", padx=20, pady=(0, 8))

        ctk.CTkLabel(dialog, text="Check-Out Time (HH:MM:SS)", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=20, pady=(0, 2))
        out_entry = ctk.CTkEntry(dialog)
        if r["check_out"]:
            out_entry.insert(0, r["check_out"])
        out_entry.pack(fill="x", padx=20, pady=(0, 8))

        ctk.CTkLabel(dialog, text="Correction Remarks", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=20, pady=(0, 2))
        notes_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. Approved adjustment")
        notes_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def save():
            status_val = status_dropdown.get()
            in_val = in_entry.get().strip() or None
            out_val = out_entry.get().strip() or None
            notes_val = notes_entry.get().strip() or None
            try:
                correct_attendance(
                    self.session,
                    r["id"],
                    check_in_time=in_val,
                    check_out_time=out_val,
                    status=status_val,
                    notes=notes_val,
                )
                dialog.destroy()
                self.load_attendance()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Save Correction", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
