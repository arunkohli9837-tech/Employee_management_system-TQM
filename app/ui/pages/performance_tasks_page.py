"""
Unified Performance & Task Management Page for Employee Management System.

Consolidates Module 7 (Performance Appraisals) and Module 8 (Task Management)
into one tabbed workspace with structured multi-column data tables:
- Tab 1 (Performance Appraisals): 4-criteria competency evaluation (1-5),
  live equal-weight composite preview, legacy 3-criteria N/A support, and Finalize lock.
- Tab 2 (Task Management): Operational work delegation, priority badges, status/priority
  filters, and workflow state transitions.
"""

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.services.employee_service import list_employees
from app.services.performance_service import create_review, finalize_review, list_reviews, update_review
from app.services.rbac import (
    PERM_PERFORMANCE_MANAGE_ALL,
    PERM_TASK_MANAGE_ALL,
    PERM_TASK_REQUEST_EXTENSION,
    has_permission,
)
from app.services.session import SessionManager, UserSession
from app.services.task_service import (
    PRIORITIES,
    STATUSES,
    create_task,
    decide_task_deadline_request,
    delete_task,
    list_task_deadline_requests,
    list_tasks,
    submit_task_deadline_request,
    update_task,
    update_task_status,
)
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    close_all_action_overlays,
    close_all_filter_popovers,
    render_data_table,
)
from app.ui.components.window_utils import prepare_atomic_tabs


def _short_task_title(title: str, max_words: int = 4) -> str:
    """Keep Task Title concise (at most 3-4 words) for clean single-line table rows."""
    words = [w for w in str(title or "").strip().split() if w]
    if len(words) <= max_words:
        return " ".join(words)
    trimmed = words[:max_words]
    if trimmed and trimmed[-1].lower() in ("&", "and", "or", "for", "of", "to"):
        trimmed = trimmed[:-1]
    return " ".join(trimmed or words[:max_words])


