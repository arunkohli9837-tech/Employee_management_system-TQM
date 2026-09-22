"""
Payroll Management Page for Employee Management System.

Implements Module 5:
- Compact, horizontally and vertically scrollable multi-column payroll table
- Right-aligned Indian Rupee (₹) monetary columns with 2-decimal precision
- Month, Year, and Payment Status filters preserving saved data
- Status-dependent actions: Pending/Processed (View Payslip + Mark Paid for authorized roles)
  vs Paid (View Payslip only — permanent read-only lock)
- Transactional Mark Paid confirmation modal capturing payment reference and audit log
- Official formatted Payslip Viewer & text export
"""

from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog, messagebox

from app.services.employee_service import list_employees
from app.services.payroll_service import (
    PAYROLL_STATUS_PAID,
    PAYROLL_STATUS_PENDING,
    PAYROLL_STATUS_PROCESSED,
    calculate_salary,
    export_payslip_text,
    format_inr,
    generate_salary_slip_text,
    get_payroll_record,
    list_payroll,
    mark_payroll_paid,
    process_payroll,
)
from app.services.rbac import PERM_PAYROLL_MANAGE_ALL, PERM_PAYROLL_MARK_PAID, has_permission
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    render_data_table,
)
from app.ui.components.scroll_utils import create_dual_scroll_table_host


