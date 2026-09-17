"""
Employee Management Page for Employee Management System.

Implements Module 2:
- Employee list table with search and department/status filtering
- Add / Edit employee modal dialogs with validation
- Soft deactivation and reactivation controls
- Privacy protection: Employee views only own profile record
- Audit logging on all employee state changes
"""

import re
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.core.currency import format_inr
from app.services.department_service import list_departments, list_designations
from app.services.employee_service import (
    ValidationError,
    create_employee,
    deactivate_employee,
    delete_employee,
    get_employee,
    list_employees,
    reactivate_employee,
    update_employee,
    update_own_profile,
)
from app.services.rbac import (
    PERM_EMPLOYEE_EDIT_SALARY,
    PERM_EMPLOYEE_LOGIN_CREATE,
    PERM_EMPLOYEE_MANAGE_ALL,
    PERM_EMPLOYEE_PASSWORD_RESET,
    PERM_PASSWORD_CHANGE_SELF,
    has_permission,
)
from app.services.user_service import (
    change_own_password,
    create_employee_login,
    get_employee_account_statuses,
    reset_employee_password,
)
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    render_data_table,
)


class EmployeePage(ctk.CTkFrame):
    """View managing Employee records."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_EMPLOYEE_MANAGE_ALL)
        self.can_edit_salary = has_permission(self.session, PERM_EMPLOYEE_EDIT_SALARY)
        self.can_create_login = has_permission(self.session, PERM_EMPLOYEE_LOGIN_CREATE)
        self.can_reset_pw = has_permission(self.session, PERM_EMPLOYEE_PASSWORD_RESET)
        self.can_change_pw = has_permission(self.session, PERM_PASSWORD_CHANGE_SELF)

        self._dept_filter_map: Dict[str, int] = {}
        self._desig_filter_map: Dict[str, int] = {}
        self._emp_filter_snapshot: Dict[str, str] = {}

        self._setup_layout()
        self.load_employees()

    def has_active_filters(self) -> bool:
        """Return True if search or filter controls differ from defaults."""
        if hasattr(self, "search_entry") and self.search_entry.get().strip():
            return True
        if hasattr(self, "dept_filter_dropdown") and self.dept_filter_dropdown.get() != "All Departments":
            return True
        if hasattr(self, "desig_filter_dropdown") and self.desig_filter_dropdown.get() != "All Designations":
            return True
        if hasattr(self, "status_dropdown") and self.status_dropdown.get() != "All Statuses":
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default directory filters when opened from sidebar navigation."""
        if hasattr(self, "search_entry"):
            self.search_entry.delete(0, "end")
        if hasattr(self, "dept_filter_dropdown"):
            self.dept_filter_dropdown.set("All Departments")
            if hasattr(self, "_refresh_desig_filter_choices"):
                self._refresh_desig_filter_choices("All Departments")
        if hasattr(self, "desig_filter_dropdown"):
            self.desig_filter_dropdown.set("All Designations")
        if hasattr(self, "status_dropdown"):
            self.status_dropdown.set("All Statuses")
        self.load_employees()

    def _setup_layout(self) -> None:
        """Initialize frame layout."""
        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        title_text = "Employee Directory & Records" if self.can_manage else "My Profile"
        ctk.CTkLabel(
            header,
            text=title_text,
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle_text = (
            "View, search, filter, and manage organizational staff records."
            if self.can_manage
            else "Your verified employment details and official profile information."
        )
        ctk.CTkLabel(
            header,
            text=subtitle_text,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        if self.can_manage:
            ctrl_bar = ctk.CTkFrame(self, fg_color="transparent")
            ctrl_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
            ctrl_bar.grid_columnconfigure(0, weight=1)

            search_frame = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
            search_frame.grid(row=0, column=0, sticky="w")

            self.search_entry = ctk.CTkEntry(
                search_frame, placeholder_text="Search code, name, email...", width=280
            )
            self.search_entry.pack(side="left", padx=(0, 6))
            self.search_entry.bind("<Return>", lambda e: self.load_employees())

            ctk.CTkButton(
                search_frame, text="Search", width=76, command=self.load_employees
            ).pack(side="left")

            right_tools = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
            right_tools.grid(row=0, column=1, sticky="e")

            def _count_emp_filters() -> int:
                cnt = 0
                if hasattr(self, "dept_filter_dropdown") and self.dept_filter_dropdown.get() != "All Departments":
                    cnt += 1
                if hasattr(self, "desig_filter_dropdown") and self.desig_filter_dropdown.get() != "All Designations":
                    cnt += 1
                if hasattr(self, "status_dropdown") and self.status_dropdown.get() != "All Statuses":
                    cnt += 1
                return cnt

            def _snapshot_emp_filters() -> None:
                self._emp_filter_snapshot = {
                    "dept": self.dept_filter_dropdown.get(),
                    "desig": self.desig_filter_dropdown.get(),
                    "status": self.status_dropdown.get(),
                }

            def _restore_emp_filters() -> None:
                snap = self._emp_filter_snapshot
                if not snap:
                    return
                self.dept_filter_dropdown.set(snap.get("dept", "All Departments"))
                self._refresh_desig_filter_choices(self.dept_filter_dropdown.get())
                desig_val = snap.get("desig", "All Designations")
                if desig_val in self.desig_filter_dropdown.cget("values"):
                    self.desig_filter_dropdown.set(desig_val)
                else:
                    self.desig_filter_dropdown.set("All Designations")
                self.status_dropdown.set(snap.get("status", "All Statuses"))

            def _clear_emp_filter() -> None:
                self.dept_filter_dropdown.set("All Departments")
                self._refresh_desig_filter_choices("All Departments")
                self.desig_filter_dropdown.set("All Designations")
                self.status_dropdown.set("All Statuses")
                self.load_employees()

            self.emp_filter_popover = FilterOverlayPopover(
                button_parent=right_tools,
                overlay_parent=self,
                title="Filter Options",
                on_apply=self.load_employees,
                on_clear=_clear_emp_filter,
                count_active=_count_emp_filters,
                panel_width=310,
                on_open=_snapshot_emp_filters,
                on_cancel=_restore_emp_filters,
            )
            self.emp_filter_popover.button.pack(side="left", padx=(0, 8))

            depts = list_departments(self.session)
            all_desigs = list_designations(self.session)
            self._dept_filter_map = {
                (f"{d['name']} ({d['department_code']})" if d.get("department_code") else d["name"]): d["id"]
                for d in depts
            }

            pop_b = self.emp_filter_popover.body
            ctk.CTkLabel(pop_b, text="Department", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
            self.dept_filter_dropdown = ctk.CTkOptionMenu(
                pop_b,
                values=["All Departments"] + list(self._dept_filter_map.keys()),
                width=270,
            )
            self.dept_filter_dropdown.set("All Departments")
            self.dept_filter_dropdown.pack(fill="x", pady=(0, 6))

            ctk.CTkLabel(pop_b, text="Designation", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
            self.desig_filter_dropdown = ctk.CTkOptionMenu(
                pop_b,
                values=["All Designations"],
                width=270,
            )
            self.desig_filter_dropdown.set("All Designations")
            self.desig_filter_dropdown.pack(fill="x", pady=(0, 6))

            def _refresh_desig_filter_choices(selected_dept_lbl: str) -> None:
                dept_id = self._dept_filter_map.get(selected_dept_lbl)
                matching = all_desigs if dept_id is None else [d for d in all_desigs if d["department_id"] == dept_id]
                self._desig_filter_map = {
                    (f"{d['name']} ({d['designation_code']})" if d.get("designation_code") else d["name"]): d["id"]
                    for d in matching
                }
                self.desig_filter_dropdown.configure(values=["All Designations"] + list(self._desig_filter_map.keys()))
                self.desig_filter_dropdown.set("All Designations")

            self._refresh_desig_filter_choices = _refresh_desig_filter_choices
            self.dept_filter_dropdown.configure(command=_refresh_desig_filter_choices)
            _refresh_desig_filter_choices("All Departments")

            ctk.CTkLabel(
                pop_b,
                text="Employment Status",
                font=ctk.CTkFont(size=11, weight="bold"),
                anchor="w",
            ).pack(fill="x", pady=(0, 2))
            self.status_dropdown = ctk.CTkOptionMenu(
                pop_b,
                values=["All Statuses", "Active", "Inactive"],
                width=270,
            )
            self.status_dropdown.set("All Statuses")
            self.status_dropdown.pack(fill="x", pady=(0, 4))

            add_btn = ctk.CTkButton(
                right_tools,
                text="+ Add Employee",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_add_employee_dialog,
            )
            add_btn.pack(side="left")

            self.emp_active_bar = ActiveFilterSummaryBar(self)

        if not self.can_manage:
            self_bar = ctk.CTkFrame(self, fg_color="transparent")
            self_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
            self_bar.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(
                self_bar,
                text="Update your contact details or account security password below.",
                font=ctk.CTkFont(size=12),
                text_color=("gray40", "gray60"),
                anchor="w",
            ).grid(row=0, column=0, sticky="w")

            btn_box = ctk.CTkFrame(self_bar, fg_color="transparent")
            btn_box.grid(row=0, column=1, sticky="e")
            if self.session and self.session.employee_id:
                ctk.CTkButton(
                    btn_box,
                    text="Edit Contact Info",
                    width=132,
                    fg_color="#0d6efd",
                    hover_color="#0b5ed7",
                    command=self._open_edit_self_profile_dialog,
                ).pack(side="left", padx=(0, 8))
            if self.can_change_pw:
                ctk.CTkButton(
                    btn_box,
                    text="Change Password",
                    width=136,
                    fg_color="gray45",
                    hover_color="gray35",
                    command=self._open_change_password_dialog,
                ).pack(side="left")

        self.list_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.list_scroll.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def load_employees(self) -> None:
        """Fetch and render employee records in a structured multi-column table."""
        search_term = self.search_entry.get().strip() if hasattr(self, "search_entry") else None
        dept_id = None
        desig_id = None
        status_val = None
        chips = []

        if hasattr(self, "dept_filter_dropdown"):
            d_lbl = self.dept_filter_dropdown.get()
            if d_lbl != "All Departments":
                dept_id = self._dept_filter_map.get(d_lbl)
                def _rm_dept():
                    self.dept_filter_dropdown.set("All Departments")
                    self._refresh_desig_filter_choices("All Departments")
                    self.load_employees()
                chips.append(("dept", f"Dept: {d_lbl.split(' (')[0]}", _rm_dept))

        if hasattr(self, "desig_filter_dropdown"):
            des_lbl = self.desig_filter_dropdown.get()
            if des_lbl != "All Designations":
                desig_id = self._desig_filter_map.get(des_lbl)
                def _rm_desig():
                    self.desig_filter_dropdown.set("All Designations")
                    self.load_employees()
                chips.append(("desig", f"Role: {des_lbl.split(' (')[0]}", _rm_desig))

        if hasattr(self, "status_dropdown"):
            val = self.status_dropdown.get()
            if val in ("Active", "Inactive"):
                status_val = val
                def _rm_status():
                    self.status_dropdown.set("All Statuses")
                    self.load_employees()
                chips.append(("status", f"Status: {val}", _rm_status))

        if hasattr(self, "emp_filter_popover"):
            self.emp_filter_popover.refresh_badge()

        if hasattr(self, "emp_active_bar"):
            if chips:
                self.emp_active_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 6))
            self.emp_active_bar.set_chips(chips)

        try:
            employees = list_employees(
                self.session,
                search=search_term,
                department_id=dept_id,
                designation_id=desig_id,
                status=status_val,
            )
            account_map = (
                get_employee_account_statuses(self.session)
                if (self.can_create_login or self.can_reset_pw)
                else {}
            )
        except Exception as exc:
            for w in self.list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.list_scroll, text=f"Error loading employees: {exc}").pack(padx=20, pady=20)
            return

        empty_msg = (
            "No matching employee records found."
            if (self.can_manage and (search_term or dept_id or desig_id or status_val))
            else (
                "No employee records found. Click '+ Add Employee' to create one."
                if self.can_manage
                else "No profile found associated with your user account."
            )
        )

        if not self.can_manage:
            self._render_employee_profile_cards(employees, empty_msg)
            return

        columns = [
            {"label": "ID", "minsize": 42, "weight": 0, "anchor": "center"},
            {"label": "Code", "minsize": 64, "weight": 0, "anchor": "center"},
            {"label": "Full Name", "minsize": 110, "weight": 2, "anchor": "w"},
            {"label": "Email", "minsize": 125, "weight": 2, "anchor": "w"},
            {"label": "Mobile", "minsize": 88, "weight": 0, "anchor": "center"},
            {"label": "Department", "minsize": 110, "weight": 2, "anchor": "w"},
            {"label": "Designation", "minsize": 110, "weight": 2, "anchor": "w"},
            {"label": "Joined", "minsize": 80, "weight": 0, "anchor": "center"},
            {"label": "Salary", "minsize": 76, "weight": 0, "anchor": "center"},
            {"label": "Status", "minsize": 64, "weight": 0, "anchor": "center"},
            {"label": "Login Account", "minsize": 112, "weight": 0, "anchor": "center"},
        ]
        if self.can_manage:
            columns.append({"label": "Actions", "minsize": 110, "weight": 0, "anchor": "center"})

        rows: List[Dict[str, Any]] = []
        for emp in employees:
            dept_code = f" ({emp['department_code']})" if emp.get("department_code") else ""
            desig_code = f" ({emp['designation_code']})" if emp.get("designation_code") else ""
            status_bg = "#198754" if emp["employment_status"] == "Active" else "#dc3545"
            acct = account_map.get(emp["employee_id"])

            if acct is None:
                acct_text = "No Login"
                acct_bg = "#5c636a"
            elif not acct["is_active"]:
                acct_text = "Login Disabled"
                acct_bg = "#dc3545"
            elif acct.get("must_change_password"):
                acct_text = "Temp Password"
                acct_bg = "#d97706"
            else:
                acct_text = "Login Active"
                acct_bg = "#198754"

            row_entry: Dict[str, Any] = {
                "cells": [
                    {"text": f"#{emp['employee_id']}", "bold": True},
                    {"text": emp["employee_code"], "bold": True},
                    {"text": emp["full_name"], "bold": True, "wraplength": 130},
                    {"text": emp["email"] or "—", "text_color": ("gray35", "gray70"), "wraplength": 145},
                    {"text": emp["phone"] or "—"},
                    {"text": f"{emp['department_name']}{dept_code}", "wraplength": 135},
                    {"text": f"{emp['designation_name']}{desig_code}", "wraplength": 135},
                    {"text": emp["date_of_joining"]},
                    {"text": format_inr(emp["basic_salary"]), "bold": True, "text_color": ("#0d6efd", "#4da3ff")},
                    {"text": emp["employment_status"], "badge_bg": status_bg},
                    {"text": acct_text, "badge_bg": acct_bg},
                ]
            }

            if self.can_manage:
                if emp["employment_status"] == "Active":
                    status_action = {
                        "text": "Deactivate",
                        "width": 74,
                        "fg_color": "#ffc107",
                        "hover_color": "#e0a800",
                        "text_color": "black",
                        "command": lambda e_id=emp["employee_id"]: self._toggle_status(e_id, "Inactive"),
                    }
                else:
                    status_action = {
                        "text": "Reactivate",
                        "width": 74,
                        "fg_color": "#198754",
                        "hover_color": "#157347",
                        "command": lambda e_id=emp["employee_id"]: self._toggle_status(e_id, "Active"),
                    }

                row_actions: List[Dict[str, Any]] = [
                    {"text": "Edit", "width": 44, "command": lambda e=emp: self._open_edit_employee_dialog(e)},
                    status_action,
                    {
                        "text": "Delete",
                        "width": 50,
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "command": lambda e_id=emp["employee_id"], name=emp["full_name"]: self._confirm_delete(e_id, name),
                    },
                ]
                if acct is None and self.can_create_login and emp["employment_status"] == "Active":
                    row_actions.append(
                        {
                            "text": "Create Login",
                            "width": 94,
                            "fg_color": "#0d6efd",
                            "hover_color": "#0b5ed7",
                            "command": lambda e=emp: self._handle_create_employee_login(e),
                        }
                    )
                elif (
                    acct is not None
                    and acct.get("role") == config.ROLE_EMPLOYEE
                    and acct.get("is_active")
                    and self.can_reset_pw
                ):
                    row_actions.append(
                        {
                            "text": "Reset Password",
                            "width": 106,
                            "fg_color": "#6f42c1",
                            "hover_color": "#59339d",
                            "command": lambda e=emp, a=acct: self._handle_reset_employee_password(e, a),
                        }
                    )
                row_entry["actions"] = row_actions
            rows.append(row_entry)

        render_data_table(
            self.list_scroll,
            columns,
            rows,
            empty_msg,
            cell_padx=6,
            cell_pady=7,
        )

    def _render_employee_profile_cards(self, employees: List[Dict[str, Any]], empty_msg: str) -> None:
        """Render clean two-column My Profile layout (Personal Info | Employment Details) for Employees."""
        for w in self.list_scroll.winfo_children():
            w.destroy()

        if not employees:
            ctk.CTkLabel(
                self.list_scroll,
                text=empty_msg,
                font=ctk.CTkFont(size=13),
                text_color=("gray45", "gray60"),
            ).pack(pady=40)
            return

        emp = employees[0]
        container = ctk.CTkFrame(self.list_scroll, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=12, pady=12)
        container.grid_columnconfigure((0, 1), weight=1, uniform="profile_cols")

        dept_code = f" ({emp['department_code']})" if emp.get("department_code") else ""
        desig_code = f" ({emp['designation_code']})" if emp.get("designation_code") else ""
        status_bg = "#198754" if emp["employment_status"] == "Active" else "#dc3545"

        def _build_section(col_idx: int, header_txt: str, items: List[tuple]) -> ctk.CTkFrame:
            card = ctk.CTkFrame(container, fg_color=("gray90", "gray18"), corner_radius=8)
            card.grid(row=0, column=col_idx, sticky="nsew", padx=(0 if col_idx == 0 else 8, 8 if col_idx == 0 else 0))
            ctk.CTkLabel(
                card,
                text=header_txt,
                font=ctk.CTkFont(size=15, weight="bold"),
                anchor="w",
            ).pack(fill="x", padx=16, pady=(14, 10))
            for lbl, val, badge in items:
                row_f = ctk.CTkFrame(card, fg_color=("gray85", "gray22"), corner_radius=6)
                row_f.pack(fill="x", padx=16, pady=(0, 8))
                ctk.CTkLabel(
                    row_f,
                    text=lbl,
                    width=130,
                    font=ctk.CTkFont(size=11, weight="bold"),
                    text_color=("gray45", "gray65"),
                    anchor="w",
                ).pack(side="left", padx=(12, 8), pady=8)
                if badge:
                    ctk.CTkLabel(
                        row_f,
                        text=str(val),
                        font=ctk.CTkFont(size=11, weight="bold"),
                        text_color="white",
                        fg_color=badge,
                        corner_radius=4,
                        padx=10,
                        pady=2,
                    ).pack(side="left", padx=4, pady=6)
                else:
                    ctk.CTkLabel(
                        row_f,
                        text=str(val),
                        font=ctk.CTkFont(size=12, weight="bold" if lbl == "Basic Salary" else "normal"),
                        text_color=("#0d6efd", "#4da3ff") if lbl == "Basic Salary" else ("gray10", "gray92"),
                        anchor="w",
                    ).pack(side="left", fill="x", expand=True, padx=(0, 12), pady=8)
            return card

        _build_section(
            0,
            "Personal Information",
            [
                ("Full Name", emp["full_name"], None),
                ("Employee Code", emp["employee_code"], None),
                ("Email", emp.get("email") or "Not provided", None),
                ("Phone", emp.get("phone") or "Not provided", None),
            ],
        )
        _build_section(
            1,
            "Employment Details",
            [
                ("Department", f"{emp['department_name']}{dept_code}", None),
                ("Designation", f"{emp['designation_name']}{desig_code}", None),
                ("Joining Date", emp["date_of_joining"], None),
                ("Basic Salary", format_inr(emp["basic_salary"]), None),
                ("Employment Status", emp["employment_status"], status_bg),
            ],
        )

    def _build_department_designation_cascade(
        self,
        parent: ctk.CTkBaseClass,
        depts: List[Dict[str, Any]],
        all_desigs: List[Dict[str, Any]],
        initial_dept_id: Optional[int] = None,
        initial_desig_id: Optional[int] = None,
    ):
        """
        Build dependent Department -> Designation dropdowns loaded from SQLite.
        Changing Department automatically updates Designation choices to prevent cross-department mismatches.
        """
        dept_label_to_id = {
            (f"{d['name']} ({d['department_code']})" if d.get("department_code") else d["name"]): d["id"]
            for d in depts
        }
        dept_id_to_label = {v: k for k, v in dept_label_to_id.items()}
        dept_labels = list(dept_label_to_id.keys())

        desig_label_to_id: Dict[str, int] = {}

        ctk.CTkLabel(parent, text="Department *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        dept_dropdown = ctk.CTkOptionMenu(parent, values=dept_labels)
        dept_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(parent, text="Designation *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        desig_dropdown = ctk.CTkOptionMenu(parent, values=["Select department..."])
        desig_dropdown.pack(fill="x", pady=(0, 8))

        def refresh_designations(selected_dept_label: str, preferred_desig_id: Optional[int] = None) -> None:
            dept_id = dept_label_to_id.get(selected_dept_label)
            matching = [d for d in all_desigs if d["department_id"] == dept_id]
            desig_label_to_id.clear()
            if not matching:
                desig_dropdown.configure(values=["No designations in department"])
                desig_dropdown.set("No designations in department")
                return
            labels = []
            preferred_label = None
            for d in matching:
                lbl = f"{d['name']} ({d['designation_code']})" if d.get("designation_code") else d["name"]
                desig_label_to_id[lbl] = d["id"]
                labels.append(lbl)
                if preferred_desig_id is not None and d["id"] == preferred_desig_id:
                    preferred_label = lbl
            desig_dropdown.configure(values=labels)
            desig_dropdown.set(preferred_label or labels[0])

        dept_dropdown.configure(command=lambda choice: refresh_designations(choice))

        if initial_dept_id in dept_id_to_label:
            dept_dropdown.set(dept_id_to_label[initial_dept_id])
            refresh_designations(dept_id_to_label[initial_dept_id], preferred_desig_id=initial_desig_id)
        else:
            dept_dropdown.set(dept_labels[0])
            refresh_designations(dept_labels[0])

        return dept_dropdown, desig_dropdown, dept_label_to_id, desig_label_to_id

    @staticmethod
    def _is_navigation_or_shortcut(event) -> bool:
        """Allow navigation, editing keys, and Ctrl keyboard shortcuts."""
        if getattr(event, "keysym", "") in (
            "BackSpace",
            "Delete",
            "Left",
            "Right",
            "Up",
            "Down",
            "Home",
            "End",
            "Tab",
            "Return",
            "Escape",
        ):
            return True
        if getattr(event, "state", 0) & 0x4:
            return True
        ch = getattr(event, "char", "")
        return not ch or ord(ch) < 32

    @classmethod
    def _attach_name_input_guard(cls, entry: ctk.CTkEntry) -> None:
        """Restrict Full Name entry strictly to ASCII letters and single internal spaces."""
        tk_entry = entry._entry

        def on_key_press(event):
            if cls._is_navigation_or_shortcut(event):
                return None
            ch = event.char
            if not ((ch.isascii() and ch.isalpha()) or ch == " "):
                return "break"
            current = entry.get()
            if ch == " ":
                pos = tk_entry.index("insert")
                if not current or pos == 0:
                    return "break"
                if pos > 0 and pos <= len(current) and current[pos - 1] == " ":
                    return "break"
                if pos < len(current) and current[pos] == " ":
                    return "break"
            return None

        def sanitize_pasted():
            raw = entry.get()
            if not raw:
                return
            cleaned = re.sub(r"[^A-Za-z ]+", "", raw)
            cleaned = re.sub(r" {2,}", " ", cleaned).lstrip()
            if cleaned != raw:
                entry.delete(0, "end")
                entry.insert(0, cleaned)

        tk_entry.bind("<KeyPress>", on_key_press)
        tk_entry.bind("<<Paste>>", lambda _e: entry.after_idle(sanitize_pasted))
        tk_entry.bind("<Control-v>", lambda _e: entry.after_idle(sanitize_pasted))
        tk_entry.bind("<Control-V>", lambda _e: entry.after_idle(sanitize_pasted))

    @classmethod
    def _attach_phone_input_guard(cls, entry: ctk.CTkEntry) -> None:
        """Restrict Mobile Number entry strictly to digits (0-9) and a hard limit of 10 digits."""
        tk_entry = entry._entry

        def on_key_press(event):
            if cls._is_navigation_or_shortcut(event):
                return None
            if not event.char.isdigit():
                return "break"
            current = entry.get()
            sel_len = 0
            try:
                if tk_entry.selection_present():
                    sel_len = tk_entry.index("sel.last") - tk_entry.index("sel.first")
            except Exception:
                sel_len = 0
            if len(current) - sel_len >= 10:
                return "break"
            return None

        def sanitize_pasted():
            raw = entry.get()
            if not raw:
                return
            digits = "".join(ch for ch in raw if ch.isdigit())[:10]
            if digits != raw:
                entry.delete(0, "end")
                entry.insert(0, digits)

        tk_entry.bind("<KeyPress>", on_key_press)
        tk_entry.bind("<<Paste>>", lambda _e: entry.after_idle(sanitize_pasted))
        tk_entry.bind("<Control-v>", lambda _e: entry.after_idle(sanitize_pasted))
        tk_entry.bind("<Control-V>", lambda _e: entry.after_idle(sanitize_pasted))

    def _open_add_employee_dialog(self) -> None:
        """Modal dialog to add an employee."""
        depts = list_departments(self.session)
        desigs = list_designations(self.session)
        if not depts or not desigs:
            messagebox.showwarning("Notice", "Please create at least one department and designation before adding employees.")
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title("Add New Employee")
        dialog.geometry("500x600")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(scroll, text="Employee Code *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        code_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. EMP001")
        code_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Full Name * (Letters & spaces only)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        name_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. Aarav Sharma")
        name_entry.pack(fill="x", pady=(0, 8))
        self._attach_name_input_guard(name_entry)

        ctk.CTkLabel(scroll, text="Email Address", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        email_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. aarav@example.com")
        email_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Mobile Number (10 digits only)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        phone_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. 9000001001")
        phone_entry.pack(fill="x", pady=(0, 8))
        self._attach_phone_input_guard(phone_entry)

        ctk.CTkLabel(scroll, text="Date of Joining (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        doj_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        doj_entry.pack(fill="x", pady=(0, 8))

        dept_dropdown, desig_dropdown, dept_map, desig_map = self._build_department_designation_cascade(
            scroll, depts, desigs
        )

        ctk.CTkLabel(scroll, text="Basic Salary (₹) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        salary_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. 45000.00")
        salary_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Employment Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        status_dropdown = ctk.CTkOptionMenu(scroll, values=["Active", "Inactive"])
        status_dropdown.set("Active")
        status_dropdown.pack(fill="x", pady=(0, 12))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def save():
            code = code_entry.get().strip()
            name = name_entry.get().strip()
            email = email_entry.get().strip() or None
            phone = phone_entry.get().strip() or None
            doj = doj_entry.get().strip()
            dept_id = dept_map.get(dept_dropdown.get())
            desig_id = desig_map.get(desig_dropdown.get())
            sal_str = salary_entry.get().strip()
            emp_status = status_dropdown.get()

            if desig_id is None:
                err_label.configure(text="Please select a valid designation within the chosen department.")
                return

            try:
                salary = float(sal_str)
                create_employee(
                    self.session,
                    employee_code=code,
                    full_name=name,
                    date_of_joining=doj,
                    designation_id=desig_id,
                    basic_salary=salary,
                    email=email,
                    phone=phone,
                    employment_status=emp_status,
                    expected_department_id=dept_id,
                )
                dialog.destroy()
                self.load_employees()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=6)
        ctk.CTkButton(btn_row, text="Save Employee", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _open_edit_employee_dialog(self, emp: Dict[str, Any]) -> None:
        """Modal dialog to edit employee."""
        depts = list_departments(self.session)
        desigs = list_designations(self.session)
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Employee - {emp['employee_code']}")
        dialog.geometry("500x600")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            scroll,
            text=f"Employee ID: #{emp['employee_id']}  •  Code: {emp['employee_code']} (Read-only)",
            font=ctk.CTkFont(size=11, slant="italic"),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Full Name * (Letters & spaces only)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        name_entry = ctk.CTkEntry(scroll)
        name_entry.insert(0, emp["full_name"])
        name_entry.pack(fill="x", pady=(0, 8))
        self._attach_name_input_guard(name_entry)

        ctk.CTkLabel(scroll, text="Email Address", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        email_entry = ctk.CTkEntry(scroll)
        if emp["email"]:
            email_entry.insert(0, emp["email"])
        email_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Mobile Number (10 digits only)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        phone_entry = ctk.CTkEntry(scroll)
        if emp["phone"]:
            phone_entry.insert(0, emp["phone"])
        phone_entry.pack(fill="x", pady=(0, 8))
        self._attach_phone_input_guard(phone_entry)

        ctk.CTkLabel(scroll, text="Date of Joining (YYYY-MM-DD) *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        doj_entry = ctk.CTkEntry(scroll)
        doj_entry.insert(0, emp["date_of_joining"])
        doj_entry.pack(fill="x", pady=(0, 8))

        dept_dropdown, desig_dropdown, dept_map, desig_map = self._build_department_designation_cascade(
            scroll,
            depts,
            desigs,
            initial_dept_id=emp.get("department_id"),
            initial_desig_id=emp.get("designation_id"),
        )

        sal_lbl = "Basic Salary (₹) *" if self.can_edit_salary else "Basic Salary (₹) — Admin Only"
        ctk.CTkLabel(scroll, text=sal_lbl, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        salary_entry = ctk.CTkEntry(scroll)
        salary_entry.insert(0, str(emp["basic_salary"]))
        if not self.can_edit_salary:
            salary_entry.configure(state="disabled")
        salary_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Employment Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        status_dropdown = ctk.CTkOptionMenu(scroll, values=["Active", "Inactive"])
        status_dropdown.set(emp["employment_status"])
        status_dropdown.pack(fill="x", pady=(0, 12))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def update():
            name = name_entry.get().strip()
            email = email_entry.get().strip() or None
            phone = phone_entry.get().strip() or None
            doj = doj_entry.get().strip()
            dept_id = dept_map.get(dept_dropdown.get())
            desig_id = desig_map.get(desig_dropdown.get())
            sal_str = salary_entry.get().strip()
            emp_status = status_dropdown.get()

            if desig_id is None:
                err_label.configure(text="Please select a valid designation within the chosen department.")
                return

            try:
                salary = float(sal_str) if self.can_edit_salary else float(emp["basic_salary"])
                update_employee(
                    self.session,
                    emp["employee_id"],
                    full_name=name,
                    date_of_joining=doj,
                    designation_id=desig_id,
                    basic_salary=salary,
                    email=email,
                    phone=phone,
                    employment_status=emp_status,
                    expected_department_id=dept_id,
                )
                dialog.destroy()
                self.load_employees()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=6)
        ctk.CTkButton(btn_row, text="Update Employee", command=update).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _toggle_status(self, emp_id: int, target_status: str) -> None:
        """Deactivate or reactivate an employee."""
        try:
            if target_status == "Inactive":
                if messagebox.askyesno("Confirm Deactivation", "Deactivate this employee?"):
                    deactivate_employee(self.session, emp_id)
            else:
                reactivate_employee(self.session, emp_id)
            self.load_employees()
        except Exception as exc:
            messagebox.showerror("Status Update Error", str(exc))

    def _confirm_delete(self, emp_id: int, full_name: str) -> None:
        """Delete an employee if safe."""
        if messagebox.askyesno(
            "Confirm Deletion",
            f"Are you sure you want to permanently delete employee '{full_name}'?\n\n"
            "Note: Deletion is blocked if attendance, leave, or payroll history exists.",
        ):
            try:
                delete_employee(self.session, emp_id)
                self.load_employees()
            except Exception as exc:
                messagebox.showerror("Cannot Delete Employee", str(exc))

    def _open_edit_self_profile_dialog(self) -> Optional[ctk.CTkToplevel]:
        """Employee self-service contact update dialog (Email and 10-digit Mobile only)."""
        if not self.session or not self.session.employee_id:
            messagebox.showwarning("Notice", "Your account is not linked to an active employee profile.")
            return None
        emp = get_employee(self.session, self.session.employee_id)
        if not emp:
            messagebox.showerror("Error", "Linked employee profile could not be loaded.")
            return None

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit My Contact Info — {emp['employee_code']}")
        dialog.geometry("430x340")
        dialog.resizable(False, False)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

        frame = ctk.CTkFrame(dialog, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(
            frame,
            text=f"{emp['full_name']} ({emp['employee_code']})\n{emp['department_name']} • {emp['designation_name']}",
            font=ctk.CTkFont(size=12, weight="bold"),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(frame, text="Email Address", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        email_entry = ctk.CTkEntry(frame)
        if emp.get("email"):
            email_entry.insert(0, emp["email"])
        email_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(frame, text="Mobile Number (10 digits only)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        phone_entry = ctk.CTkEntry(frame)
        if emp.get("phone"):
            phone_entry.insert(0, emp["phone"])
        phone_entry.pack(fill="x", pady=(0, 8))
        self._attach_phone_input_guard(phone_entry)

        err_lbl = ctk.CTkLabel(frame, text="", text_color="#dc3545", font=ctk.CTkFont(size=11), wraplength=380)
        err_lbl.pack(fill="x", pady=(0, 8))

        def save():
            try:
                update_own_profile(
                    self.session,
                    email=email_entry.get().strip() or None,
                    phone=phone_entry.get().strip() or None,
                )
                dialog.destroy()
                self.load_employees()
                messagebox.showinfo("Profile Updated", "Your contact details have been updated.")
            except Exception as exc:
                err_lbl.configure(text=str(exc))

        btns = ctk.CTkFrame(frame, fg_color="transparent")
        btns.pack(fill="x", pady=4)
        ctk.CTkButton(btns, text="Save Changes", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btns, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog

    def _open_change_password_dialog(self) -> ctk.CTkToplevel:
        """Secure self-service password change dialog for authenticated users."""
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
                change_own_password(
                    self.session,
                    cur_entry.get(),
                    new_entry.get(),
                    conf_entry.get(),
                )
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

    def _handle_create_employee_login(self, emp: Dict[str, Any]) -> None:
        """Create an Employee-role account for an unlinked active employee and show one-time credentials."""
        try:
            cred = create_employee_login(self.session, emp["employee_id"])
            self.load_employees()
            self._show_one_time_credentials_dialog(cred, is_reset=False)
        except Exception as exc:
            messagebox.showerror("Create Employee Login Failed", str(exc))

    def _handle_reset_employee_password(self, emp: Dict[str, Any], acct: Dict[str, Any]) -> None:
        """Confirm and issue a one-time CSPRNG temporary password reset for an active Employee login."""
        if not messagebox.askyesno(
            "Confirm Password Reset",
            f"Reset login password for {emp['full_name']} ({emp['employee_code']})?\n\n"
            f"Username: {acct['username']}\n"
            "A temporary password will be issued once, and the employee will be forced to set a new password on next sign-in.",
        ):
            return
        try:
            cred = reset_employee_password(self.session, emp["employee_id"])
            self.load_employees()
            self._show_one_time_credentials_dialog(cred, is_reset=True)
        except Exception as exc:
            messagebox.showerror("Reset Password Failed", str(exc))

    def _show_one_time_credentials_dialog(self, cred: Dict[str, Any], is_reset: bool = False) -> ctk.CTkToplevel:
        """Display generated username/temporary password ONCE with secure copy controls and Done button."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Temporary Password Issued" if is_reset else "One-Time Employee Credentials")
        dialog.geometry("460x390")
        dialog.resizable(False, False)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

        frame = ctk.CTkFrame(dialog, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=20, pady=18)

        ctk.CTkLabel(
            frame,
            text="Temporary Password Reset" if is_reset else "Employee Login Created",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            frame,
            text=f"{cred['employee_name']} ({cred['employee_code']}) — Role: {cred['role']}",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#0d6efd", "#4da3ff"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        warn = ctk.CTkFrame(frame, fg_color=("#fff3cd", "#3b2f0b"), corner_radius=6)
        warn.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            warn,
            text="Shown ONCE ONLY. Share securely with the employee. A password change is mandatory on next sign-in.",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("#856404", "#ffd966"),
            wraplength=400,
            justify="left",
        ).pack(padx=12, pady=8)

        def _copy_text(value: str, label: str) -> None:
            try:
                top = self.winfo_toplevel()
                top.clipboard_clear()
                top.clipboard_append(value)
                top.update_idletasks()
                copy_status.configure(text=f"{label} copied to clipboard.", text_color="#198754")
            except Exception:
                copy_status.configure(text=f"Copy failed; please copy {label.lower()} manually.", text_color="#dc3545")

        ctk.CTkLabel(frame, text="Username", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x")
        u_row = ctk.CTkFrame(frame, fg_color="transparent")
        u_row.pack(fill="x", pady=(2, 8))
        u_entry = ctk.CTkEntry(u_row)
        u_entry.insert(0, cred["username"])
        u_entry.configure(state="readonly")
        u_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        if not is_reset:
            ctk.CTkButton(
                u_row,
                text="Copy Username",
                width=120,
                command=lambda: _copy_text(cred["username"], "Username"),
            ).pack(side="left")

        ctk.CTkLabel(frame, text="Temporary Password (One-Time)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x")
        p_row = ctk.CTkFrame(frame, fg_color="transparent")
        p_row.pack(fill="x", pady=(2, 8))
        p_entry = ctk.CTkEntry(p_row)
        p_entry.insert(0, cred["temporary_password"])
        p_entry.configure(state="readonly")
        p_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            p_row,
            text="Copy Temporary Password",
            width=165,
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            command=lambda: _copy_text(cred["temporary_password"], "Temporary password"),
        ).pack(side="left")

        copy_status = ctk.CTkLabel(frame, text="", font=ctk.CTkFont(size=11), anchor="w")
        copy_status.pack(fill="x", pady=(0, 10))

        ctk.CTkButton(
            frame,
            text="Done",
            fg_color="#198754",
            hover_color="#157347",
            height=34,
            command=dialog.destroy,
        ).pack(fill="x")
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        return dialog
