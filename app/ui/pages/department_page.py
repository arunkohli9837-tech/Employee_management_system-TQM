"""
Department & Designation Page for Employee Management System.

Implements Module 6:
- Tabbed interface: "Departments" and "Designations"
- Search filtering, detailed listing with linked counts
- Add/Edit modal dialogs with validation error feedback
- Safe deletion confirmation with referential integrity feedback
- Role-based permissions (Admin & HR Manager manage; Employee views only)
"""

from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.department_service import (
    ValidationError,
    create_department,
    create_designation,
    delete_department,
    delete_designation,
    get_department,
    get_designation,
    list_departments,
    list_designations,
    update_department,
    update_designation,
)
from app.services.rbac import PERM_DEPT_MANAGE, PERM_DESIG_MANAGE, has_permission
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    close_all_action_overlays,
    close_all_filter_popovers,
    render_data_table,
)
from app.ui.components.window_utils import prepare_atomic_tabs


class DepartmentPage(ctk.CTkFrame):
    """View managing Departments and Designations."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_DEPT_MANAGE)

        self._setup_layout()
        self.load_departments()
        self.load_designations()

    def has_active_filters(self) -> bool:
        """Return True if any non-default tab or filter criteria are active."""
        if hasattr(self, "tabview"):
            try:
                if self.tabview.get() != "Departments":
                    return True
            except Exception:
                pass
        if hasattr(self, "dept_search_entry") and self.dept_search_entry.get().strip():
            return True
        if hasattr(self, "dept_staff_filter_opt") and self.dept_staff_filter_opt.get() != "All Departments":
            return True
        if hasattr(self, "desig_search_entry") and self.desig_search_entry.get().strip():
            return True
        if hasattr(self, "desig_dept_filter_opt") and self.desig_dept_filter_opt.get() != "All Departments":
            return True
        if hasattr(self, "desig_status_filter_opt") and self.desig_status_filter_opt.get() != "All Designations":
            return True
        return False

    def reset_filters(self) -> None:
        """Restore default Department & Designation tab and search fields when navigated via sidebar."""
        if hasattr(self, "tabview"):
            try:
                self.tabview.set("Departments")
            except Exception:
                pass
        if hasattr(self, "dept_search_entry"):
            self.dept_search_entry.delete(0, "end")
        if hasattr(self, "dept_staff_filter_opt"):
            self.dept_staff_filter_opt.set("All Departments")
        if hasattr(self, "desig_search_entry"):
            self.desig_search_entry.delete(0, "end")
        if hasattr(self, "desig_dept_filter_opt"):
            self.desig_dept_filter_opt.set("All Departments")
        if hasattr(self, "desig_status_filter_opt"):
            self.desig_status_filter_opt.set("All Designations")
        self.load_departments()
        self.load_designations()

    def _setup_layout(self) -> None:
        """Create tabbed layout for departments and designations."""
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Department & Designation Management",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Maintain organizational hierarchy, department allocations, and designations.",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        def _on_tab_switch() -> None:
            close_all_filter_popovers(self.winfo_toplevel())
            close_all_action_overlays(self.winfo_toplevel())

        self.tabview = ctk.CTkTabview(
            self,
            corner_radius=8,
            command=_on_tab_switch,
        )
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))

        self.tab_depts = self.tabview.add("Departments")
        self.tab_desigs = self.tabview.add("Designations")

        self._dept_filter_snap: Dict[str, str] = {}
        self._desig_filter_snap: Dict[str, str] = {}

        self._setup_departments_tab()
        self._setup_designations_tab()
        prepare_atomic_tabs(self.tabview)

    def _setup_departments_tab(self) -> None:
        self.tab_depts.grid_rowconfigure(2, weight=1)
        self.tab_depts.grid_columnconfigure(0, weight=1)

        ctrl_bar = ctk.CTkFrame(self.tab_depts, fg_color="transparent")
        ctrl_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w")
        self.dept_search_entry = ctk.CTkEntry(
            left_box, placeholder_text="Search code, department name, or description...", width=300
        )
        self.dept_search_entry.pack(side="left", padx=(0, 6))
        self.dept_search_entry.bind("<Return>", lambda e: self.load_departments())
        ctk.CTkButton(left_box, text="Search", width=76, command=self.load_departments).pack(side="left")

        right_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e")

        def _snap_dept() -> None:
            self._dept_filter_snap = {"staff": self.dept_staff_filter_opt.get()}

        def _restore_dept() -> None:
            if self._dept_filter_snap:
                self.dept_staff_filter_opt.set(self._dept_filter_snap.get("staff", "All Departments"))

        def _clear_dept() -> None:
            self.dept_staff_filter_opt.set("All Departments")
            self.load_departments()

        self.dept_filter_popover = FilterOverlayPopover(
            button_parent=right_box,
            overlay_parent=self.tab_depts,
            title="Filter Options",
            on_apply=self.load_departments,
            on_clear=_clear_dept,
            count_active=lambda: 1 if self.dept_staff_filter_opt.get() != "All Departments" else 0,
            panel_width=285,
            on_open=_snap_dept,
            on_cancel=_restore_dept,
        )
        self.dept_filter_popover.button.pack(side="left", padx=(0, 8 if self.can_manage else 0))

        ctk.CTkLabel(
            self.dept_filter_popover.body,
            text="Department Allocation",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 2))
        self.dept_staff_filter_opt = ctk.CTkOptionMenu(
            self.dept_filter_popover.body,
            values=["All Departments", "With Employees", "No Employees", "With Designations"],
            width=250,
        )
        self.dept_staff_filter_opt.set("All Departments")
        self.dept_staff_filter_opt.pack(fill="x", pady=(0, 4))

        if self.can_manage:
            ctk.CTkButton(
                right_box,
                text="+ Add Department",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_add_department_dialog,
            ).pack(side="left")

        self.dept_active_bar = ActiveFilterSummaryBar(self.tab_depts)

        self.dept_list_scroll = ctk.CTkScrollableFrame(self.tab_depts, fg_color=("gray95", "gray14"))
        self.dept_list_scroll.grid(row=2, column=0, sticky="nsew")

    def load_departments(self) -> None:
        """Fetch and display departments in a structured multi-column table."""
        search_term = self.dept_search_entry.get().strip() if hasattr(self, "dept_search_entry") else None
        alloc_val = self.dept_staff_filter_opt.get() if hasattr(self, "dept_staff_filter_opt") else "All Departments"
        chips = []
        if alloc_val != "All Departments":
            def _rm_alloc():
                self.dept_staff_filter_opt.set("All Departments")
                self.load_departments()
            chips.append(("alloc", f"Filter: {alloc_val}", _rm_alloc))
        if hasattr(self, "dept_filter_popover"):
            self.dept_filter_popover.refresh_badge()
        if hasattr(self, "dept_active_bar"):
            if chips:
                self.dept_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.dept_active_bar.set_chips(chips)

        try:
            depts = list_departments(self.session, search=search_term)
        except Exception as exc:
            for w in self.dept_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.dept_list_scroll, text=f"Error loading departments: {exc}").pack(padx=16, pady=16)
            return

        if alloc_val == "With Employees":
            depts = [d for d in depts if int(d.get("employee_count") or 0) > 0]
        elif alloc_val == "No Employees":
            depts = [d for d in depts if int(d.get("employee_count") or 0) == 0]
        elif alloc_val == "With Designations":
            depts = [d for d in depts if int(d.get("designation_count") or 0) > 0]

        if hasattr(self, "desig_dept_filter_opt"):
            try:
                all_depts = list_departments(self.session)
                cur_sel = self.desig_dept_filter_opt.get()
                opts = ["All Departments"] + [d["name"] for d in all_depts]
                self.desig_dept_filter_opt.configure(values=opts)
                self.desig_dept_filter_opt.set(cur_sel if cur_sel in opts else "All Departments")
            except Exception:
                pass

        columns = [
            {"label": "ID", "minsize": 60, "weight": 0, "anchor": "center"},
            {"label": "Dept Code", "minsize": 100, "weight": 0, "anchor": "center"},
            {"label": "Department Name", "minsize": 180, "weight": 2, "anchor": "w"},
            {"label": "Description", "minsize": 220, "weight": 3, "anchor": "w"},
            {"label": "Designations", "minsize": 100, "weight": 0, "anchor": "center"},
            {"label": "Employees", "minsize": 95, "weight": 0, "anchor": "center"},
        ]
        if self.can_manage:
            columns.append({"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"})

        rows: List[Dict[str, Any]] = []
        for dept in depts:
            code_display = dept.get("department_code") or "UNASSIGNED"
            desc = dept["description"] or "—"
            row_entry: Dict[str, Any] = {
                "cells": [
                    {"text": f"#{dept['id']}", "bold": True, "font_size": 12},
                    {"text": code_display, "bold": True, "font_size": 12},
                    {"text": dept["name"], "bold": True, "font_size": 12},
                    {"text": desc, "text_color": ("gray35", "gray70"), "wraplength": 280, "font_size": 12},
                    {"text": str(dept["designation_count"]), "font_size": 12},
                    {"text": str(dept["employee_count"]), "font_size": 12},
                ]
            }
            if self.can_manage:
                row_entry["actions"] = [
                    {"text": "Edit", "width": 58, "command": lambda d=dept: self._open_edit_department_dialog(d)},
                    {
                        "text": "Delete",
                        "width": 62,
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "command": lambda d_id=dept["id"], d_name=dept["name"]: self._confirm_delete_department(d_id, d_name),
                    },
                ]
            rows.append(row_entry)

        render_data_table(
            self.dept_list_scroll,
            columns,
            rows,
            "No departments found. Click '+ Add Department' to create one.",
            cell_padx=10,
        )

    def _open_add_department_dialog(self) -> None:
        """Modal dialog to add a department."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Add Department")
        dialog.geometry("420x340")
        dialog.resizable(False, False)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="Department Code *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(16, 2))
        code_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. D001")
        code_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Department Name *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        name_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. Information Technology")
        name_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Description", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=20, pady=(0, 2))
        desc_entry = ctk.CTkEntry(dialog, placeholder_text="Optional description")
        desc_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def save():
            code = code_entry.get().strip()
            name = name_entry.get().strip()
            desc = desc_entry.get().strip()
            try:
                create_department(self.session, name, desc, department_code=code)
                dialog.destroy()
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Save Department", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _open_edit_department_dialog(self, dept: Dict[str, Any]) -> None:
        """Modal dialog to edit department."""
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Department - {dept['name']}")
        dialog.geometry("420x370")
        dialog.resizable(False, False)
        dialog.grab_set()

        ctk.CTkLabel(
            dialog, text=f"Department ID: #{dept['id']} (Auto-generated)",
            font=ctk.CTkFont(size=11, slant="italic"), text_color=("gray40", "gray60")
        ).pack(anchor="w", padx=20, pady=(14, 6))

        ctk.CTkLabel(dialog, text="Department Code *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        code_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. D001")
        if dept.get("department_code"):
            code_entry.insert(0, dept["department_code"])
        code_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Department Name *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        name_entry = ctk.CTkEntry(dialog)
        name_entry.insert(0, dept["name"])
        name_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Description", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=20, pady=(0, 2))
        desc_entry = ctk.CTkEntry(dialog)
        if dept["description"]:
            desc_entry.insert(0, dept["description"])
        desc_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def update():
            code = code_entry.get().strip()
            name = name_entry.get().strip()
            desc = desc_entry.get().strip()
            try:
                update_department(self.session, dept["id"], name, desc, department_code=code)
                dialog.destroy()
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Update Department", command=update).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _confirm_delete_department(self, dept_id: int, dept_name: str) -> None:
        """Confirm and delete department."""
        if messagebox.askyesno("Confirm Deletion", f"Are you sure you want to delete department '{dept_name}'?"):
            try:
                delete_department(self.session, dept_id)
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                messagebox.showerror("Cannot Delete Department", str(exc))

    def _setup_designations_tab(self) -> None:
        self.tab_desigs.grid_rowconfigure(2, weight=1)
        self.tab_desigs.grid_columnconfigure(0, weight=1)

        ctrl_bar = ctk.CTkFrame(self.tab_desigs, fg_color="transparent")
        ctrl_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctrl_bar.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w")
        self.desig_search_entry = ctk.CTkEntry(
            left_box, placeholder_text="Search code, designation, or department...", width=300
        )
        self.desig_search_entry.pack(side="left", padx=(0, 6))
        self.desig_search_entry.bind("<Return>", lambda e: self.load_designations())
        ctk.CTkButton(left_box, text="Search", width=76, command=self.load_designations).pack(side="left")

        right_box = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e")

        def _count_desig() -> int:
            cnt = 0
            if self.desig_dept_filter_opt.get() != "All Departments":
                cnt += 1
            if self.desig_status_filter_opt.get() != "All Designations":
                cnt += 1
            return cnt

        def _snap_desig() -> None:
            self._desig_filter_snap = {
                "dept": self.desig_dept_filter_opt.get(),
                "status": self.desig_status_filter_opt.get(),
            }

        def _restore_desig() -> None:
            if not self._desig_filter_snap:
                return
            self.desig_dept_filter_opt.set(self._desig_filter_snap.get("dept", "All Departments"))
            self.desig_status_filter_opt.set(self._desig_filter_snap.get("status", "All Designations"))

        def _clear_desig() -> None:
            self.desig_dept_filter_opt.set("All Departments")
            self.desig_status_filter_opt.set("All Designations")
            self.load_designations()

        self.desig_filter_popover = FilterOverlayPopover(
            button_parent=right_box,
            overlay_parent=self.tab_desigs,
            title="Filter Options",
            on_apply=self.load_designations,
            on_clear=_clear_desig,
            count_active=_count_desig,
            panel_width=295,
            on_open=_snap_desig,
            on_cancel=_restore_desig,
        )
        self.desig_filter_popover.button.pack(side="left", padx=(0, 8 if self.can_manage else 0))

        pop_b = self.desig_filter_popover.body
        ctk.CTkLabel(pop_b, text="Department", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        dept_choices = ["All Departments"] + [d["name"] for d in list_departments(self.session)]
        self.desig_dept_filter_opt = ctk.CTkOptionMenu(pop_b, values=dept_choices, width=255)
        self.desig_dept_filter_opt.set("All Departments")
        self.desig_dept_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_b, text="Assignment Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.desig_status_filter_opt = ctk.CTkOptionMenu(
            pop_b,
            values=["All Designations", "Assigned to Staff", "Unassigned"],
            width=255,
        )
        self.desig_status_filter_opt.set("All Designations")
        self.desig_status_filter_opt.pack(fill="x", pady=(0, 4))

        if self.can_manage:
            ctk.CTkButton(
                right_box,
                text="+ Add Designation",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_add_designation_dialog,
            ).pack(side="left")

        self.desig_active_bar = ActiveFilterSummaryBar(self.tab_desigs)

        self.desig_list_scroll = ctk.CTkScrollableFrame(self.tab_desigs, fg_color=("gray95", "gray14"))
        self.desig_list_scroll.grid(row=2, column=0, sticky="nsew")

    def load_designations(self) -> None:
        """Fetch and display designations in a structured multi-column table."""
        search_term = self.desig_search_entry.get().strip() if hasattr(self, "desig_search_entry") else None
        dept_val = self.desig_dept_filter_opt.get() if hasattr(self, "desig_dept_filter_opt") else "All Departments"
        st_val = self.desig_status_filter_opt.get() if hasattr(self, "desig_status_filter_opt") else "All Designations"

        chips = []
        if dept_val != "All Departments":
            def _rm_d_dept():
                self.desig_dept_filter_opt.set("All Departments")
                self.load_designations()
            chips.append(("dept", f"Dept: {dept_val}", _rm_d_dept))
        if st_val != "All Designations":
            def _rm_d_st():
                self.desig_status_filter_opt.set("All Designations")
                self.load_designations()
            chips.append(("st", f"Staffing: {st_val}", _rm_d_st))
        if hasattr(self, "desig_filter_popover"):
            self.desig_filter_popover.refresh_badge()
        if hasattr(self, "desig_active_bar"):
            if chips:
                self.desig_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.desig_active_bar.set_chips(chips)

        try:
            desigs = list_designations(self.session, search=search_term)
        except Exception as exc:
            for w in self.desig_list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.desig_list_scroll, text=f"Error loading designations: {exc}").pack(padx=16, pady=16)
            return

        if dept_val != "All Departments":
            desigs = [d for d in desigs if d.get("department_name") == dept_val]
        if st_val == "Assigned to Staff":
            desigs = [d for d in desigs if int(d.get("employee_count") or 0) > 0]
        elif st_val == "Unassigned":
            desigs = [d for d in desigs if int(d.get("employee_count") or 0) == 0]

        columns = [
            {"label": "ID", "minsize": 60, "weight": 0, "anchor": "center"},
            {"label": "Code", "minsize": 95, "weight": 0, "anchor": "center"},
            {"label": "Designation Name", "minsize": 180, "weight": 2, "anchor": "w"},
            {"label": "Department", "minsize": 180, "weight": 2, "anchor": "w"},
            {"label": "Description", "minsize": 200, "weight": 3, "anchor": "w"},
            {"label": "Employees", "minsize": 95, "weight": 0, "anchor": "center"},
        ]
        if self.can_manage:
            columns.append({"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"})

        rows: List[Dict[str, Any]] = []
        for desig in desigs:
            d_code = desig.get("designation_code") or "UNASSIGNED"
            dept_code_str = f" ({desig['department_code']})" if desig.get("department_code") else ""
            desc = desig["description"] or "—"
            row_entry: Dict[str, Any] = {
                "cells": [
                    {"text": f"#{desig['id']}", "bold": True, "font_size": 12},
                    {"text": d_code, "bold": True, "font_size": 12},
                    {"text": desig["name"], "bold": True, "font_size": 12},
                    {"text": f"{desig['department_name']}{dept_code_str}", "font_size": 12},
                    {"text": desc, "text_color": ("gray35", "gray70"), "wraplength": 250, "font_size": 12},
                    {"text": str(desig["employee_count"]), "font_size": 12},
                ]
            }
            if self.can_manage:
                row_entry["actions"] = [
                    {"text": "Edit", "width": 58, "command": lambda d=desig: self._open_edit_designation_dialog(d)},
                    {
                        "text": "Delete",
                        "width": 62,
                        "fg_color": "#dc3545",
                        "hover_color": "#bd2130",
                        "command": lambda d_id=desig["id"], d_name=desig["name"]: self._confirm_delete_designation(d_id, d_name),
                    },
                ]
            rows.append(row_entry)

        render_data_table(
            self.desig_list_scroll,
            columns,
            rows,
            "No designations found. Click '+ Add Designation' to create one.",
            cell_padx=10,
        )

    def _open_add_designation_dialog(self) -> None:
        """Modal dialog to add designation."""
        depts = list_departments(self.session)
        if not depts:
            messagebox.showwarning("Notice", "Please create at least one department first.")
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title("Add Designation")
        dialog.geometry("430x380")
        dialog.resizable(False, False)
        dialog.grab_set()

        dept_map = {d["name"]: d["id"] for d in depts}
        dept_names = list(dept_map.keys())

        ctk.CTkLabel(dialog, text="Designation Code *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(16, 2))
        code_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. DES001")
        code_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Designation Name *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        name_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. Software Developer")
        name_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Department *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        dept_dropdown = ctk.CTkOptionMenu(dialog, values=dept_names)
        dept_dropdown.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Description", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=20, pady=(0, 2))
        desc_entry = ctk.CTkEntry(dialog, placeholder_text="Optional description")
        desc_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def save():
            code = code_entry.get().strip()
            selected_dept = dept_dropdown.get()
            dept_id = dept_map.get(selected_dept)
            name = name_entry.get().strip()
            desc = desc_entry.get().strip()
            try:
                create_designation(self.session, dept_id, name, desc, designation_code=code)
                dialog.destroy()
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Save Designation", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _open_edit_designation_dialog(self, desig: Dict[str, Any]) -> None:
        """Modal dialog to edit designation."""
        depts = list_departments(self.session)
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Designation - {desig['name']}")
        dialog.geometry("430x410")
        dialog.resizable(False, False)
        dialog.grab_set()

        dept_map = {d["name"]: d["id"] for d in depts}
        dept_names = list(dept_map.keys())

        ctk.CTkLabel(
            dialog, text=f"Designation ID: #{desig['id']} (Auto-generated)",
            font=ctk.CTkFont(size=11, slant="italic"), text_color=("gray40", "gray60")
        ).pack(anchor="w", padx=20, pady=(14, 6))

        ctk.CTkLabel(dialog, text="Designation Code *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        code_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. DES001")
        if desig.get("designation_code"):
            code_entry.insert(0, desig["designation_code"])
        code_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Designation Name *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        name_entry = ctk.CTkEntry(dialog)
        name_entry.insert(0, desig["name"])
        name_entry.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Department *", font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=20, pady=(0, 2))
        dept_dropdown = ctk.CTkOptionMenu(dialog, values=dept_names)
        dept_dropdown.set(desig["department_name"])
        dept_dropdown.pack(fill="x", padx=20, pady=(0, 10))

        ctk.CTkLabel(dialog, text="Description", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=20, pady=(0, 2))
        desc_entry = ctk.CTkEntry(dialog)
        if desig["description"]:
            desc_entry.insert(0, desig["description"])
        desc_entry.pack(fill="x", padx=20, pady=(0, 12))

        err_label = ctk.CTkLabel(dialog, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", padx=20, pady=(0, 8))

        def update():
            code = code_entry.get().strip()
            dept_id = dept_map.get(dept_dropdown.get())
            name = name_entry.get().strip()
            desc = desc_entry.get().strip()
            try:
                update_designation(self.session, desig["id"], dept_id, name, desc, designation_code=code)
                dialog.destroy()
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=4)
        ctk.CTkButton(btn_row, text="Update Designation", command=update).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _confirm_delete_designation(self, desig_id: int, desig_name: str) -> None:
        """Confirm and delete designation."""
        if messagebox.askyesno("Confirm Deletion", f"Are you sure you want to delete designation '{desig_name}'?"):
            try:
                delete_designation(self.session, desig_id)
                self.load_departments()
                self.load_designations()
            except Exception as exc:
                messagebox.showerror("Cannot Delete Designation", str(exc))
