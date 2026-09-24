"""
Task Management Page for Employee Management System.

Implements Module 8:
- Task assignment and tracking with priority styling (Low, Medium, High, Critical)
- Status lifecycle workflow (Pending -> In Progress -> Completed / Cancelled)
- Employee self-service status progress updates
- Admin task deletion and assignment controls
- Audit logging on all task status changes
"""

from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import messagebox

from app.core import config
from app.services.employee_service import list_employees
from app.services.rbac import PERM_TASK_MANAGE_ALL, has_permission
from app.services.session import SessionManager, UserSession
from app.services.task_service import (
    PRIORITIES,
    STATUSES,
    TaskValidationError,
    create_task,
    delete_task,
    list_tasks,
    update_task_status,
)


class TaskPage(ctk.CTkFrame):
    """View managing operational tasks, employee assignments, and progress tracking."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_manage = has_permission(self.session, PERM_TASK_MANAGE_ALL)

        self._setup_layout()
        self.load_tasks()

    def _setup_layout(self) -> None:
        """Initialize frame layout."""
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        title_text = "Task Assignment & Tracking" if self.can_manage else "My Assigned Tasks"
        ctk.CTkLabel(
            header,
            text=title_text,
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        subtitle = (
            "Delegate operational tasks to employees, configure priority levels, and track project completion."
            if self.can_manage
            else "Review task assignments, update execution progress, and record work completion."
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

        filter_frame = ctk.CTkFrame(ctrl_bar, fg_color="transparent")
        filter_frame.grid(row=0, column=0, sticky="w")

        self.status_filter_opt = ctk.CTkOptionMenu(
            filter_frame,
            values=["All Statuses", "Pending", "In Progress", "Completed", "Cancelled"],
            width=130, command=lambda e: self.load_tasks()
        )
        self.status_filter_opt.pack(side="left", padx=(0, 6))

        self.priority_filter_opt = ctk.CTkOptionMenu(
            filter_frame,
            values=["All Priorities", "Critical", "High", "Medium", "Low"],
            width=130, command=lambda e: self.load_tasks()
        )
        self.priority_filter_opt.pack(side="left", padx=(0, 6))

        ctk.CTkButton(filter_frame, text="Filter", width=70, command=self.load_tasks).pack(side="left")

        if self.can_manage:
            create_btn = ctk.CTkButton(
                ctrl_bar,
                text="+ New Task",
                fg_color="#198754",
                hover_color="#157347",
                command=self._open_create_task_dialog,
            )
            create_btn.grid(row=0, column=1, sticky="e")

        self.list_scroll = ctk.CTkScrollableFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
        self.list_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))

    def load_tasks(self) -> None:
        """Fetch and display tasks."""
        for w in self.list_scroll.winfo_children():
            w.destroy()

        status_val = None
        if hasattr(self, "status_filter_opt"):
            val = self.status_filter_opt.get()
            if val != "All Statuses":
                status_val = val

        prio_val = None
        if hasattr(self, "priority_filter_opt"):
            val = self.priority_filter_opt.get()
            if val != "All Priorities":
                prio_val = val

        try:
            tasks = list_tasks(self.session, status=status_val, priority=prio_val)
        except Exception as exc:
            ctk.CTkLabel(self.list_scroll, text=f"Error loading tasks: {exc}").pack(padx=20, pady=20)
            return

        if not tasks:
            ctk.CTkLabel(
                self.list_scroll,
                text="No tasks found matching current filter criteria.",
                font=ctk.CTkFont(size=12),
                text_color=("gray40", "gray60"),
            ).pack(padx=20, pady=30)
            return

        for task in tasks:
            self._render_task_card(task)

    def _render_task_card(self, task: Dict[str, Any]) -> None:
        """Render a single task card."""
        card = ctk.CTkFrame(self.list_scroll, fg_color=("gray90", "gray18"), corner_radius=6)
        card.pack(fill="x", padx=4, pady=4)
        card.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(card, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w", padx=12, pady=10)

        head_line = ctk.CTkFrame(left_box, fg_color="transparent")
        head_line.pack(fill="x", anchor="w")

        ctk.CTkLabel(
            head_line,
            text=f"Task #{task['id']}  |  {task['title']}",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(side="left")

        prio_colors = {
            "Critical": "#dc3545",
            "High": "#fd7e14",
            "Medium": "#0d6efd",
            "Low": "#6c757d",
        }
        prio_color = prio_colors.get(task["priority"], "#6c757d")
        ctk.CTkLabel(
            head_line,
            text=f" {task['priority']} ",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="white",
            fg_color=prio_color,
            corner_radius=4,
        ).pack(side="left", padx=6)

        status_colors = {
            "Pending": "#ffc107",
            "In Progress": "#0dcaf0",
            "Completed": "#198754",
            "Cancelled": "#6c757d",
        }
        status_color = status_colors.get(task["status"], "#6c757d")
        ctk.CTkLabel(
            head_line,
            text=f" {task['status']} ",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="black" if task["status"] in ("Pending", "In Progress") else "white",
            fg_color=status_color,
            corner_radius=4,
        ).pack(side="left", padx=2)

        desc = task["description"] or "No detailed description provided."
        due = f"Due: {task['due_date']}" if task["due_date"] else "No due date"
        assigned = f"Assigned to: {task['assigned_to_name']} ({task['employee_code']})"
        assigned_by = f"Assigned by: {task.get('created_by_name') or 'System'}"
        created_at = f"Created: {task.get('created_at') or 'N/A'}"
        ctk.CTkLabel(
            left_box,
            text=f"{assigned}  |  {assigned_by}  |  {created_at}  |  {due}\n{desc}",
            font=ctk.CTkFont(size=11),
            text_color=("gray30", "gray70"),
            anchor="w",
            justify="left",
        ).pack(anchor="w", pady=(3, 0))

        right_box = ctk.CTkFrame(card, fg_color="transparent")
        right_box.grid(row=0, column=1, sticky="e", padx=12, pady=10)

        current_st = task["status"]
        if self.can_manage:
            next_options = [s for s in STATUSES if s != current_st]
            if next_options:
                status_menu = ctk.CTkOptionMenu(
                    right_box,
                    values=next_options,
                    width=110,
                    command=lambda new_val, t_id=task["id"]: self._change_status(t_id, new_val)
                )
                status_menu.set("Move To...")
                status_menu.pack(side="left", padx=3)

            del_btn = ctk.CTkButton(
                right_box, text="Delete", width=60, height=28,
                fg_color="#dc3545", hover_color="#bd2130",
                command=lambda t_id=task["id"], title=task["title"]: self._confirm_delete(t_id, title)
            )
            del_btn.pack(side="left", padx=3)

        elif task["status"] in ("Pending", "In Progress"):
            # Employee transition buttons
            if task["status"] == "Pending":
                ctk.CTkButton(
                    right_box, text="Start Work", width=90, height=28,
                    command=lambda t_id=task["id"]: self._change_status(t_id, "In Progress")
                ).pack(side="left", padx=3)
            elif task["status"] == "In Progress":
                ctk.CTkButton(
                    right_box, text="✔ Complete", width=95, height=28, fg_color="#198754", hover_color="#157347",
                    command=lambda t_id=task["id"]: self._change_status(t_id, "Completed")
                ).pack(side="left", padx=3)

    def _open_create_task_dialog(self) -> None:
        """Modal dialog to assign a task."""
        employees = list_employees(self.session, status="Active")
        if not employees:
            messagebox.showwarning("Notice", "No active employees available for task assignment.")
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title("Assign New Task")
        dialog.geometry("450x460")
        dialog.resizable(False, False)
        dialog.grab_set()

        scroll = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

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

        ctk.CTkLabel(scroll, text="Due Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        due_entry = ctk.CTkEntry(scroll, placeholder_text="YYYY-MM-DD")
        due_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(scroll, text="Task Description", font=ctk.CTkFont(size=11)).pack(anchor="w", pady=(0, 2))
        desc_entry = ctk.CTkTextbox(scroll, height=70)
        desc_entry.pack(fill="x", pady=(0, 10))

        err_label = ctk.CTkLabel(scroll, text="", text_color="#dc3545", font=ctk.CTkFont(size=11))
        err_label.pack(fill="x", pady=(0, 8))

        def save():
            title = title_entry.get().strip()
            emp_id = emp_map.get(emp_dropdown.get())
            prio = prio_dropdown.get()
            due = due_entry.get().strip() or None
            desc = desc_entry.get("1.0", "end").strip() or None

            try:
                create_task(
                    self.session,
                    title=title,
                    assigned_to_employee_id=emp_id,
                    description=desc,
                    priority=prio,
                    due_date=due,
                )
                dialog.destroy()
                self.load_tasks()
            except Exception as exc:
                err_label.configure(text=str(exc))

        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", pady=4)
        ctk.CTkButton(btn_row, text="Assign Task", fg_color="#198754", hover_color="#157347", command=save).pack(side="left", expand=True, padx=(0, 6))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray50", command=dialog.destroy).pack(side="right", expand=True, padx=(6, 0))

    def _change_status(self, task_id: int, new_status: str) -> None:
        """Update task status."""
        try:
            update_task_status(self.session, task_id, new_status)
            self.load_tasks()
        except Exception as exc:
            messagebox.showerror("Task Error", str(exc))

    def _confirm_delete(self, task_id: int, task_title: str) -> None:
        """Delete task with confirmation."""
        if messagebox.askyesno("Confirm Deletion", f"Permanently delete task '{task_title}'?"):
            try:
                delete_task(self.session, task_id)
                self.load_tasks()
            except Exception as exc:
                messagebox.showerror("Error", str(exc))