class PayrollPage(ctk.CTkFrame):
    """View managing compact payroll table, disbursement locking, and payslips."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_PAYROLL_MANAGE_ALL)
        self.can_mark_paid = has_permission(self.session, PERM_PAYROLL_MARK_PAID)

        self.rendered_columns: List[Dict[str, Any]] = []
        self.rendered_rows: List[Dict[str, Any]] = []
        self.rendered_records: List[Dict[str, Any]] = []

        self._setup_layout()
        self.load_payroll()

    def has_active_filters(self) -> bool:
        """Return True if any non-default search or filter criteria is active."""
        if hasattr(self, "payroll_search_entry") and self.payroll_search_entry.get().strip():
            return True
        if hasattr(self, "month_filter_opt") and self.month_filter_opt.get() != "All Months":
            return True
        if hasattr(self, "year_entry") and self.year_entry.get().strip() != str(date.today().year):
            return True
        if hasattr(self, "status_filter_opt") and self.status_filter_opt.get() != ("All" if self.can_manage else "Paid"):
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default Payroll filters when navigated via sidebar."""
        if hasattr(self, "payroll_search_entry"):
            self.payroll_search_entry.delete(0, "end")
        if hasattr(self, "month_filter_opt"):
            self.month_filter_opt.set("All Months")
        if hasattr(self, "year_entry"):
            self.year_entry.delete(0, "end")
            self.year_entry.insert(0, str(date.today().year))
        if hasattr(self, "status_filter_opt"):
            self.status_filter_opt.set("All" if self.can_manage else "Paid")
        self.load_payroll()

    def _setup_layout(self) -> None:
        """Initialize header, filters, and dual-scrollable table host."""
        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        title_text = "Payroll Processing & History" if self.can_manage else "My Payslips"
        ctk.CTkLabel(
            header,
            text=title_text,
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Generate monthly compensation records, verify INR calculations, confirm payouts (permanent lock), and view payslips."
            if self.can_manage
            else "Access your monthly earnings breakdown, payment status, and official payslips."
        )
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        ctrl_bar = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        search_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        search_box.grid(row=0, column=0, sticky="w")
        self.payroll_search_entry = ctk.CTkEntry(
            search_box,
            placeholder_text="Search employee or period..." if self.can_manage else "Search month or year...",
            width=260,
        )
        self.payroll_search_entry.pack(side="left", padx=(0, 6))
        self.payroll_search_entry.bind("<Return>", lambda _e: self.load_payroll())
        ctk.CTkButton(search_box, text="Search", width=74, command=self.load_payroll).pack(side="left")

        right_tools = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_tools.grid(row=0, column=1, sticky="e")

        curr_year = str(date.today().year)
        status_opts = ["All", "Pending", "Paid", "Processed"] if self.can_manage else ["Paid"]
        default_status = "All" if self.can_manage else "Paid"
        self._payroll_filter_snap: Dict[str, str] = {}

        def _count_payroll_filters() -> int:
            cnt = 0
            if self.month_filter_opt.get() != "All Months":
                cnt += 1
            yr = self.year_entry.get().strip()
            if yr and yr != curr_year:
                cnt += 1
            if self.can_manage and self.status_filter_opt.get() != "All":
                cnt += 1
            return cnt

        def _snap_payroll_filters() -> None:
            self._payroll_filter_snap = {
                "month": self.month_filter_opt.get(),
                "year": self.year_entry.get(),
                "status": self.status_filter_opt.get(),
            }

        def _restore_payroll_filters() -> None:
            if not self._payroll_filter_snap:
                return
            self.month_filter_opt.set(self._payroll_filter_snap.get("month", "All Months"))
            self.year_entry.delete(0, "end")
            self.year_entry.insert(0, self._payroll_filter_snap.get("year", curr_year))
            self.status_filter_opt.set(self._payroll_filter_snap.get("status", default_status))

        def _clear_payroll_filters() -> None:
            self.month_filter_opt.set("All Months")
            self.year_entry.delete(0, "end")
            self.year_entry.insert(0, curr_year)
            self.status_filter_opt.set(default_status)
            self.load_payroll()

        self.payroll_filter_popover = FilterOverlayPopover(
            button_parent=right_tools,
            overlay_parent=self,
            title="Filter Options",
            on_apply=self.load_payroll,
            on_clear=_clear_payroll_filters,
            count_active=_count_payroll_filters,
            panel_width=295,
            on_open=_snap_payroll_filters,
            on_cancel=_restore_payroll_filters,
        )
        self.payroll_filter_popover.button.pack(side="left", padx=(0, 8 if self.can_manage else 0))

        pop_b = self.payroll_filter_popover.body
        ctk.CTkLabel(pop_b, text="Month", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.month_filter_opt = ctk.CTkOptionMenu(
            pop_b,
            values=["All Months", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"],
            width=260,
        )
        self.month_filter_opt.set("All Months")
        self.month_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_b, text="Year", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.year_entry = ctk.CTkEntry(pop_b, placeholder_text=f"Year ({curr_year})")
        self.year_entry.insert(0, curr_year)
        self.year_entry.pack(fill="x", pady=(0, 6))
        self.year_entry.bind("<Return>", lambda _e: self.payroll_filter_popover._handle_apply())

        ctk.CTkLabel(pop_b, text="Payment Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.status_filter_opt = ctk.CTkOptionMenu(pop_b, values=status_opts, width=260)
        self.status_filter_opt.set(default_status)
        self.status_filter_opt.pack(fill="x", pady=(0, 4))

        if self.can_manage:
            self.process_payroll_btn = ctk.CTkButton(
                right_tools,
                text="+ Process Payroll",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_process_payroll_dialog,
            )
            self.process_payroll_btn.pack(side="left")

        self.payroll_active_bar = ActiveFilterSummaryBar(self)

        # Dual-Axis Scrollable Table Container (Horizontal + Vertical, Touchpad Enabled)
        host = create_dual_scroll_table_host(self, padx_left=6, pady_top=6)
        self.table_container = host["container"]
        self.table_container.configure(corner_radius=8)
        self.table_container.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self._table_canvas = host["canvas"]
        self._v_scroll = host["v_scroll"]
        self._h_scroll = host["h_scroll"]
        self.list_scroll = host["inner"]
        self._canvas_window_id = host["window_id"]
        self._table_sync = host["sync"]

    def _on_inner_configure(self, _event=None) -> None:
        """Update canvas scrollregion cleanly when table content resizes."""
        try:
            self._table_canvas.configure(scrollregion=self._table_canvas.bbox("all"))
        except Exception:
            pass

    def _on_canvas_configure(self, event=None) -> None:
        """Expand inner table to fill viewport when wider than minimum column widths."""
        try:
            req_w = max(self.list_scroll.winfo_reqwidth(), 1)
            canvas_w = event.width if event else self._table_canvas.winfo_width()
            self._table_canvas.itemconfigure(self._canvas_window_id, width=max(canvas_w, req_w))
        except Exception:
            pass

    def load_payroll(self) -> Any:
        """Fetch payroll records and render compact multi-column table."""
        month_val = None
        if hasattr(self, "month_filter_opt"):
            val = self.month_filter_opt.get()
            if val != "All Months":
                try:
                    month_val = int(val)
                except ValueError:
                    pass

        year_val = None
        raw_yr = self.year_entry.get().strip() if hasattr(self, "year_entry") else ""
        if raw_yr:
            try:
                year_val = int(raw_yr)
                if year_val < 1900 or year_val > 2100:
                    raise ValueError("Year must be between 1900 and 2100.")
            except ValueError as exc:
                messagebox.showerror("Invalid Year Filter", f"Please enter a valid 4-digit year.\n{exc}")
                return False

        status_val = None
        if hasattr(self, "status_filter_opt"):
            s_raw = self.status_filter_opt.get()
            if s_raw != "All":
                status_val = s_raw

        curr_yr_str = str(date.today().year)
        chips = []
        if month_val is not None:
            def _rm_pm():
                self.month_filter_opt.set("All Months")
                self.load_payroll()
            chips.append(("month", f"Month: {month_val}", _rm_pm))
        if raw_yr and raw_yr != curr_yr_str:
            def _rm_pyr():
                self.year_entry.delete(0, "end")
                self.year_entry.insert(0, curr_yr_str)
                self.load_payroll()
            chips.append(("year", f"Year: {raw_yr}", _rm_pyr))
        if self.can_manage and status_val:
            def _rm_pst():
                self.status_filter_opt.set("All")
                self.load_payroll()
            chips.append(("status", f"Status: {status_val}", _rm_pst))

        if hasattr(self, "payroll_filter_popover"):
            self.payroll_filter_popover.refresh_badge()
        if hasattr(self, "payroll_active_bar"):
            if chips:
                self.payroll_active_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 6))
            self.payroll_active_bar.set_chips(chips)

        try:
            records = list_payroll(self.session, month=month_val, year=year_val, status=status_val)
            q = self.payroll_search_entry.get().strip().lower() if hasattr(self, "payroll_search_entry") and self.payroll_search_entry.get().strip() else None
            if q:
                records = [
                    r for r in records
                    if q in (r.get("full_name") or "").lower()
                    or q in (r.get("employee_code") or "").lower()
                    or q in f"{r.get('month')}/{r.get('year')}".lower()
                ]
        except Exception as exc:
            for w in self.list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.list_scroll, text=f"Error loading payroll: {exc}").pack(padx=20, pady=20)
            return

        status_palette = {
            PAYROLL_STATUS_PAID: ("#198754", "white"),
            PAYROLL_STATUS_PENDING: ("#ffc107", "black"),
            PAYROLL_STATUS_PROCESSED: ("#0dcaf0", "black"),
        }

        if not self.can_manage:
            columns = [
                {"label": "Payroll Month", "minsize": 115, "weight": 1, "anchor": "center"},
                {"label": "Basic Salary", "minsize": 120, "weight": 1, "anchor": "e"},
                {"label": "Net Salary", "minsize": 125, "weight": 1, "anchor": "e"},
                {"label": "Payment Date", "minsize": 150, "weight": 1, "anchor": "center"},
                {"label": "Status", "minsize": 95, "weight": 0, "anchor": "center"},
                {"label": "View Payslip", "minsize": 125, "weight": 0, "anchor": "center"},
            ]
            rows = []
            for rec in records:
                bg, fg = status_palette.get(rec["payment_status"], ("#6c757d", "white"))
                date_display = rec.get("paid_at") or rec.get("payment_date") or rec.get("created_at") or "—"
                rows.append(
                    {
                        "cells": [
                            {"text": f"{rec['month']:02d}/{rec['year']}", "bold": True},
                            {"text": format_inr(rec["basic_salary"])},
                            {"text": format_inr(rec["net_salary"]), "bold": True, "text_color": ("#198754", "#20c997")},
                            {"text": date_display, "font_size": 10},
                            {"text": rec["payment_status"], "badge_bg": bg, "badge_fg": fg},
                            {"text": ""},
                        ],
                        "actions": [
                            {
                                "text": "View Payslip",
                                "width": 102,
                                "command": lambda p_id=rec["id"]: self._view_payslip_dialog(p_id),
                            }
                        ],
                    }
                )
        else:
            columns = [
                {"label": "Slip ID", "minsize": 62, "weight": 0, "anchor": "center"},
                {"label": "Employee", "minsize": 170, "weight": 2, "anchor": "w"},
                {"label": "Period", "minsize": 74, "weight": 0, "anchor": "center"},
                {"label": "Basic Salary", "minsize": 106, "weight": 0, "anchor": "e"},
                {"label": "Allowances", "minsize": 100, "weight": 0, "anchor": "e"},
                {"label": "Gross Salary", "minsize": 108, "weight": 0, "anchor": "e"},
                {"label": "Deductions", "minsize": 98, "weight": 0, "anchor": "e"},
                {"label": "Net Payable", "minsize": 112, "weight": 0, "anchor": "e"},
                {"label": "Payment Status", "minsize": 106, "weight": 0, "anchor": "center"},
                {"label": "Processed / Paid Date", "minsize": 146, "weight": 1, "anchor": "center"},
                {"label": "Processed By", "minsize": 100, "weight": 0, "anchor": "center"},
                {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
            ]

            rows = []
            for rec in records:
                bg, fg = status_palette.get(rec["payment_status"], ("#6c757d", "white"))
                if rec["payment_status"] == PAYROLL_STATUS_PAID:
                    date_display = rec.get("paid_at") or rec.get("payment_date") or rec.get("created_at") or "—"
                else:
                    date_display = rec.get("created_at") or "Pending"

                proc_by = rec.get("generated_by_name") or "System"
                if rec.get("paid_by_name") and rec["paid_by_name"] != proc_by:
                    actor_display = f"{proc_by} / {rec['paid_by_name']}"
                else:
                    actor_display = proc_by

                actions: List[Dict[str, Any]] = [
                    {
                        "text": "View Payslip",
                        "width": 92,
                        "command": lambda p_id=rec["id"]: self._view_payslip_dialog(p_id),
                    }
                ]
                if self.can_mark_paid and rec["payment_status"] in (PAYROLL_STATUS_PENDING, PAYROLL_STATUS_PROCESSED):
                    actions.append(
                        {
                            "text": "Mark Paid",
                            "width": 86,
                            "fg_color": "#198754",
                            "hover_color": "#157347",
                            "command": lambda p_id=rec["id"]: self._open_mark_paid_dialog(p_id),
                        }
                    )

                rows.append(
                    {
                        "cells": [
                            {"text": f"#{rec['id']}", "bold": True},
                            {"text": f"{rec['employee_code']} — {rec['full_name']}", "bold": True, "wraplength": 180},
                            {"text": f"{rec['month']:02d}/{rec['year']}", "bold": True},
                            {"text": format_inr(rec["basic_salary"])},
                            {"text": format_inr(rec["allowances"])},
                            {"text": format_inr(rec["gross_salary"])},
                            {"text": format_inr(rec["deductions"])},
                            {"text": format_inr(rec["net_salary"]), "bold": True, "text_color": ("#198754", "#20c997")},
                            {"text": rec["payment_status"], "badge_bg": bg, "badge_fg": fg},
                            {"text": date_display, "font_size": 10},
                            {"text": actor_display},
                            {"text": ""},
                        ],
                        "actions": actions,
                    }
                )

        self.rendered_columns = columns
        self.rendered_rows = rows
        self.rendered_records = records

        empty_txt = (
            "No payroll records found for the selected criteria."
            if self.can_manage
            else "No Paid salary slips available yet."
        )
        render_data_table(
            self.list_scroll,
            columns,
            rows,
            empty_txt,
            cell_padx=7,
            cell_pady=7,
        )
        self._sync_scroll_bounds()

    def _sync_scroll_bounds(self) -> None:
        """Refresh scrollregion and inner canvas width safely after layout completes."""
        try:
            if not self.winfo_exists():
                return
            self.list_scroll.update_idletasks()
            self._on_canvas_configure()
            self._on_inner_configure()
        except Exception:
            pass

    def _open_mark_paid_dialog(self, payroll_id: int) -> Optional[ctk.CTkToplevel]:
        """Display confirmation modal for irreversible Pending/Processed -> Paid lock."""
        if not self.can_manage:
            messagebox.showerror("Access Denied", "Only authorized Admin/HR users may mark payroll Paid.")
            return None

        latest = get_payroll_record(self.session, payroll_id)
        if not latest:
            messagebox.showerror("Not Found", f"Payroll slip #{payroll_id} could not be found.")
            self.load_payroll()
            return None

        if latest["payment_status"] == PAYROLL_STATUS_PAID:
            messagebox.showinfo(
                "Already Paid",
                f"Payroll slip #{payroll_id} is already Paid and permanently locked.",
            )
            self.load_payroll()
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Confirm Mark Paid — Slip #{payroll_id}")
        dialog.geometry("470x440")
        dialog.minsize(430, 390)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        body = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 4))

        ctk.CTkLabel(
            body,
            text="Confirm Payroll Payout",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=6, pady=(2, 8))

        summary_box = ctk.CTkFrame(body, fg_color=("gray90", "gray18"), corner_radius=6)
        summary_box.pack(fill="x", padx=6, pady=(0, 10))
        for k, v in (
            ("Employee", f"{latest['full_name']} ({latest['employee_code']})"),
            ("Payroll Period", f"{latest['month']:02d}/{latest['year']}"),
            ("Net Payable", format_inr(latest["net_salary"])),
            ("Current Status", latest["payment_status"]),
        ):
            r_frame = ctk.CTkFrame(summary_box, fg_color="transparent")
            r_frame.pack(fill="x", padx=10, pady=3)
            ctk.CTkLabel(r_frame, text=f"{k}:", width=120, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(
                side="left"
            )
            ctk.CTkLabel(r_frame, text=v, anchor="w", font=ctk.CTkFont(size=11)).pack(side="left", fill="x", expand=True)

        warn_box = ctk.CTkFrame(body, fg_color=("#fff3cd", "#3a2d0c"), corner_radius=6)
        warn_box.pack(fill="x", padx=6, pady=(0, 10))
        ctk.CTkLabel(
            warn_box,
            text=(
                "PERMANENT LOCK NOTICE: Confirming Paid permanently locks this payroll record within "
                "ordinary workflows. Status cannot revert to Pending, and amounts cannot be edited or deleted."
            ),
            text_color=("#856404", "#ffd166"),
            font=ctk.CTkFont(size=11, weight="bold"),
            wraplength=400,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=10, pady=8)

        ctk.CTkLabel(body, text="Payment Reference (Optional)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", padx=6, pady=(0, 2)
        )
        ref_entry = ctk.CTkEntry(body, placeholder_text="e.g. NEFT-2026-1201 or UTR reference")
        ref_entry.pack(fill="x", padx=6, pady=(0, 8))

        ctk.CTkLabel(body, text="Confirmation Note (Optional)", font=ctk.CTkFont(size=11), anchor="w").pack(
            fill="x", padx=6, pady=(0, 2)
        )
        note_entry = ctk.CTkEntry(body, placeholder_text="Optional payout verification note")
        note_entry.pack(fill="x", padx=6, pady=(0, 6))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#ef4444", font=ctk.CTkFont(size=11, weight="bold"), wraplength=420, anchor="w")
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(2, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=58)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)

        state = {"in_progress": False}

        def cancel(_event=None):
            if dialog.winfo_exists():
                dialog.destroy()

        def confirm(_event=None):
            if state["in_progress"]:
                return
            state["in_progress"] = True
            confirm_btn.configure(state="disabled")
            err_label.configure(text="")
            try:
                mark_payroll_paid(
                    self.session,
                    payroll_id,
                    payment_reference=ref_entry.get().strip() or None,
                    payment_notes=note_entry.get().strip() or None,
                )
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_payroll()
                messagebox.showinfo(
                    "Payroll Marked Paid",
                    f"Slip #{payroll_id} ({latest['full_name']} — {latest['month']:02d}/{latest['year']}) "
                    "has been permanently locked as Paid.",
                )
            except Exception as exc:
                state["in_progress"] = False
                if dialog.winfo_exists():
                    confirm_btn.configure(state="normal")
                    err_label.configure(text=str(exc))

        cancel_btn = ctk.CTkButton(footer, text="Cancel", fg_color="gray45", hover_color="gray35", height=34, command=cancel)
        cancel_btn.grid(row=0, column=0, sticky="ew", padx=(18, 6), pady=12)

        confirm_btn = ctk.CTkButton(
            footer,
            text="Confirm Mark Paid",
            fg_color="#198754",
            hover_color="#157347",
            height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=confirm,
        )
        confirm_btn.grid(row=0, column=1, sticky="ew", padx=(6, 18), pady=12)

        dialog.bind("<Return>", confirm)
        dialog.bind("<Escape>", cancel)
        dialog.protocol("WM_DELETE_WINDOW", cancel)

        dialog.ref_entry = ref_entry
        dialog.note_entry = note_entry
        dialog.cancel_btn = cancel_btn
        dialog.confirm_btn = confirm_btn
        dialog.confirm_action = confirm
        dialog.cancel_action = cancel
        return dialog

    def _open_process_payroll_dialog(self) -> Optional[ctk.CTkToplevel]:
        """Modal dialog to process monthly payroll (initial status Pending)."""
        employees = list_employees(self.session, status="Active")
        if not employees:
            messagebox.showwarning("Notice", "No active employees found to process payroll.")
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title("Process Monthly Payroll")
        dialog.geometry("470x570")
        dialog.minsize(430, 460)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=0)
        dialog.grid_rowconfigure(2, weight=0)
        dialog.grid_columnconfigure(0, weight=1)

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 4))

        emp_map = {f"{e['full_name']} ({e['employee_code']})": e for e in employees}
        emp_options = list(emp_map.keys())

        ctk.CTkLabel(scroll, text="Select Employee *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=6, pady=(0, 2))
        emp_dropdown = ctk.CTkOptionMenu(scroll, values=emp_options)
        emp_dropdown.pack(fill="x", padx=6, pady=(0, 8))

        period_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        period_frame.pack(fill="x", padx=6, pady=(0, 8))
        period_frame.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(period_frame, text="Month (1-12) *", font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=0, sticky="w")
        month_entry = ctk.CTkEntry(period_frame)
        month_entry.insert(0, str(date.today().month))
        month_entry.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkLabel(period_frame, text="Year *", font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=1, sticky="w")
        year_entry = ctk.CTkEntry(period_frame)
        year_entry.insert(0, str(date.today().year))
        year_entry.grid(row=1, column=1, sticky="ew", padx=(4, 0))

        basic_display_label = ctk.CTkLabel(
            scroll,
            text="Base Salary: Selected automatically from profile",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray30", "gray70"),
            anchor="w",
        )
        basic_display_label.pack(fill="x", padx=6, pady=(0, 6))

        ctk.CTkLabel(scroll, text="Allowances (₹)", font=ctk.CTkFont(size=11), anchor="w").pack(fill="x", padx=6, pady=(0, 2))
        allow_entry = ctk.CTkEntry(scroll, placeholder_text="0.00")
        allow_entry.insert(0, "0.00")
        allow_entry.pack(fill="x", padx=6, pady=(0, 8))

        ctk.CTkLabel(scroll, text="Deductions (₹)", font=ctk.CTkFont(size=11), anchor="w").pack(fill="x", padx=6, pady=(0, 2))
        deduct_entry = ctk.CTkEntry(scroll, placeholder_text="0.00")
        deduct_entry.insert(0, "0.00")
        deduct_entry.pack(fill="x", padx=6, pady=(0, 8))

        calc_preview_label = ctk.CTkLabel(
            scroll,
            text="Gross Salary: ₹0.00  |  Net Salary: ₹0.00",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#198754", "#20c997"),
            anchor="w",
        )
        calc_preview_label.pack(fill="x", padx=6, pady=(2, 4))

        warn_label = ctk.CTkLabel(
            scroll,
            text="",
            font=ctk.CTkFont(size=10),
            text_color=("#b45309", "#fbbf24"),
            wraplength=410,
            anchor="w",
        )
        warn_label.pack(fill="x", padx=6, pady=(0, 6))

        def update_salary_preview(*_args):
            e_obj = emp_map.get(emp_dropdown.get())
            if not e_obj:
                return
            basic = e_obj["basic_salary"]
            basic_display_label.configure(text=f"Base Salary (Profile): {format_inr(basic)}")
            warn_label.configure(text="")
            try:
                allow = float(allow_entry.get().strip() or "0.0")
                deduct = float(deduct_entry.get().strip() or "0.0")
                calc = calculate_salary(basic, allowances=allow, deductions=deduct)
                calc_preview_label.configure(
                    text=f"Gross Salary: {format_inr(calc['gross_salary'])}  |  Net Salary: {format_inr(calc['net_salary'])}",
                    text_color=("#198754", "#20c997"),
                )
                if basic > 0 and allow > basic * 0.5:
                    warn_label.configure(text="Note: Allowances exceed 50% of basic salary; verify before generating.")
            except Exception as exc:
                calc_preview_label.configure(text=f"Calculation check: {exc}", text_color="#dc3545")

        emp_dropdown.configure(command=lambda _v: update_salary_preview())
        allow_entry.bind("<KeyRelease>", update_salary_preview)
        deduct_entry.bind("<KeyRelease>", update_salary_preview)
        update_salary_preview()

        ctk.CTkLabel(
            scroll,
            text="Initial Payment Status: Pending (Use 'Mark Paid' in table to finalize disbursement)",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray35", "gray70"),
            anchor="w",
        ).pack(fill="x", padx=6, pady=(2, 8))

        ctk.CTkLabel(scroll, text="Remarks", font=ctk.CTkFont(size=11), anchor="w").pack(fill="x", padx=6, pady=(0, 2))
        remarks_entry = ctk.CTkEntry(scroll, placeholder_text="Optional remarks")
        remarks_entry.pack(fill="x", padx=6, pady=(0, 8))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#ef4444", font=ctk.CTkFont(size=11, weight="bold"), wraplength=420, anchor="w")
        err_label.grid(row=1, column=0, sticky="ew", padx=20, pady=(2, 6))

        footer = ctk.CTkFrame(dialog, fg_color=("gray86", "gray18"), corner_radius=0, height=58)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure((0, 1), weight=1)

        state = {"in_progress": False}

        def process(_event=None):
            if state["in_progress"]:
                return
            sel_str = emp_dropdown.get()
            emp_obj = emp_map.get(sel_str)
            state["in_progress"] = True
            proc_btn.configure(state="disabled")
            err_label.configure(text="")
            try:
                m = int(month_entry.get().strip())
                y = int(year_entry.get().strip())
                allow = float(allow_entry.get().strip() or "0.0")
                deduct = float(deduct_entry.get().strip() or "0.0")
                rem = remarks_entry.get().strip() or None

                process_payroll(
                    self.session,
                    employee_id=emp_obj["employee_id"],
                    month=m,
                    year=y,
                    allowances=allow,
                    deductions=deduct,
                    payment_status=PAYROLL_STATUS_PENDING,
                    remarks=rem,
                )
                if dialog.winfo_exists():
                    dialog.destroy()
                self.load_payroll()
                messagebox.showinfo("Success", f"Pending payroll generated for {emp_obj['full_name']}.")
            except Exception as exc:
                state["in_progress"] = False
                if dialog.winfo_exists():
                    proc_btn.configure(state="normal")
                    err_label.configure(text=str(exc))

        ctk.CTkButton(footer, text="Cancel", fg_color="gray45", hover_color="gray35", height=34, command=dialog.destroy).grid(
            row=0, column=0, sticky="ew", padx=(18, 6), pady=12
        )
        proc_btn = ctk.CTkButton(
            footer,
            text="Generate Pending Payroll",
            fg_color="#198754",
            hover_color="#157347",
            height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=process,
        )
        proc_btn.grid(row=0, column=1, sticky="ew", padx=(6, 18), pady=12)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _view_payslip_dialog(self, payroll_id: int) -> None:
        """Modal dialog displaying read-only formatted salary slip (INR)."""
        try:
            slip_text = generate_salary_slip_text(self.session, payroll_id)
        except Exception as exc:
            messagebox.showerror("Error", str(exc))
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Salary Slip - ID #{payroll_id}")
        dialog.geometry("640x520")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

        tb = ctk.CTkTextbox(dialog, font=ctk.CTkFont(family="Courier", size=11), wrap="none")
        tb.pack(fill="both", expand=True, padx=16, pady=(16, 8))
        tb.insert("1.0", slip_text)
        tb.configure(state="disabled")

        def export_txt():
            out_file = filedialog.asksaveasfilename(
                defaultextension=".txt",
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
                initialfile=f"salary_slip_{payroll_id}.txt",
            )
            if out_file:
                try:
                    export_payslip_text(self.session, payroll_id, out_file)
                    messagebox.showinfo("Export Complete", f"Saved salary slip to:\n{out_file}")
                except Exception as exc:
                    messagebox.showerror("Export Failed", str(exc))

        btn_bar = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_bar.pack(pady=(0, 16))
        ctk.CTkButton(btn_bar, text="Export / Save to File", command=export_txt).pack(side="left", padx=6)
        ctk.CTkButton(btn_bar, text="Close", fg_color="gray45", command=dialog.destroy).pack(side="left", padx=6)
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
