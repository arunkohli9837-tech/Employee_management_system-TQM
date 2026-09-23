"""
Performance Management Page for Employee Management System.

Implements Module 7:
- Periodic performance evaluation across criteria (Technical, Quality, Communication: 1-5 stars)
- Overall composite score calculation
- Draft review creation and finalization locking
- Employee self-service review access with read-only protection
- Audit logging on evaluation state changes
"""

from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.employee_service import list_employees
from app.services.performance_service import (
    PerformanceValidationError,
    create_review,
    finalize_review,
    get_review,
    list_reviews,
)
from app.services.rbac import PERM_PERFORMANCE_MANAGE_ALL, has_permission
from app.services.session import SessionManager, UserSession


class PerformancePage(ctk.CTkFrame):
    """View managing employee appraisals, performance ratings, and reviews."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_PERFORMANCE_MANAGE_ALL)

        self._setup_layout()
        self.load_reviews()

    def _setup_layout(self) -> None:
        """Initialize frame layout."""
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        title_text = "Performance Management & Appraisals" if self.can_manage else "My Performance Reviews"
        ctk.CTkLabel(
            header,
            text=title_text,
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Evaluate employee competencies, record structured ratings (1-5), and finalize appraisals."
            if self.can_manage
            else "Review supervisor feedback, competency ratings, and official appraisal outcomes."
        )
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        ctrl_bar = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        if self.can_manage:
            self.period_search_entry = ctk.CTkEntry(
                ctrl_bar, placeholder_text="Filter cycle (e.g. 2026-Q1)...", width=220
            )
            self.period_search_entry.pack(side="left", padx=(0, 6))

            ctk.CTkButton(ctrl_bar, text="Filter", width=70, command=self.load_reviews).pack(side="left")

            create_btn = ctk.CTkButton(
                ctrl_bar,
                text="+ New Review",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_create_review_dialog,
            )
            create_btn.pack(side="right")

        self.list_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.list_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def load_reviews(self) -> None:
        """Fetch and render reviews."""
        for w in self.list_scroll.winfo_children():
            w.destroy()

        cycle = self.period_search_entry.get().strip() if hasattr(self, "period_search_entry") and self.period_search_entry.get().strip() else None

        try:
            reviews = list_reviews(self.session, review_period=cycle)
        except Exception as exc:
            ctk.CTkLabel(self.list_scroll, text=f"Error loading reviews: {exc}").pack(padx=20, pady=20)
            return

        if not reviews:
            ctk.CTkLabel(
                self.list_scroll,
                text="No performance reviews found matching current criteria.",
                font=ctk.CTkFont(size=12),
                text_color=("gray40", "gray60"),
            ).pack(padx=20, pady=30)
            return

        for rev in reviews:
            self._render_review_card(rev)

    def _render_review_card(self, rev: Dict[str, Any]) -> None:
        """Render a single performance review card."""
        card = ctk.CTkFrame(self.list_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        card.pack(fill="x", padx=4, pady=4)
        card.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(card, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w", padx=12, pady=10)

        head_line = ctk.CTkFrame(left_box, fg_color="transparent")
        head_line.pack(fill="x", anchor="w")

        ctk.CTkLabel(
            head_line,
            text=f"Review #{rev['id']}  |  {rev['full_name']} ({rev['employee_code']})  —  Cycle: {rev['review_period']}",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(side="left")

        status_color = "#198754" if rev["status"] == "Finalized" else "#ffc107"
        status_pill = ctk.CTkLabel(
            head_line,
            text=f" {rev['status']} ",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="black" if rev["status"] == "Draft" else "white",
            fg_color=status_color,
            corner_radius=4,
        )
        status_pill.pack(side="left", padx=8)

        # Rating criteria breakdown (4 criteria; historical v3 reviews gracefully show N/A)
        punct_val = rev.get("punctuality_rating")
        punct_str = f"{punct_val}/5" if punct_val is not None else "N/A (Legacy 3-criteria)"
        ratings_text = (
            f"Overall: {rev['overall_score']:.2f} / 5.0   ["
            f"Technical: {rev['technical_rating']}/5  •  "
            f"Quality: {rev['quality_rating']}/5  •  "
            f"Communication: {rev['communication_rating']}/5  •  "
            f"Punctuality: {punct_str}]"
        )
        ctk.CTkLabel(
            left_box,
            text=ratings_text,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#0d6efd", "#4da3ff"),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        feedback_text = f"Feedback: \"{rev['feedback']}\""
        if rev["goals"]:
            feedback_text += f"  |  Goals: {rev['goals']}"
        ctk.CTkLabel(
            left_box,
            text=feedback_text,
            font=ctk.CTkFont(size=11),
            text_color=("gray30", "gray70"),
            anchor="w",
        ).pack(anchor="w", pady=(1, 0))

        right_box = ctk.CTkFrame(card, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e", padx=12, pady=10)

        if self.can_manage and rev["status"] == "Draft":
            fin_btn = ctk.CTkButton(
                right_box,
                text="Finalize",
                width=80,
                height=28,
                fg_color="#198754",
                hover_color="#157347",
                command=lambda r_id=rev["id"]: self._handle_finalize(r_id),
            )
            fin_btn.pack(side="left")

    def _open_create_review_dialog(self) -> None:
        """Modal dialog to create an evaluation."""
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
                overall_preview_label.configure(text=f"Calculated Overall Score: {avg:.2f} / 5.00 (Equal 4-criteria weight)")
            except Exception:
                pass

        # Rating selectors (all 4 required criteria)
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
            emp_id = emp_map.get(emp_dropdown.get())
            period = period_entry.get().strip()
            tech = int(tech_opt.get())
            qual = int(qual_opt.get())
            comm = int(comm_opt.get())
            punct = int(punct_opt.get())
            feedback = feedback_entry.get("1.0", "end").strip()
            goals = goals_entry.get().strip() or None
            rev_status = status_opt.get()

            try:
                create_review(
                    self.session,
                    employee_id=emp_id,
                    review_period=period,
                    technical_rating=tech,
                    quality_rating=qual,
                    communication_rating=comm,
                    punctuality_rating=punct,
                    feedback=feedback,
                    goals=goals,
                    status=rev_status,
                )
                dialog.destroy()
                self.load_reviews()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Save Review", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _handle_finalize(self, review_id: int) -> None:
        """Finalize review with confirmation."""
        if messagebox.askyesno(
            "Finalize Review",
            "Are you sure you want to finalize this review?\n"
            "Once finalized, ratings and comments cannot be modified."
        ):
            try:
                finalize_review(self.session, review_id)
                self.load_reviews()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))