class PerformanceTasksPage(ctk.CTkFrame):
    """Combined tabbed view managing Performance Reviews and Work Tasks."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage_performance = has_permission(self.session, PERM_PERFORMANCE_MANAGE_ALL)
        self.can_manage_tasks = has_permission(self.session, PERM_TASK_MANAGE_ALL)
        self.can_request_task_ext = has_permission(self.session, PERM_TASK_REQUEST_EXTENSION)

        self._setup_layout()
        self.load_reviews()
        self.load_tasks()

    def has_active_filters(self) -> bool:
        """Return True if any non-default Performance or Task tab/search/filter criteria are active."""
        if hasattr(self, "tabview"):
            try:
                if self.tabview.get() != "Performance Appraisals":
                    return True
            except Exception:
                pass
        for entry_attr in ("perf_search_entry", "period_search_entry", "task_search_entry", "task_due_date_entry"):
            if hasattr(self, entry_attr) and getattr(self, entry_attr).get().strip():
                return True
        if hasattr(self, "perf_status_filter_opt") and self.perf_status_filter_opt.get() != "All Statuses":
            return True
        if hasattr(self, "perf_emp_filter_opt") and self.perf_emp_filter_opt.get() != "All Employees":
            return True
        if hasattr(self, "task_status_filter_opt") and self.task_status_filter_opt.get() != "All Statuses":
            return True
        if hasattr(self, "task_priority_filter_opt") and self.task_priority_filter_opt.get() != "All Priorities":
            return True
        if hasattr(self, "task_assignee_filter_opt") and self.task_assignee_filter_opt.get() != "All Assignees":
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default Performance & Tasks tab and filters when navigated via sidebar."""
        if hasattr(self, "tabview"):
            try:
                self.tabview.set("Performance Appraisals")
            except Exception:
                pass
        if hasattr(self, "perf_search_entry"):
            self.perf_search_entry.delete(0, "end")
        if hasattr(self, "period_search_entry"):
            self.period_search_entry.delete(0, "end")
        if hasattr(self, "perf_status_filter_opt"):
            self.perf_status_filter_opt.set("All Statuses")
        if hasattr(self, "perf_emp_filter_opt"):
            self.perf_emp_filter_opt.set("All Employees")
        if hasattr(self, "task_search_entry"):
            self.task_search_entry.delete(0, "end")
        if hasattr(self, "task_status_filter_opt"):
            self.task_status_filter_opt.set("All Statuses")
        if hasattr(self, "task_priority_filter_opt"):
            self.task_priority_filter_opt.set("All Priorities")
        if hasattr(self, "task_due_date_entry"):
            self.task_due_date_entry.delete(0, "end")
        if hasattr(self, "task_assignee_filter_opt"):
            self.task_assignee_filter_opt.set("All Assignees")
        self.load_reviews()
        self.load_tasks()

    def _setup_layout(self) -> None:
        """Create header and two-tab workspace for Performance & Tasks."""
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Performance & Task Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Conduct 4-criteria performance appraisals, finalize reviews, delegate tasks, and monitor completion."
            if (self.can_manage_performance or self.can_manage_tasks)
            else "Inspect your performance reviews and update progress on assigned work tasks."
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

        self.tab_perf = self.tabview.add("Performance Appraisals")
        self.tab_tasks = self.tabview.add("Task Management")

        self._perf_emp_map: Dict[str, int] = {}
        self._task_emp_map: Dict[str, int] = {}
        self._perf_filter_snap: Dict[str, str] = {}
        self._task_filter_snap: Dict[str, str] = {}

        self._setup_performance_tab()
        self._setup_tasks_tab()
        prepare_atomic_tabs(self.tabview)

    def _setup_performance_tab(self) -> None:
        self.tab_perf.grid_columnconfigure(0, weight=1)
        self.tab_perf.grid_rowconfigure(2, weight=1)

        ctrl_bar = ctk.CTkFrame(self.tab_perf, fg_color="transparent")
        ctrl_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        left_ctrl = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        left_ctrl.grid(row=0, column=0, sticky="w")
        self.perf_search_entry = ctk.CTkEntry(
            left_ctrl,
            placeholder_text="Search employee or period..." if self.can_manage_performance else "Search period or feedback...",
            width=250,
        )
        self.perf_search_entry.pack(side="left", padx=(0, 6))
        self.perf_search_entry.bind("<Return>", lambda _e: self.load_reviews())
        ctk.CTkButton(left_ctrl, text="Search", width=74, command=self.load_reviews).pack(side="left")

        right_ctrl = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_ctrl.grid(row=0, column=1, sticky="e")

        def _count_perf() -> int:
            cnt = 0
            if self.period_search_entry.get().strip():
                cnt += 1
            if self.can_manage_performance and hasattr(self, "perf_status_filter_opt") and self.perf_status_filter_opt.get() != "All Statuses":
                cnt += 1
            if self.can_manage_performance and hasattr(self, "perf_emp_filter_opt") and self.perf_emp_filter_opt.get() != "All Employees":
                cnt += 1
            return cnt

        def _snap_perf() -> None:
            self._perf_filter_snap = {
                "period": self.period_search_entry.get(),
                "status": self.perf_status_filter_opt.get() if hasattr(self, "perf_status_filter_opt") else "All Statuses",
                "emp": self.perf_emp_filter_opt.get() if hasattr(self, "perf_emp_filter_opt") else "All Employees",
            }

        def _restore_perf() -> None:
            if not self._perf_filter_snap:
                return
            self.period_search_entry.delete(0, "end")
            self.period_search_entry.insert(0, self._perf_filter_snap.get("period", ""))
            if hasattr(self, "perf_status_filter_opt"):
                self.perf_status_filter_opt.set(self._perf_filter_snap.get("status", "All Statuses"))
            if hasattr(self, "perf_emp_filter_opt"):
                self.perf_emp_filter_opt.set(self._perf_filter_snap.get("emp", "All Employees"))

        def _clear_perf_filter() -> None:
            self.period_search_entry.delete(0, "end")
            if hasattr(self, "perf_status_filter_opt"):
                self.perf_status_filter_opt.set("All Statuses")
            if hasattr(self, "perf_emp_filter_opt"):
                self.perf_emp_filter_opt.set("All Employees")
            self.load_reviews()

        self.perf_filter_popover = FilterOverlayPopover(
            button_parent=right_ctrl,
            overlay_parent=self.tab_perf,
            title="Filter Options",
            on_apply=self.load_reviews,
            on_clear=_clear_perf_filter,
            count_active=_count_perf,
            panel_width=300,
            on_open=_snap_perf,
            on_cancel=_restore_perf,
        )
        self.perf_filter_popover.button.pack(side="left", padx=(0, 8 if self.can_manage_performance else 0))

        pop_p = self.perf_filter_popover.body
        ctk.CTkLabel(pop_p, text="Review Period", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 3)
        )
        self.period_search_entry = ctk.CTkEntry(pop_p, placeholder_text="e.g. October 2026...")
        self.period_search_entry.pack(fill="x", pady=(0, 6))
        self.period_search_entry.bind("<Return>", lambda _e: self.perf_filter_popover._handle_apply())

        if self.can_manage_performance:
            ctk.CTkLabel(pop_p, text="Review Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
                fill="x", pady=(0, 2)
            )
            self.perf_status_filter_opt = ctk.CTkOptionMenu(
                pop_p, values=["All Statuses", "Draft", "Finalized"], width=260
            )
            self.perf_status_filter_opt.set("All Statuses")
            self.perf_status_filter_opt.pack(fill="x", pady=(0, 6))

            emps = list_employees(self.session)
            self._perf_emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in emps}
            ctk.CTkLabel(pop_p, text="Employee", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
                fill="x", pady=(0, 2)
            )
            self.perf_emp_filter_opt = ctk.CTkOptionMenu(
                pop_p, values=["All Employees"] + list(self._perf_emp_map.keys()), width=260
            )
            self.perf_emp_filter_opt.set("All Employees")
            self.perf_emp_filter_opt.pack(fill="x", pady=(0, 4))

            ctk.CTkButton(
                right_ctrl,
                text="+ New Review",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_create_review_dialog,
            ).pack(side="left")

        self.perf_active_bar = ActiveFilterSummaryBar(self.tab_perf)

        self.perf_list_scroll = ctk.CTkScrollableFrame(self.tab_perf, fg_color=("gray95", "gray14"), corner_radius=8)
        self.perf_list_scroll.grid(row=2, column=0, sticky="nsew")

    def load_reviews(self) -> None:
        """Fetch and render performance appraisals in table form."""
        cycle = (
            self.period_search_entry.get().strip()
            if hasattr(self, "period_search_entry") and self.period_search_entry.get().strip()
            else None
        )
        perf_status = None
        if self.can_manage_performance and hasattr(self, "perf_status_filter_opt"):
            st = self.perf_status_filter_opt.get()
            if st != "All Statuses":
                perf_status = st
        perf_emp_id = None
        if self.can_manage_performance and hasattr(self, "perf_emp_filter_opt"):
            e_lbl = self.perf_emp_filter_opt.get()
            if e_lbl != "All Employees":
                perf_emp_id = self._perf_emp_map.get(e_lbl)

        chips = []
        if cycle:
            def _rm_cyc():
                self.period_search_entry.delete(0, "end")
                self.load_reviews()
            chips.append(("cycle", f"Period: {cycle}", _rm_cyc))
        if perf_status:
            def _rm_pst():
                self.perf_status_filter_opt.set("All Statuses")
                self.load_reviews()
            chips.append(("status", f"Status: {perf_status}", _rm_pst))
        if perf_emp_id is not None:
            e_short = self.perf_emp_filter_opt.get().split(" (")[0]
            def _rm_pemp():
                self.perf_emp_filter_opt.set("All Employees")
                self.load_reviews()
            chips.append(("emp", f"Emp: {e_short}", _rm_pemp))

        if hasattr(self, "perf_filter_popover"):
            self.perf_filter_popover.refresh_badge()
        if hasattr(self, "perf_active_bar"):
            if chips:
                self.perf_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.perf_active_bar.set_chips(chips)

        try:
            reviews = list_reviews(
                self.session,
                employee_id=perf_emp_id,
                review_period=cycle,
                status=perf_status,
            )
            q = self.perf_search_entry.get().strip().lower() if hasattr(self, "perf_search_entry") and self.perf_search_entry.get().strip() else None
            if q:
                reviews = [
                    r for r in reviews
                    if q in (r.get("full_name") or "").lower()
                    or q in (r.get("employee_code") or "").lower()
                    or q in (r.get("review_period") or "").lower()
                    or q in (r.get("feedback") or "").lower()
                ]
        except Exception as exc:
            for w in self.perf_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.perf_list_scroll, text=f"Error loading reviews: {exc}").pack(padx=20, pady=20)
            return

        if not self.can_manage_performance:
            self._render_employee_performance_view(reviews)
            return

        columns = [
            {"label": "ID", "minsize": 46, "weight": 0, "anchor": "center"},
            {"label": "Employee", "minsize": 145, "weight": 2, "anchor": "w"},
            {"label": "Period", "minsize": 100, "weight": 1, "anchor": "center"},
            {"label": "Tech", "minsize": 50, "weight": 0, "anchor": "center"},
            {"label": "Quality", "minsize": 56, "weight": 0, "anchor": "center"},
            {"label": "Comm", "minsize": 52, "weight": 0, "anchor": "center"},
            {"label": "Punct.", "minsize": 60, "weight": 0, "anchor": "center"},
            {"label": "Score", "minsize": 68, "weight": 0, "anchor": "center"},
            {"label": "Feedback & Goals", "minsize": 210, "weight": 3, "anchor": "w"},
            {"label": "Status", "minsize": 82, "weight": 0, "anchor": "center"},
        ]
        if self.can_manage_performance:
            columns.append({"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"})

        rows: List[Dict[str, Any]] = []
        for rev in reviews:
            punct_val = rev.get("punctuality_rating")
            punct_str = f"{punct_val}/5" if punct_val is not None else "N/A"
            feedback_str = rev["feedback"]
            if rev["goals"]:
                feedback_str += f"  |  Goals: {rev['goals']}"
            bg = "#198754" if rev["status"] == "Finalized" else "#ffc107"
            fg = "white" if rev["status"] == "Finalized" else "black"

            row_entry: Dict[str, Any] = {
                "cells": [
                    {"text": f"#{rev['id']}", "bold": True},
                    {"text": f"{rev['full_name']} ({rev['employee_code']})", "bold": True, "wraplength": 155},
                    {"text": rev["review_period"]},
                    {"text": f"{rev['technical_rating']}/5"},
                    {"text": f"{rev['quality_rating']}/5"},
                    {"text": f"{rev['communication_rating']}/5"},
                    {"text": punct_str},
                    {"text": f"{rev['overall_score']:.2f}/5", "bold": True, "text_color": ("#0d6efd", "#4da3ff")},
                    {"text": feedback_str, "text_color": ("gray35", "gray70"), "wraplength": 230},
                    {"text": rev["status"], "badge_bg": bg, "badge_fg": fg},
                ]
            }
            if self.can_manage_performance:
                if rev["status"] == "Draft":
                    row_entry["cells"].append({"text": ""})
                    row_entry["actions"] = [
                        {
                            "text": "Edit",
                            "width": 52,
                            "command": lambda review=rev: self._open_edit_review_dialog(review),
                        },
                        {
                            "text": "Finalize",
                            "width": 72,
                            "fg_color": "#198754",
                            "hover_color": "#157347",
                            "command": lambda r_id=rev["id"]: self._handle_finalize(r_id),
                        },
                    ]
                else:
                    row_entry["cells"].append({"text": "Locked", "text_color": ("gray45", "gray60")})
            rows.append(row_entry)

        render_data_table(
            self.perf_list_scroll,
            columns,
            rows,
            "No performance reviews found matching current criteria.",
            cell_padx=6,
            cell_pady=7,
        )

    def _render_employee_performance_view(self, reviews: List[Dict[str, Any]]) -> None:
        """Compact Employee-only Finalized Appraisal summary + historical reviews list."""
        for w in self.perf_list_scroll.winfo_children():
            w.destroy()

        if not reviews:
            ctk.CTkLabel(
                self.perf_list_scroll,
                text="No finalized performance appraisals are available yet.",
                font=ctk.CTkFont(size=13),
                text_color=("gray45", "gray60"),
            ).pack(pady=40)
            return

        latest = reviews[0]
        top_card = ctk.CTkFrame(self.perf_list_scroll, fg_color=("gray90", "gray18"), corner_radius=8)
        top_card.pack(fill="x", padx=12, pady=(10, 12))

        hdr = ctk.CTkFrame(top_card, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(
            hdr,
            text=f"Latest Finalized Appraisal — {latest['review_period']}",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
        ).pack(side="left")
        ctk.CTkLabel(
            hdr,
            text=f"{latest['overall_score']:.2f} / 5.00",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=("#198754", "#20c997"),
        ).pack(side="right")

        scores_row = ctk.CTkFrame(top_card, fg_color="transparent")
        scores_row.pack(fill="x", padx=16, pady=(0, 8))
        punct_val = latest.get("punctuality_rating")
        for lbl, val in [
            ("Technical Skills", f"{latest['technical_rating']}/5"),
            ("Work Quality", f"{latest['quality_rating']}/5"),
            ("Communication", f"{latest['communication_rating']}/5"),
            ("Punctuality", f"{punct_val}/5" if punct_val is not None else "N/A"),
        ]:
            pill = ctk.CTkFrame(scores_row, fg_color=("gray84", "gray23"), corner_radius=6)
            pill.pack(side="left", expand=True, fill="x", padx=(0, 6))
            ctk.CTkLabel(pill, text=lbl, font=ctk.CTkFont(size=10), text_color=("gray45", "gray65")).pack(pady=(5, 0))
            ctk.CTkLabel(pill, text=val, font=ctk.CTkFont(size=13, weight="bold"), text_color=("#0d6efd", "#4da3ff")).pack(pady=(0, 5))

        ctk.CTkLabel(
            top_card,
            text=f"Feedback: {latest.get('feedback') or '—'}",
            font=ctk.CTkFont(size=12),
            anchor="w",
            wraplength=760,
            justify="left",
        ).pack(fill="x", padx=16, pady=(2, 4))
        if latest.get("goals"):
            ctk.CTkLabel(
                top_card,
                text=f"Development Goals: {latest['goals']}",
                font=ctk.CTkFont(size=12),
                text_color=("gray35", "gray72"),
                anchor="w",
                wraplength=760,
                justify="left",
            ).pack(fill="x", padx=16, pady=(0, 12))
        else:
            ctk.CTkFrame(top_card, height=8, fg_color="transparent").pack()

        ctk.CTkLabel(
            self.perf_list_scroll,
            text="Finalized Appraisal History",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(2, 4))

        hist_host = ctk.CTkFrame(self.perf_list_scroll, fg_color="transparent")
        hist_host.pack(fill="x", padx=8, pady=(0, 10))
        hist_cols = [
            {"label": "Period", "minsize": 100, "weight": 1, "anchor": "center"},
            {"label": "Tech", "minsize": 52, "weight": 0, "anchor": "center"},
            {"label": "Quality", "minsize": 58, "weight": 0, "anchor": "center"},
            {"label": "Comm", "minsize": 54, "weight": 0, "anchor": "center"},
            {"label": "Punct.", "minsize": 60, "weight": 0, "anchor": "center"},
            {"label": "Score", "minsize": 70, "weight": 0, "anchor": "center"},
            {"label": "Feedback & Goals", "minsize": 240, "weight": 3, "anchor": "w"},
            {"label": "Status", "minsize": 84, "weight": 0, "anchor": "center"},
        ]
        hist_rows = []
        for rev in reviews:
            pv = rev.get("punctuality_rating")
            ps = f"{pv}/5" if pv is not None else "N/A"
            fb = rev["feedback"] + (f"  |  Goals: {rev['goals']}" if rev.get("goals") else "")
            hist_rows.append(
                {
                    "cells": [
                        {"text": rev["review_period"], "bold": True},
                        {"text": f"{rev['technical_rating']}/5"},
                        {"text": f"{rev['quality_rating']}/5"},
                        {"text": f"{rev['communication_rating']}/5"},
                        {"text": ps},
                        {"text": f"{rev['overall_score']:.2f}/5", "bold": True, "text_color": ("#0d6efd", "#4da3ff")},
                        {"text": fb, "text_color": ("gray35", "gray70"), "wraplength": 280},
                        {"text": rev["status"], "badge_bg": "#198754", "badge_fg": "white"},
                    ]
                }
            )
        render_data_table(hist_host, hist_cols, hist_rows, "No finalized appraisals found.", cell_padx=7, cell_pady=7)

    def _open_create_review_dialog(self) -> None:
        employees = list_employees(self.session, status="Active")
        if not employees:
            messagebox.showwarning("Notice", "No active employees found to evaluate.")
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title("Create Performance Review")
        dialog.geometry("480x620")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}
        emp_options = list(emp_map.keys())

        ctk.CTkLabel(scroll, text="Select Employee *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        emp_dropdown = ctk.CTkOptionMenu(scroll, values=emp_options)
        emp_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Review Period (e.g. October 2026) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        period_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. October 2026")
        period_entry.pack(fill="x", pady=(0, 8))

        overall_preview_label = ctk.CTkLabel(
            scroll,
            text="Calculated Overall Score: 4.00 / 5.00 (Equal 4-criteria weight)",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#0d6efd", "#4da3ff"),
        )

        def update_score_preview(*_args):
            try:
                t = int(tech_opt.get())
                q = int(qual_opt.get())
                c = int(comm_opt.get())
                p = int(punct_opt.get())
                avg = round((t + q + c + p) / 4.0, 2)
                overall_preview_label.configure(
                    text=f"Calculated Overall Score: {avg:.2f} / 5.00 (Equal 4-criteria weight)"
                )
            except Exception:
                pass

        def make_rating_selector(title):
            ctk.CTkLabel(scroll, text=f"{title} Rating (1-5) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
            opt = ctk.CTkOptionMenu(scroll, values=["1", "2", "3", "4", "5"], command=lambda _v: update_score_preview())
            opt.set("4")
            opt.pack(fill="x", pady=(0, 8))
            return opt

        tech_opt = make_rating_selector("Technical Skills")
        qual_opt = make_rating_selector("Work Quality")
        comm_opt = make_rating_selector("Communication")
        punct_opt = make_rating_selector("Punctuality")
        overall_preview_label.pack(anchor="w", pady=(2, 8))
        update_score_preview()

        ctk.CTkLabel(scroll, text="Evaluation Feedback / Comments *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        feedback_entry = ctk.CTkTextbox(scroll, height=70)
        feedback_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Future Development Goals", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        goals_entry = ctk.CTkEntry(scroll, placeholder_text="Optional goals")
        goals_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Review Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        status_opt = ctk.CTkOptionMenu(scroll, values=["Draft", "Finalized"])
        status_opt.set("Draft")
        status_opt.pack(fill="x", pady=(0, 10))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def save():
            try:
                create_review(
                    self.session,
                    employee_id=emp_map.get(emp_dropdown.get()),
                    review_period=period_entry.get().strip(),
                    technical_rating=int(tech_opt.get()),
                    quality_rating=int(qual_opt.get()),
                    communication_rating=int(comm_opt.get()),
                    punctuality_rating=int(punct_opt.get()),
                    feedback=feedback_entry.get("1.0", "end").strip(),
                    goals=goals_entry.get().strip() or None,
                    status=status_opt.get(),
                )
                dialog.destroy()
                self.load_reviews()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Save Review", fg_color="#198754", hover_color="#157347", command=save).pack(
            side="left", expand=True, padx=(0, 6)
        )
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(
            side="right", expand=True, padx=(6, 0)
        )

    def _handle_finalize(self, review_id: int) -> None:
        if messagebox.askyesno(
            "Finalize Review",
            "Are you sure you want to finalize this review?\n"
            "Once finalized, ratings and comments cannot be modified.",
        ):
            try:
                finalize_review(self.session, review_id)
                self.load_reviews()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))

    def _open_edit_review_dialog(self, rev: Dict[str, Any]) -> Optional[ctk.CTkToplevel]:
        """Allow Admin/HR to edit Draft 4-criteria performance reviews before Finalized lock."""
        if rev.get("status") == "Finalized":
            messagebox.showinfo("Locked", "Finalized performance reviews cannot be modified.")
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Draft Review — #{rev['id']} ({rev['full_name']})")
        dialog.geometry("470x580")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            scroll,
            text=f"Employee: {rev['full_name']} ({rev['employee_code']})  •  Cycle: {rev['review_period']}",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ratings = ["1", "2", "3", "4", "5"]
        ctk.CTkLabel(scroll, text="Technical Skills (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        tech_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        tech_opt.set(str(rev["technical_rating"]))
        tech_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Work Quality (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        qual_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        qual_opt.set(str(rev["quality_rating"]))
        qual_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Communication (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        comm_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        comm_opt.set(str(rev["communication_rating"]))
        comm_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Punctuality (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        punct_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        punct_opt.set(str(rev.get("punctuality_rating") or 3))
        punct_opt.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Feedback *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        fb_box = ctk.CTkTextbox(scroll, height=70)
        fb_box.insert("1.0", rev.get("feedback") or "")
        fb_box.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Goals / Action Plan", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        goals_box = ctk.CTkTextbox(scroll, height=55)
        if rev.get("goals"):
            goals_box.insert("1.0", rev["goals"])
        goals_box.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_lbl.pack(fill="x", pady=(0, 6))

        def save():
            try:
                update_review(
                    self.session,
                    rev["id"],
                    technical_rating=int(tech_opt.get()),
                    quality_rating=int(qual_opt.get()),
                    communication_rating=int(comm_opt.get()),
                    punctuality_rating=int(punct_opt.get()),
                    feedback=fb_box.get("1.0", "end").strip(),
                    goals=goals_box.get("1.0", "end").strip() or None,
                )
                dialog.destroy()
                self.load_reviews()
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(scroll, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Save Draft", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
        return dialog

    def _setup_tasks_tab(self) -> None:
        self.tab_tasks.grid_rowconfigure(2, weight=1)
        self.tab_tasks.grid_columnconfigure(0, weight=1)

        ctrl_bar = ctk.CTkFrame(self.tab_tasks, fg_color="transparent")
        ctrl_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w")
        self.task_search_entry = ctk.CTkEntry(
            left_box,
            placeholder_text="Search task title or assignee...",
            width=250,
        )
        self.task_search_entry.pack(side="left", padx=(0, 6))
        self.task_search_entry.bind("<Return>", lambda _e: self.load_tasks())
        ctk.CTkButton(left_box, text="Search", width=74, command=self.load_tasks).pack(side="left")

        right_btns = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_btns.grid(row=0, column=1, sticky="e")

        def _count_task_filters() -> int:
            cnt = 0
            if self.task_status_filter_opt.get() != "All Statuses":
                cnt += 1
            if self.task_priority_filter_opt.get() != "All Priorities":
                cnt += 1
            if self.task_due_date_entry.get().strip():
                cnt += 1
            if self.can_manage_tasks and hasattr(self, "task_assignee_filter_opt") and self.task_assignee_filter_opt.get() != "All Assignees":
                cnt += 1
            return cnt

        def _snap_tasks() -> None:
            self._task_filter_snap = {
                "status": self.task_status_filter_opt.get(),
                "priority": self.task_priority_filter_opt.get(),
                "due": self.task_due_date_entry.get(),
                "assignee": self.task_assignee_filter_opt.get() if hasattr(self, "task_assignee_filter_opt") else "All Assignees",
            }

        def _restore_tasks() -> None:
            if not self._task_filter_snap:
                return
            self.task_status_filter_opt.set(self._task_filter_snap.get("status", "All Statuses"))
            self.task_priority_filter_opt.set(self._task_filter_snap.get("priority", "All Priorities"))
            self.task_due_date_entry.delete(0, "end")
            self.task_due_date_entry.insert(0, self._task_filter_snap.get("due", ""))
            if hasattr(self, "task_assignee_filter_opt"):
                self.task_assignee_filter_opt.set(self._task_filter_snap.get("assignee", "All Assignees"))

        def _clear_task_filters() -> None:
            self.task_status_filter_opt.set("All Statuses")
            self.task_priority_filter_opt.set("All Priorities")
            self.task_due_date_entry.delete(0, "end")
            if hasattr(self, "task_assignee_filter_opt"):
                self.task_assignee_filter_opt.set("All Assignees")
            self.load_tasks()

        self.task_filter_popover = FilterOverlayPopover(
            button_parent=right_btns,
            overlay_parent=self.tab_tasks,
            title="Filter Options",
            on_apply=self.load_tasks,
            on_clear=_clear_task_filters,
            count_active=_count_task_filters,
            panel_width=305,
            on_open=_snap_tasks,
            on_cancel=_restore_tasks,
        )
        self.task_filter_popover.button.pack(side="left", padx=(0, 8))

        pop_t = self.task_filter_popover.body
        ctk.CTkLabel(pop_t, text="Task Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.task_status_filter_opt = ctk.CTkOptionMenu(
            pop_t, values=["All Statuses", "Pending", "In Progress", "Completed", "Cancelled"], width=260
        )
        self.task_status_filter_opt.set("All Statuses")
        self.task_status_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_t, text="Priority", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.task_priority_filter_opt = ctk.CTkOptionMenu(
            pop_t, values=["All Priorities", "Critical", "High", "Medium", "Low"], width=260
        )
        self.task_priority_filter_opt.set("All Priorities")
        self.task_priority_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_t, text="Due / Deadline Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.task_due_date_entry = ctk.CTkEntry(pop_t, placeholder_text="YYYY-MM-DD")
        self.task_due_date_entry.pack(fill="x", pady=(0, 6))
        self.task_due_date_entry.bind("<Return>", lambda _e: self.task_filter_popover._handle_apply())

        if self.can_manage_tasks:
            emps = list_employees(self.session)
            self._task_emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in emps}
            ctk.CTkLabel(pop_t, text="Assignee", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
                fill="x", pady=(0, 2)
            )
            self.task_assignee_filter_opt = ctk.CTkOptionMenu(
                pop_t, values=["All Assignees"] + list(self._task_emp_map.keys()), width=260
            )
            self.task_assignee_filter_opt.set("All Assignees")
            self.task_assignee_filter_opt.pack(fill="x", pady=(0, 4))

        if self.can_manage_tasks:
            self.dl_req_btn = ctk.CTkButton(
                right_btns,
                text="Deadline Requests",
                width=145,
                fg_color="#fd7e14",
                hover_color="#e06b0b",
                font=ctk.CTkFont(size=11, weight="bold"),
                command=self._open_deadline_requests_dialog,
            )
            self.dl_req_btn.pack(side="left", padx=(0, 8))

            ctk.CTkButton(
                right_btns,
                text="+ New Task",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_create_task_dialog,
            ).pack(side="left")
        elif self.can_request_task_ext:
            ctk.CTkButton(
                right_btns,
                text="My Extension Requests",
                width=165,
                fg_color="gray45",
                hover_color="gray35",
                command=self._open_deadline_requests_dialog,
            ).pack(side="left")

        self.task_active_bar = ActiveFilterSummaryBar(self.tab_tasks)

        self.tasks_list_scroll = ctk.CTkScrollableFrame(self.tab_tasks, fg_color=("gray95", "gray14"), corner_radius=8)
        self.tasks_list_scroll.grid(row=2, column=0, sticky="nsew")

    def load_tasks(self) -> Any:
        """Fetch and display tasks in structured multi-column table format."""
        status_val = None
        if hasattr(self, "task_status_filter_opt"):
            val = self.task_status_filter_opt.get()
            if val != "All Statuses":
                status_val = val

        prio_val = None
        if hasattr(self, "task_priority_filter_opt"):
            val = self.task_priority_filter_opt.get()
            if val != "All Priorities":
                prio_val = val

        due_val = (
            self.task_due_date_entry.get().strip()
            if hasattr(self, "task_due_date_entry") and self.task_due_date_entry.get().strip()
            else None
        )
        if due_val:
            try:
                datetime.strptime(due_val, "%Y-%m-%d")
            except ValueError:
                messagebox.showerror("Invalid Due Date Filter", "Due / Deadline Date must be in YYYY-MM-DD format.")
                return False

        assignee_id = None
        if self.can_manage_tasks and hasattr(self, "task_assignee_filter_opt"):
            a_lbl = self.task_assignee_filter_opt.get()
            if a_lbl != "All Assignees":
                assignee_id = self._task_emp_map.get(a_lbl)

        chips = []
        if status_val:
            def _rm_tst():
                self.task_status_filter_opt.set("All Statuses")
                self.load_tasks()
            chips.append(("status", f"Status: {status_val}", _rm_tst))
        if prio_val:
            def _rm_tpr():
                self.task_priority_filter_opt.set("All Priorities")
                self.load_tasks()
            chips.append(("prio", f"Priority: {prio_val}", _rm_tpr))
        if due_val:
            def _rm_tdue():
                self.task_due_date_entry.delete(0, "end")
                self.load_tasks()
            chips.append(("due", f"Due: {due_val}", _rm_tdue))
        if assignee_id is not None:
            a_short = self.task_assignee_filter_opt.get().split(" (")[0]
            def _rm_tass():
                self.task_assignee_filter_opt.set("All Assignees")
                self.load_tasks()
            chips.append(("assignee", f"Assignee: {a_short}", _rm_tass))

        if hasattr(self, "task_filter_popover"):
            self.task_filter_popover.refresh_badge()
        if hasattr(self, "task_active_bar"):
            if chips:
                self.task_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.task_active_bar.set_chips(chips)

        try:
            tasks = list_tasks(
                self.session,
                assigned_to_employee_id=assignee_id,
                status=status_val,
                priority=prio_val,
                due_date=due_val,
            )
            q = self.task_search_entry.get().strip().lower() if hasattr(self, "task_search_entry") and self.task_search_entry.get().strip() else None
            if q:
                tasks = [
                    t for t in tasks
                    if q in (t.get("title") or "").lower()
                    or q in (t.get("assigned_to_name") or "").lower()
                    or q in (t.get("employee_code") or "").lower()
                ]
            if self.can_manage_tasks and hasattr(self, "dl_req_btn"):
                try:
                    p_dl = len(list_task_deadline_requests(self.session, status="Pending"))
                    self.dl_req_btn.configure(text=f"Deadline Requests ({p_dl})")
                except Exception:
                    pass
        except Exception as exc:
            for w in self.tasks_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.tasks_list_scroll, text=f"Error loading tasks: {exc}").pack(padx=20, pady=20)
            return

        columns = [
            {"label": "ID", "minsize": 44, "weight": 0, "anchor": "center"},
            {"label": "Task Title", "minsize": 165, "weight": 2, "anchor": "w"},
            {"label": "Assigned To", "minsize": 135, "weight": 2, "anchor": "w"},
            {"label": "Priority", "minsize": 74, "weight": 0, "anchor": "center"},
            {"label": "Due Date", "minsize": 96, "weight": 0, "anchor": "center"},
            {"label": "Deadline Date", "minsize": 102, "weight": 0, "anchor": "center"},
            {"label": "Assigned By", "minsize": 90, "weight": 1, "anchor": "center"},
            {"label": "Status", "minsize": 86, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 114, "weight": 0, "anchor": "center"},
        ]

        prio_colors = {
            "Critical": "#dc3545",
            "High": "#fd7e14",
            "Medium": "#0d6efd",
            "Low": "#6c757d",
        }
        status_colors = {
            "Pending": ("#ffc107", "black"),
            "In Progress": ("#0dcaf0", "black"),
            "Completed": ("#198754", "white"),
            "Cancelled": ("#6c757d", "white"),
        }

        today_str = date.today().isoformat()
        rows: List[Dict[str, Any]] = []
        for task in tasks:
            title_cell = _short_task_title(task["title"], max_words=4)
            p_bg = prio_colors.get(task["priority"], "#6c757d")
            s_bg, s_fg = status_colors.get(task["status"], ("#6c757d", "white"))
            is_due_overdue = bool(
                task.get("due_date")
                and task["status"] in ("Pending", "In Progress")
                and task["due_date"] < today_str
            )
            is_deadline_overdue = bool(
                task.get("deadline_date")
                and task["status"] in ("Pending", "In Progress")
                and task["deadline_date"] < today_str
            )
            due_text = f"⚠ {task['due_date']}" if is_due_overdue else (task["due_date"] or "—")
            deadline_text = (
                f"⚠ {task['deadline_date']}" if is_deadline_overdue else (task.get("deadline_date") or "—")
            )

            overlay_items: List[Dict[str, Any]] = [
                {
                    "text": "View Details",
                    "fg_color": ("gray84", "gray26"),
                    "hover_color": ("gray74", "gray34"),
                    "text_color": ("black", "white"),
                    "command": lambda t=task: self._open_task_details_dialog(t),
                }
            ]
            if self.can_manage_tasks:
                if task["status"] != "Completed":
                    overlay_items.append(
                        {
                            "text": "Edit Task",
                            "fg_color": "#0d6efd",
                            "hover_color": "#0b5ed7",
                            "text_color": "white",
                            "bold": True,
                            "command": lambda t=task: self._open_edit_task_dialog(t),
                        }
                    )
                next_options = [s for s in STATUSES if s != task["status"]]
                if next_options:
                    overlay_items.append({"separator": True})
                    for next_st in next_options:
                        overlay_items.append(
                            {
                                "text": f"Move To: {next_st}",
                                "fg_color": ("gray86", "#232d3b"),
                                "hover_color": ("#0d6efd", "#1f538d"),
                                "text_color": ("black", "white"),
                                "command": lambda ns=next_st, t_id=task["id"]: self._change_status(t_id, ns),
                            }
                        )
                overlay_items.append({"separator": True})
                overlay_items.append(
                    {
                        "text": "Delete Task",
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "text_color": "white",
                        "bold": True,
                        "command": lambda t_id=task["id"], t_title=task["title"]: self._confirm_delete(t_id, t_title),
                    }
                )
            else:
                if task["status"] == "Pending":
                    overlay_items.append(
                        {
                            "text": "Start Work",
                            "fg_color": "#0d6efd",
                            "hover_color": "#0b5ed7",
                            "text_color": "white",
                            "bold": True,
                            "command": lambda t_id=task["id"]: self._change_status(t_id, "In Progress"),
                        }
                    )
                elif task["status"] == "In Progress":
                    overlay_items.append(
                        {
                            "text": "✔ Complete Task",
                            "fg_color": "#198754",
                            "hover_color": "#157347",
                            "text_color": "white",
                            "bold": True,
                            "command": lambda t_id=task["id"]: self._change_status(t_id, "Completed"),
                        }
                    )
                if self.can_request_task_ext and task["status"] in ("Pending", "In Progress"):
                    overlay_items.append(
                        {
                            "text": "Extend Deadline",
                            "fg_color": "#fd7e14",
                            "hover_color": "#e06b0b",
                            "text_color": "white",
                            "bold": True,
                            "command": lambda t=task: self._open_extension_request_dialog(t),
                        }
                    )

            actions: List[Dict[str, Any]] = [
                {
                    "type": "action_overlay",
                    "text": "Actions ▾",
                    "width": 102,
                    "overlay_title": f"Task #{task['id']} Actions",
                    "items": overlay_items,
                }
            ]

            rows.append(
                {
                    "cells": [
                        {"text": f"#{task['id']}", "bold": True},
                        {"text": title_cell, "bold": True, "wraplength": 185},
                        {"text": f"{task['assigned_to_name']} ({task['employee_code']})", "wraplength": 145},
                        {"text": task["priority"], "badge_bg": p_bg, "badge_fg": "white"},
                        {"text": due_text, "bold": is_due_overdue, "text_color": "#dc3545" if is_due_overdue else None},
                        {"text": deadline_text, "bold": is_deadline_overdue, "text_color": "#dc3545" if is_deadline_overdue else None},
                        {"text": task.get("created_by_name") or "System"},
                        {"text": task["status"], "badge_bg": s_bg, "badge_fg": s_fg},
                        {"text": "—" if not actions else ""},
                    ],
                    "actions": actions or None,
                }
            )

        render_data_table(
            self.tasks_list_scroll,
            columns,
            rows,
            "No tasks found matching current filter criteria.",
            cell_padx=6,
            cell_pady=7,
        )

    def _open_create_task_dialog(self) -> Optional[ctk.CTkToplevel]:
        employees = list_employees(self.session, status="Active")
        if not employees:
            messagebox.showwarning("Notice", "No active employees available for task assignment.")
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title("Assign New Task")
        dialog.geometry("470x540")
        dialog.minsize(430, 460)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.grid_rowconfigure(0, weight=1)
        dialog.grid_columnconfigure(0, weight=1)

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew", padx=16, pady=(14, 6))

        ctk.CTkLabel(scroll, text="Task Title *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        title_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. Audit Q01 verification logs")
        title_entry.pack(fill="x", pady=(0, 8))

        emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}
        emp_options = list(emp_map.keys())

        ctk.CTkLabel(scroll, text="Assign To *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        emp_dropdown = ctk.CTkOptionMenu(scroll, values=emp_options)
        emp_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Priority Level *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        prio_dropdown = ctk.CTkOptionMenu(scroll, values=PRIORITIES)
        prio_dropdown.set("Medium")
        prio_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Due Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        due_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        due_entry.insert(0, (date.today() + timedelta(days=5)).isoformat())
        due_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Deadline Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        deadline_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        deadline_entry.insert(0, (date.today() + timedelta(days=7)).isoformat())
        deadline_entry.pack(fill="x", pady=(0, 4))

        preset_bar = ctk.CTkFrame(scroll, fg_color="transparent")
        preset_bar.pack(fill="x", pady=(0, 8))

        def _set_deadline_offset(days: int) -> None:
            deadline_entry.delete(0, "end")
            deadline_entry.insert(0, (date.today() + timedelta(days=days)).isoformat())

        for label, d_off in [("Today", 0), ("+3 Days", 3), ("+7 Days", 7), ("+14 Days", 14)]:
            ctk.CTkButton(
                preset_bar,
                text=label,
                width=68,
                height=24,
                fg_color=("gray78", "gray26"),
                hover_color=("gray68", "gray34"),
                text_color=("black", "white"),
                font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda o=d_off: _set_deadline_offset(o),
            ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(scroll, text="Task Description", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        desc_entry = ctk.CTkTextbox(scroll, height=74)
        desc_entry.pack(fill="x", pady=(0, 10))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11), wraplength=400)
        err_label.pack(fill="x", pady=(0, 4))

        def save():
            deadline_val = deadline_entry.get().strip()
            if not deadline_val:
                err_label.configure(text="Please enter or select a Deadline Date (YYYY-MM-DD).")
                return
            try:
                create_task(
                    self.session,
                    title=title_entry.get().strip(),
                    assigned_to_employee_id=emp_map.get(emp_dropdown.get()),
                    description=desc_entry.get("1.0", "end").strip() or None,
                    priority=prio_dropdown.get(),
                    due_date=due_entry.get().strip() or None,
                    deadline_date=deadline_val,
                )
                dialog.destroy()
                self.load_tasks()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color=("gray90", "gray16"))
        btn_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(4, 14))
        ctk.CTkButton(btn_row, text="Assign Task", fg_color="#198754", hover_color="#157347", height=32, command=save).pack(
            side="left", expand=True, padx=(10, 6), pady=8
        )
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", height=32, command=dialog.destroy).pack(
            side="right", expand=True, padx=(6, 10), pady=8
        )
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.due_entry = due_entry
        dialog.deadline_entry = deadline_entry
        return dialog

    def _change_status(self, task_id: int, new_status: str) -> None:
        try:
            update_task_status(self.session, task_id, new_status)
            self.load_tasks()
        except Exception as exc:
            messagebox.showerror("Task Error", str(exc))

    def _confirm_delete(self, task_id: int, task_title: str) -> None:
        if messagebox.askyesno("Confirm Deletion", f"Permanently delete task '{task_title}'?"):
            try:
                delete_task(self.session, task_id)
                self.load_tasks()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))

    def _open_edit_review_dialog(self, rev: Dict[str, Any]) -> Optional[ctk.CTkToplevel]:
        """Allow Admin/HR to edit Draft 4-criteria performance reviews before Finalized lock."""
        if rev.get("status") == "Finalized":
            messagebox.showinfo("Locked", "Finalized performance reviews cannot be modified.")
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Draft Review — #{rev['id']} ({rev['full_name']})")
        dialog.geometry("470x580")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            scroll,
            text=f"Employee: {rev['full_name']} ({rev['employee_code']})  •  Cycle: {rev['review_period']}",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ratings = ["1", "2", "3", "4", "5"]
        ctk.CTkLabel(scroll, text="Technical Skills (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        tech_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        tech_opt.set(str(rev["technical_rating"]))
        tech_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Work Quality (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        qual_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        qual_opt.set(str(rev["quality_rating"]))
        qual_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Communication (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        comm_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        comm_opt.set(str(rev["communication_rating"]))
        comm_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(scroll, text="Punctuality (1–5)", font=ctk.CTkFont(size=11)).pack(anchor="w")
        punct_opt = ctk.CTkOptionMenu(scroll, values=ratings)
        punct_opt.set(str(rev.get("punctuality_rating") or 3))
        punct_opt.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Feedback *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        fb_box = ctk.CTkTextbox(scroll, height=70)
        fb_box.insert("1.0", rev.get("feedback") or "")
        fb_box.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Goals / Action Plan", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        goals_box = ctk.CTkTextbox(scroll, height=55)
        if rev.get("goals"):
            goals_box.insert("1.0", rev["goals"])
        goals_box.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_lbl.pack(fill="x", pady=(0, 6))

        def save():
            try:
                update_review(
                    self.session,
                    rev["id"],
                    technical_rating=int(tech_opt.get()),
                    quality_rating=int(qual_opt.get()),
                    communication_rating=int(comm_opt.get()),
                    punctuality_rating=int(punct_opt.get()),
                    feedback=fb_box.get("1.0", "end").strip(),
                    goals=goals_box.get("1.0", "end").strip() or None,
                )
                dialog.destroy()
                self.load_reviews()
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(scroll, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Save Draft", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
        return dialog

    def _open_task_details_dialog(self, task: Dict[str, Any]) -> ctk.CTkToplevel:
        """Read-only modal displaying full Task title, description, assignee, and schedule."""
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Task Details — #{task['id']}")
        dlg.geometry("500x390")
        dlg.minsize(440, 340)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        meta = ctk.CTkFrame(dlg, fg_color=("gray90", "gray18"), corner_radius=6)
        meta.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        pairs = [
            ("Title", str(task.get("title") or "")),
            ("Assigned To", f"{task.get('assigned_to_name', '')} ({task.get('employee_code', '')})"),
            ("Priority", str(task.get("priority") or "")),
            ("Status", str(task.get("status") or "")),
            ("Due Date", str(task.get("due_date") or "—")),
            ("Deadline Date", str(task.get("deadline_date") or "—")),
            ("Assigned By", str(task.get("created_by_name") or "System")),
        ]
        for label, val in pairs:
            rf = ctk.CTkFrame(meta, fg_color="transparent")
            rf.pack(fill="x", padx=12, pady=2)
            ctk.CTkLabel(rf, text=f"{label}:", width=105, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
            ctk.CTkLabel(rf, text=val, anchor="w", wraplength=330, font=ctk.CTkFont(size=11)).pack(side="left", fill="x", expand=True)

        desc_box = ctk.CTkTextbox(dlg, wrap="word", font=ctk.CTkFont(size=11))
        desc_box.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        desc_box.insert("1.0", task.get("description") or "No detailed description provided.")
        desc_box.configure(state="disabled")

        ctk.CTkButton(dlg, text="Close", width=105, command=dlg.destroy).grid(row=2, column=0, pady=(2, 14))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        return dlg

    def _open_edit_task_dialog(self, task: Dict[str, Any]) -> Optional[ctk.CTkToplevel]:
        """Allow Admin/HR Manager to edit title, description, assignee, priority, and due date."""
        if task.get("status") == "Completed":
            messagebox.showinfo("Completed Task", "Completed tasks cannot be modified.")
            return None

        employees = list_employees(self.session, status="Active")
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Task — #{task['id']}")
        dialog.geometry("460x480")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(scroll, text="Task Title *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        title_e = ctk.CTkEntry(scroll)
        title_e.insert(0, task["title"])
        title_e.pack(fill="x", pady=(0, 8))

        emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}
        emp_opts = list(emp_map.keys())
        cur_emp_lbl = f"{task.get('assigned_to_name', '')} ({task.get('employee_code', '')})"

        ctk.CTkLabel(scroll, text="Assign To *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        emp_dd = ctk.CTkOptionMenu(scroll, values=emp_opts or [cur_emp_lbl])
        if cur_emp_lbl in emp_opts:
            emp_dd.set(cur_emp_lbl)
        emp_dd.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Priority *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        prio_dd = ctk.CTkOptionMenu(scroll, values=PRIORITIES)
        prio_dd.set(task["priority"])
        prio_dd.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Due Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        due_e = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        if task.get("due_date"):
            due_e.insert(0, task["due_date"])
        due_e.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Deadline Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        deadline_e = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        if task.get("deadline_date"):
            deadline_e.insert(0, task["deadline_date"])
        deadline_e.pack(fill="x", pady=(0, 4))

        edit_presets = ctk.CTkFrame(scroll, fg_color="transparent")
        edit_presets.pack(fill="x", pady=(0, 8))
        for label, d_off in [("Today", 0), ("+3 Days", 3), ("+7 Days", 7), ("+14 Days", 14)]:
            ctk.CTkButton(
                edit_presets,
                text=label,
                width=68,
                height=24,
                fg_color=("gray78", "gray26"),
                hover_color=("gray68", "gray34"),
                text_color=("black", "white"),
                font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda o=d_off: (deadline_e.delete(0, "end"), deadline_e.insert(0, (date.today() + timedelta(days=o)).isoformat())),
            ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(scroll, text="Task Description", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        desc_b = ctk.CTkTextbox(scroll, height=80)
        if task.get("description"):
            desc_b.insert("1.0", task["description"])
        desc_b.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_lbl.pack(fill="x", pady=(0, 6))

        def save():
            try:
                update_task(
                    self.session,
                    task["id"],
                    title=title_e.get().strip(),
                    description=desc_b.get("1.0", "end").strip(),
                    assigned_to_employee_id=emp_map.get(emp_dd.get()),
                    priority=prio_dd.get(),
                    due_date=due_e.get().strip(),
                    deadline_date=deadline_e.get().strip(),
                )
                dialog.destroy()
                self.load_tasks()
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(scroll, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Save Task", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
        return dialog

    def _open_extension_request_dialog(self, task: Dict[str, Any]) -> ctk.CTkToplevel:
        """Employee form to submit a Pending deadline extension request for an assigned task."""
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Request Deadline Extension — Task #{task['id']}")
        dlg.geometry("430x330")
        dlg.resizable(False, False)
        dlg.grab_set()

        frame = ctk.CTkFrame(dlg, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(
            frame,
            text=f"Task: {_short_task_title(task['title'])} (Current Due: {task.get('due_date') or 'None'})",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(frame, text="Proposed New Due Date (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        due_e = ctk.CTkEntry(frame, placeholder_text="YYYY-MM-DD")
        due_e.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(frame, text="Reason *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        rsn_e = ctk.CTkEntry(frame, placeholder_text="Provide reason for deadline extension")
        rsn_e.pack(fill="x", pady=(0, 8))

        err_lbl = ctk.CTkLabel(frame, text="", text_color="#dc3545", font=ctk.CTkFont(size=11), wraplength=380)
        err_lbl.pack(fill="x", pady=(0, 8))

        def submit():
            try:
                submit_task_deadline_request(self.session, task["id"], due_e.get().strip(), rsn_e.get().strip())
                dlg.destroy()
                getattr(self.winfo_toplevel(), "refresh_notifications", lambda: None)()
                messagebox.showinfo("Extension Requested", "Your deadline extension request is Pending Admin/HR review.")
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Submit Request", fg_color="#fd7e14", hover_color="#e06b0b", command=submit).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dlg.destroy).pack(side="right", expand=True, padx=(6, 0))
        return dlg

    def _open_deadline_requests_dialog(self) -> ctk.CTkToplevel:
        """Review Task Deadline Extension requests (Approve/Reject for Admin/HR; Read-Only for Employee)."""
        dlg = ctk.CTkToplevel(self)
        dlg.title("Task Deadline Extension Requests")
        dlg.geometry("820x460")
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            dlg,
            text="Task Deadline Extension Requests",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))

        scroll = ctk.CTkScrollableFrame(dlg, fg_color=("gray95", "gray14"), corner_radius=8)
        scroll.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))

        def render_reqs():
            reqs = list_task_deadline_requests(self.session)
            cols = [
                {"label": "Req ID", "minsize": 56, "weight": 0, "anchor": "center"},
                {"label": "Task", "minsize": 145, "weight": 1, "anchor": "w"},
                {"label": "Employee", "minsize": 125, "weight": 1, "anchor": "w"},
                {"label": "Due Change", "minsize": 145, "weight": 0, "anchor": "center"},
                {"label": "Reason / Remarks", "minsize": 175, "weight": 2, "anchor": "w"},
                {"label": "Status", "minsize": 78, "weight": 0, "anchor": "center"},
                {"label": "Actions", "minsize": 140 if self.can_manage_tasks else 80, "weight": 0, "anchor": "center"},
            ]
            st_pal = {"Pending": ("#ffc107", "black"), "Approved": ("#198754", "white"), "Rejected": ("#dc3545", "white")}
            rows_d = []
            for rq in reqs:
                bg, fg = st_pal.get(rq["status"], ("#6c757d", "white"))
                dl_chg = f"{rq['current_due_date'] or 'None'} → {rq['requested_due_date']}"
                txt = rq["reason"]
                if rq.get("reviewer_remarks"):
                    txt += f" | Review: {rq['reviewer_remarks']}"
                acts = None
                if self.can_manage_tasks and rq["status"] == "Pending":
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
                rows_d.append(
                    {
                        "cells": [
                            {"text": f"#{rq['id']}", "bold": True},
                            {"text": _short_task_title(rq["task_title"]), "bold": True},
                            {"text": f"{rq['full_name']} ({rq['employee_code']})"},
                            {"text": dl_chg},
                            {"text": txt, "wraplength": 180},
                            {"text": rq["status"], "badge_bg": bg, "badge_fg": fg},
                            {"text": rq["reviewer_name"] or "—" if not acts else ""},
                        ],
                        "actions": acts,
                    }
                )
            render_data_table(scroll, cols, rows_d, "No deadline extension requests found.", cell_padx=6, cell_pady=6)

        def _decide(rid: int, approve: bool, remarks: str = ""):
            try:
                decide_task_deadline_request(self.session, rid, approve, reviewer_remarks=remarks)
                render_reqs()
                self.load_tasks()
                getattr(self.winfo_toplevel(), "refresh_notifications", lambda: None)()
            except Exception as exc:
                messagebox.showerror("Decision Error", str(exc))

        def _prompt_reject(rid: int):
            p = ctk.CTkToplevel(dlg)
            p.title(f"Reject Extension #{rid}")
            p.geometry("380x190")
            p.grab_set()
            ctk.CTkLabel(p, text="Rejection Reason *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=16, pady=(14, 4))
            re_e = ctk.CTkEntry(p, placeholder_text="Enter reason for rejection")
            re_e.pack(fill="x", padx=16, pady=(0, 10))
            def go():
                _decide(rid, False, re_e.get().strip())
                p.destroy()
            ctk.CTkButton(p, text="Confirm Reject", fg_color="#dc3545", command=go).pack(pady=6)

        render_reqs()
        ctk.CTkButton(dlg, text="Close", width=105, command=dlg.destroy).grid(row=2, column=0, pady=(4, 12))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        return dlg
