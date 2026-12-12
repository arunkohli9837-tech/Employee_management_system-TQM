"""
User & Role Management Page for Employee Management System.

Dedicated sidebar view extracted from Settings & Security:
- Structured multi-column user account directory table
- Provision new accounts with RBAC roles (Admin, HR Manager, Employee)
- Edit user roles, optional employee linkage, active status, and optional password reset
- Sole-Admin deactivation/demotion protection
"""

from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.employee_service import list_employees
from app.services.rbac import PERM_USER_MANAGE, has_permission
from app.services.session import SessionManager, UserSession
from app.services.user_service import create_user, list_users, toggle_user_status, update_user
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    render_data_table,
)


class UserManagementPage(ctk.CTkFrame):
    """Administrative view for user accounts, roles, and employee linkages."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_USER_MANAGE)
        self._user_filter_snapshot: Dict[str, str] = {}

        self._setup_layout()
        if self.can_manage:
            self.load_users()

    def has_active_filters(self) -> bool:
        """Return True if User & Role filters or search are currently active."""
        if hasattr(self, "user_search_entry") and self.user_search_entry.get().strip():
            return True
        if hasattr(self, "role_filter_opt") and self.role_filter_opt.get() != "All Roles":
            return True
        if hasattr(self, "user_status_filter_opt") and self.user_status_filter_opt.get() != "All Statuses":
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default User & Role filters when navigated via sidebar."""
        if hasattr(self, "user_search_entry"):
            self.user_search_entry.delete(0, "end")
        if hasattr(self, "role_filter_opt"):
            self.role_filter_opt.set("All Roles")
        if hasattr(self, "user_status_filter_opt"):
            self.user_status_filter_opt.set("All Statuses")
        if self.can_manage:
            self.load_users()

    def _setup_layout(self) -> None:
        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="User & Role Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Provision credentials, assign RBAC roles, link employee profiles, and enforce sole-Admin protection.",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        if not self.can_manage:
            unauth_box = ctk.CTkFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
            unauth_box.grid(row=1, column=0, rowspan=2, sticky="nsew", padx=16, pady=(0, 16))
            ctk.CTkLabel(
                unauth_box,
                text="Access Denied: User & Role Management is strictly restricted to Administrators.",
                font=ctk.CTkFont(size=13),
                text_color=("gray40", "gray60"),
            ).pack(expand=True, pady=60)
            return

        ctrl_bar = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        search_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        search_box.grid(row=0, column=0, sticky="w")
        self.user_search_entry = ctk.CTkEntry(
            search_box,
            placeholder_text="Search username or employee...",
            width=260,
        )
        self.user_search_entry.pack(side="left", padx=(0, 6))
        self.user_search_entry.bind("<Return>", lambda _e: self.load_users())
        ctk.CTkButton(search_box, text="Search", width=76, command=self.load_users).pack(side="left")

        right_tools = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_tools.grid(row=0, column=1, sticky="e")

        def _count_user_filters() -> int:
            cnt = 0
            if self.role_filter_opt.get() != "All Roles":
                cnt += 1
            if self.user_status_filter_opt.get() != "All Statuses":
                cnt += 1
            return cnt

        def _snap_user_filters() -> None:
            self._user_filter_snapshot = {
                "role": self.role_filter_opt.get(),
                "status": self.user_status_filter_opt.get(),
            }

        def _restore_user_filters() -> None:
            if not self._user_filter_snapshot:
                return
            self.role_filter_opt.set(self._user_filter_snapshot.get("role", "All Roles"))
            self.user_status_filter_opt.set(self._user_filter_snapshot.get("status", "All Statuses"))

        def _clear_user_filters() -> None:
            self.role_filter_opt.set("All Roles")
            self.user_status_filter_opt.set("All Statuses")
            self.load_users()

        self.user_filter_popover = FilterOverlayPopover(
            button_parent=right_tools,
            overlay_parent=self,
            title="Filter Options",
            on_apply=self.load_users,
            on_clear=_clear_user_filters,
            count_active=_count_user_filters,
            panel_width=290,
            on_open=_snap_user_filters,
            on_cancel=_restore_user_filters,
        )
        self.user_filter_popover.button.pack(side="left", padx=(0, 8))

        pop_b = self.user_filter_popover.body
        ctk.CTkLabel(pop_b, text="Role", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.role_filter_opt = ctk.CTkOptionMenu(
            pop_b,
            values=["All Roles"] + list(config.APPROVED_ROLES),
            width=250,
        )
        self.role_filter_opt.set("All Roles")
        self.role_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_b, text="Account Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.user_status_filter_opt = ctk.CTkOptionMenu(
            pop_b,
            values=["All Statuses", "Active", "Disabled"],
            width=250,
        )
        self.user_status_filter_opt.set("All Statuses")
        self.user_status_filter_opt.pack(fill="x", pady=(0, 4))

        ctk.CTkButton(
            right_tools,
            text="+ Create User",
            fg_color="#198754",
            hover_color="#157347",
            command=self._open_create_user_dialog,
        ).pack(side="left")

        self.user_active_bar = ActiveFilterSummaryBar(self)

        self.users_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.users_scroll.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def load_users(self) -> None:
        """Fetch and render user accounts in structured multi-column table format."""
        search_val = self.user_search_entry.get().strip().lower() if hasattr(self, "user_search_entry") else ""
        role_val = self.role_filter_opt.get() if hasattr(self, "role_filter_opt") else "All Roles"
        st_val = self.user_status_filter_opt.get() if hasattr(self, "user_status_filter_opt") else "All Statuses"

        chips = []
        if role_val != "All Roles":
            def _rm_role():
                self.role_filter_opt.set("All Roles")
                self.load_users()
            chips.append(("role", f"Role: {role_val}", _rm_role))
        if st_val != "All Statuses":
            def _rm_st():
                self.user_status_filter_opt.set("All Statuses")
                self.load_users()
            chips.append(("status", f"Status: {st_val}", _rm_st))

        if hasattr(self, "user_filter_popover"):
            self.user_filter_popover.refresh_badge()
        if hasattr(self, "user_active_bar"):
            if chips:
                self.user_active_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 6))
            self.user_active_bar.set_chips(chips)

        try:
            users = list_users(self.session)
        except Exception as exc:
            for w in self.users_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.users_scroll, text=f"Error loading users: {exc}").pack(padx=20, pady=20)
            return

        if search_val:
            users = [
                u for u in users
                if search_val in (u.get("username") or "").lower()
                or search_val in (u.get("employee_name") or "").lower()
                or search_val in (u.get("employee_code") or "").lower()
            ]
        if role_val != "All Roles":
            users = [u for u in users if u.get("role") == role_val]
        if st_val == "Active":
            users = [u for u in users if bool(u.get("is_active"))]
        elif st_val == "Disabled":
            users = [u for u in users if not bool(u.get("is_active"))]

        columns = [
            {"label": "ID", "minsize": 50, "weight": 0, "anchor": "center"},
            {"label": "Username", "minsize": 140, "weight": 1, "anchor": "w"},
            {"label": "Role", "minsize": 110, "weight": 0, "anchor": "center"},
            {"label": "Linked Employee", "minsize": 210, "weight": 2, "anchor": "w"},
            {"label": "Last Login", "minsize": 150, "weight": 1, "anchor": "center"},
            {"label": "Status", "minsize": 88, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
        ]

        rows: List[Dict[str, Any]] = []
        for u in users:
            role_color = "#0d6efd" if u["role"] == "Admin" else ("#198754" if u["role"] == "HR Manager" else "#6c757d")
            st_color = "#198754" if u["is_active"] else "#dc3545"
            st_text = "Active" if u["is_active"] else "Disabled"

            if u["employee_id"]:
                emp_name = u.get("employee_name") or f"Employee #{u['employee_id']}"
                emp_code = f" ({u['employee_code']})" if u.get("employee_code") else ""
                emp_str = f"{emp_name}{emp_code}"
            else:
                emp_str = "Standalone Account"

            action_text = "Deactivate" if u["is_active"] else "Activate"
            btn_color = "#ffc107" if u["is_active"] else "#198754"
            text_color = "black" if u["is_active"] else "white"

            rows.append(
                {
                    "cells": [
                        {"text": f"#{u['id']}", "bold": True, "font_size": 12},
                        {"text": u["username"], "bold": True, "font_size": 12},
                        {"text": u["role"], "badge_bg": role_color},
                        {"text": emp_str, "wraplength": 220, "font_size": 12},
                        {"text": u["last_login_at"] or "Never", "text_color": ("gray35", "gray70"), "font_size": 11},
                        {"text": st_text, "badge_bg": st_color},
                        {"text": ""},
                    ],
                    "actions": [
                        {
                            "text": "Edit",
                            "width": 58,
                            "command": lambda usr=u: self._open_edit_user_dialog(usr),
                        },
                        {
                            "text": action_text,
                            "width": 90,
                            "fg_color": btn_color,
                            "text_color": text_color,
                            "command": lambda u_id=u["id"], cur=u["is_active"]: self._toggle_user(u_id, not cur),
                        },
                    ],
                }
            )

        render_data_table(
            self.users_scroll,
            columns,
            rows,
            "No user accounts found.",
            cell_padx=8,
            cell_pady=7,
        )

    def _open_create_user_dialog(self) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("Create User Account")
        dialog.geometry("420x420")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(scroll, text="Username *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        username_entry = ctk.CTkEntry(scroll, placeholder_text="e.g. jdoe")
        username_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Role *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        role_dropdown = ctk.CTkOptionMenu(scroll, values=config.APPROVED_ROLES)
        role_dropdown.set(config.ROLE_EMPLOYEE)
        role_dropdown.pack(fill="x", pady=(0, 8))

        employees = list_employees(self.session)
        emp_options = ["None (Standalone)"] + [f"{e['full_name']} ({e['employee_code']})" for e in employees]
        emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}

        ctk.CTkLabel(scroll, text="Link to Employee (Optional)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        emp_dropdown = ctk.CTkOptionMenu(scroll, values=emp_options)
        emp_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Password * (Min 8 chars, 1 digit, 1 symbol)", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        password_entry = ctk.CTkEntry(scroll, show="*")
        password_entry.pack(fill="x", pady=(0, 12))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def save():
            emp_sel = emp_dropdown.get()
            emp_id = emp_map.get(emp_sel) if emp_sel != "None (Standalone)" else None
            try:
                create_user(self.session, username_entry.get().strip(), password_entry.get(), role_dropdown.get(), employee_id=emp_id)
                dialog.destroy()
                self.load_users()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Create Account", fg_color="#198754", hover_color="#157347", command=save).pack(
            side="left", expand=True, padx=(0, 6)
        )
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(
            side="right", expand=True, padx=(6, 0)
        )

    def _open_edit_user_dialog(self, usr: Dict[str, Any]) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit User - {usr['username']}")
        dialog.geometry("430x460")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            scroll,
            text=f"User ID: #{usr['id']}  •  Username: {usr['username']} (Read-only)",
            font=ctk.CTkFont(size=11, weight="bold"),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Role *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        role_dropdown = ctk.CTkOptionMenu(scroll, values=config.APPROVED_ROLES)
        role_dropdown.set(usr["role"])
        role_dropdown.pack(fill="x", pady=(0, 8))

        employees = list_employees(self.session)
        emp_options = ["None (Standalone)"] + [f"{e['full_name']} ({e['employee_code']})" for e in employees]
        emp_map = {f"{e['full_name']} ({e['employee_code']})": e["employee_id"] for e in employees}
        id_to_emp_label = {v: k for k, v in emp_map.items()}

        ctk.CTkLabel(scroll, text="Linked Employee", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        emp_dropdown = ctk.CTkOptionMenu(scroll, values=emp_options)
        emp_dropdown.set(id_to_emp_label.get(usr["employee_id"], "None (Standalone)"))
        emp_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Account Status *", font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", pady=(0, 2))
        status_dropdown = ctk.CTkOptionMenu(scroll, values=["Active", "Disabled"])
        status_dropdown.set("Active" if usr["is_active"] else "Disabled")
        status_dropdown.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="New Password (Optional — leave blank to keep current)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        pwd_entry = ctk.CTkEntry(scroll, show="*", placeholder_text="Leave blank to preserve existing password")
        pwd_entry.pack(fill="x", pady=(0, 10))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def save_edit():
            emp_sel = emp_dropdown.get()
            emp_id = emp_map.get(emp_sel) if emp_sel != "None (Standalone)" else None
            try:
                update_user(
                    self.session,
                    usr["id"],
                    role=role_dropdown.get(),
                    employee_id=emp_id,
                    update_employee_link=True,
                    is_active=(status_dropdown.get() == "Active"),
                    new_password=pwd_entry.get() or None,
                )
                dialog.destroy()
                self.load_users()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Update User", command=save_edit).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(
            side="right", expand=True, padx=(6, 0)
        )

    def _toggle_user(self, user_id: int, new_status: bool) -> None:
        try:
            toggle_user_status(self.session, user_id, is_active=new_status)
            self.load_users()
        except Exception as exc:
            messagebox.showerror("Security Safeguard", str(exc))
