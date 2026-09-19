"""
Leave Management Page for Employee Management System.

Implements Module 4:
- Employee: Annual leave balance cards, Leave application modal dialog, Cancel pending leaves
- Admin & HR Manager: Filter applications by status, Approve and Reject workflows with remarks
- Conflict validation and audit recording
"""

from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.employee_service import list_employees
from app.services.leave_service import (
    LEAVE_TYPES,
    LeaveValidationError,
    apply_leave,
    approve_leave,
    cancel_leave,
    format_leave_type_label,
    get_leave_balances,
    list_leaves,
    parse_leave_type_label,
    reject_leave,
)
from app.services.rbac import PERM_LEAVE_MANAGE_ALL, has_permission
from app.services.session import SessionManager, UserSession


class LeavePage(ctk.CTkFrame):
    """View managing employee leave applications and supervisor decisions."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_LEAVE_MANAGE_ALL)

        self._setup_layout()
        self.load_leaves()

    def _setup_layout(self) -> None:
        """Initialize frame layout."""
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Leave Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Review submitted leave applications, examine date conflicts, and authorize or reject requests."
            if self.can_manage
            else "Check annual leave balances, submit vacation or medical leave requests, and monitor approval status."
        )
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        self.upper_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.upper_frame.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
        self.upper_frame.grid_columnconfigure(0, weight=1)

        if not self.can_manage and self.session.employee_id:
            self._render_leave_balance_cards()

        action_bar = ctk.CTkFrame(self.upper_frame, fg_color="transparent")
        action_bar.pack(fill="x", pady=(4, 0))

        if self.can_manage:
            self.status_filter_opt = ctk.CTkOptionMenu(
                action_bar, values=["All Statuses", "Pending", "Approved", "Rejected", "Cancelled"],
                width=140, command=lambda e: self.load_leaves()
            )
            self.status_filter_opt.set("Pending")  # Default to Pending for HR review
            self.status_filter_opt.pack(side="left", padx=(0, 8))

            ctk.CTkButton(action_bar, text="Filter", width=70, command=self.load_leaves).pack(side="left")

        # Apply Leave button available to all authenticated employees/staff
        apply_btn = ctk.CTkButton(
            action_bar,
            text="+ Apply for Leave",
            fg_color="#198754",
            hover_color="#157347",
            command=self._open_apply_leave_dialog,
        )
        apply_btn.pack(side="right")

        self.list_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.list_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def _render_leave_balance_cards(self) -> None:
        """Render personal entitlement balance cards for employee."""
        try:
            balances = get_leave_balances(self.session, self.session.employee_id)
        except Exception:
            return

        bal_box = ctk.CTkFrame(self.upper_frame, fg_color=("gray90", "gray18"), corner_radius=6)
        bal_box.pack(fill="x", pady=(0, 6))

        for idx, (l_type, data) in enumerate(list(balances.items())[:3]):
            sub = ctk.CTkFrame(bal_box, fg_color="transparent")
            sub.pack(side="left", expand=True, fill="both", padx=12, pady=8)
            ctk.CTkLabel(sub, text=format_leave_type_label(l_type).upper(), font=ctk.CTkFont(size=10, weight="bold"), text_color=("gray50", "gray55")).pack(anchor="w")
            ctk.CTkLabel(sub, text=f"{data['remaining']} Days", font=ctk.CTkFont(size=16, weight="bold"), text_color="#198754").pack(anchor="w")
            ctk.CTkLabel(sub, text=f"{data['used']} Used / {data['entitled']} Total", font=ctk.CTkFont(size=10), text_color=("gray40", "gray60")).pack(anchor="w")

    def load_leaves(self) -> None:
        """Fetch and render leave requests."""
        for w in self.list_scroll.winfo_children():
            w.destroy()

        status_val = None
        if hasattr(self, "status_filter_opt"):
            val = self.status_filter_opt.get()
            if val != "All Statuses":
                status_val = val

        try:
            leaves = list_leaves(self.session, status=status_val)
        except Exception as exc:
            ctk.CTkLabel(self.list_scroll, text=f"Error loading leaves: {exc}").pack(padx=20, pady=20)
            return

        if not leaves:
            ctk.CTkLabel(
                self.list_scroll,
                text="No leave applications found matching current criteria.",
                font=ctk.CTkFont(size=12),
                text_color=("gray40", "gray60"),
            ).pack(padx=20, pady=30)
            return

        for leave in leaves:
            self._render_leave_card(leave)

    def _render_leave_card(self, leave: Dict[str, Any]) -> None:
        """Render a single leave record card with decision controls."""
        card = ctk.CTkFrame(self.list_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        card.pack(fill="x", padx=4, pady=4)
        card.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(card, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w", padx=12, pady=8)

        head_line = ctk.CTkFrame(left_box, fg_color="transparent")
        head_line.pack(fill="x", anchor="w")

        leave_label = leave.get("leave_type_label") or format_leave_type_label(leave["leave_type"])
        ctk.CTkLabel(
            head_line,
            text=f"ID #{leave['id']}  |  {leave['full_name']} ({leave['employee_code']})  —  {leave_label}",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(side="left")

        color_map = {
            "Pending": "#ffc107",
            "Approved": "#198754",
            "Rejected": "#dc3545",
            "Cancelled": "#6c757d",
        }
        status_color = color_map.get(leave["status"], "#6c757d")
        status_pill = ctk.CTkLabel(
            head_line,
            text=f" {leave['status']} ",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="black" if leave["status"] == "Pending" else "white",
            fg_color=status_color,
            corner_radius=4,
        )
        status_pill.pack(side="left", padx=8)

        dates_info = f"Duration: {leave['start_date']} to {leave['end_date']} ({leave['days']} Day{'s' if leave['days'] > 1 else ''})"
        reason_info = f"Reason: {leave['reason']}"
        ctk.CTkLabel(
            left_box,
            text=f"{dates_info}  |  {reason_info}",
            font=ctk.CTkFont(size=11),
            text_color=("gray30", "gray70"),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        review_parts = []
        if leave["status"] != "Pending":
            if leave.get("approved_by_name"):
                review_parts.append(f"Reviewed By: {leave['approved_by_name']}")
            if leave.get("updated_at"):
                review_parts.append(f"Reviewed At: {leave['updated_at']}")
        if leave.get("rejection_reason"):
            review_parts.append(f"Remarks: {leave['rejection_reason']}")

        if review_parts:
            remark_color = ("#dc3545", "#ff6b6b") if leave["status"] == "Rejected" else ("gray40", "gray60")
            ctk.CTkLabel(
                left_box,
                text="  •  ".join(review_parts),
                font=ctk.CTkFont(size=10, slant="italic"),
                text_color=remark_color,
                anchor="w",
            ).pack(anchor="w")

        right_box = ctk.CTkFrame(card, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e", padx=12, pady=8)

        if self.can_manage and leave["status"] == "Pending":
            approve_btn = ctk.CTkButton(
                right_box,
                text="Approve",
                width=70,
                height=28,
                fg_color="#198754",
                hover_color="#157347",
                command=lambda l_id=leave["id"]: self._handle_approve(l_id),
            )
            approve_btn.pack(side="left", padx=3)

            reject_btn = ctk.CTkButton(
                right_box,
                text="Reject",
                width=70,
                height=28,
                fg_color="#dc3545",
                hover_color="#bd2130",
                command=lambda l_id=leave["id"]: self._open_reject_dialog(l_id),
            )
            reject_btn.pack(side="left", padx=3)
        elif not self.can_manage and leave["status"] == "Pending":
            cancel_btn = ctk.CTkButton(
                right_box,
                text="Cancel Request",
                width=110,
                height=28,
                fg_color="#dc3545",
                hover_color="#bd2130",
                command=lambda l_id=leave["id"]: self._handle_cancel(l_id),
            )
            cancel_btn.pack(side="left")

    def _open_apply_leave_dialog(self) -> None:
        """Modal dialog to apply for leave."""
        emp_map: Dict[str, int] = {}
        if self.can_manage:
            employees = list_employees(self.session, status="Active")
            if not employees:
                messagebox.showwarning("Notice", "No active employees found to apply leave for.")
                return
            emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}

        dialog = ctk.CTkToplevel(self)
        dialog.title("Apply for Leave")
        dialog.geometry("440x480")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        emp_dropdown = None
        if self.can_manage:
            ctk.CTkLabel(scroll, text="Employee *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
            emp_dropdown = ctk.CTkOptionMenu(scroll, values=list(emp_map.keys()))
            emp_dropdown.pack(fill="x", pady=(0, 8))

        display_leave_types = [format_leave_type_label(t) for t in LEAVE_TYPES]
        ctk.CTkLabel(scroll, text="Leave Type *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        type_dropdown = ctk.CTkOptionMenu(scroll, values=display_leave_types)
        type_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Start Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        start_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        start_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="End Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        end_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        end_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Reason *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        reason_entry = ctk.CTkTextbox(scroll, height=80)
        reason_entry.pack(fill="x", pady=(0, 10))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def submit():
            l_type = parse_leave_type_label(type_dropdown.get())
            s_date = start_entry.get().strip()
            e_date = end_entry.get().strip()
            reason = reason_entry.get("1.0", "end").strip()
            emp_id = emp_map.get(emp_dropdown.get()) if emp_dropdown else None

            try:
                apply_leave(
                    self.session,
                    leave_type=l_type,
                    start_date=s_date,
                    end_date=e_date,
                    reason=reason,
                    employee_id=emp_id,
                )
                dialog.destroy()
                self.load_leaves()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Submit Leave Application", fg_color="#198754", hover_color="#157347", command=submit).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _handle_approve(self, leave_id: int) -> None:
        """Approve leave request with optional supervisor remarks dialog."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Approve Leave Application")
        dialog.geometry("380x230")
        dialog.resizable(False, False)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="Approval Remarks", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(16, 2))
        remarks_entry = ctk.CTkEntry(dialog, placeholder_text="Optional remarks")
        remarks_entry.insert(0, "Approved by supervisor")
        remarks_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def confirm():
            remarks_text = remarks_entry.get().strip() or "Approved by supervisor"
            try:
                approve_leave(self.session, leave_id, remarks=remarks_text)
                dialog.destroy()
                self.load_leaves()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Confirm Approval", fg_color="#198754", hover_color="#157347", command=confirm).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _open_reject_dialog(self, leave_id: int) -> None:
        """Modal dialog to enter rejection reason."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Reject Leave Application")
        dialog.geometry("380x240")
        dialog.resizable(False, False)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="Rejection Remarks *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(16, 2))
        reason_entry = ctk.CTkEntry(dialog, placeholder_text="Specify reason for denial...")
        reason_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def reject():
            text = reason_entry.get().strip()
            if not text:
                err_label.configure(text="Rejection reason is required.")
                return
            try:
                reject_leave(self.session, leave_id, rejection_reason=text)
                dialog.destroy()
                self.load_leaves()
            except Exception as exc:
                err_label.configure(text=str(exc))

        ctk.CTkButton(dialog, text="Confirm Rejection", fg_color="#dc3545", hover_color="#bd2130", command=reject).pack(pady=4)

    def _handle_cancel(self, leave_id: int) -> None:
        """Cancel a pending leave application."""
        if messagebox.askyesno("Cancel Request", "Are you sure you want to cancel this leave application?"):
            try:
                cancel_leave(self.session, leave_id)
                self.load_leaves()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))
