"""
Notifications Page for Employee Management System.

Opened via Dashboard's header Notification Icon (🔔):
- Inbox Tab (All roles, strictly isolated per authenticated user)
  - Multi-column table with Search, single Filter overlay, Mark as Read,
    Mark All as Read, and full-detail modal viewer
- Sent Notifications Tab (Admin & HR Manager ONLY)
  - Multi-column table displaying all manually created/sent notification batches,
    target scope, recipients, read counts, and full detail inspection
- Separate Full-Content Send Notification Compose Panel (Admin & HR Manager ONLY)
  - Replaces the main Notifications view cleanly (not a small popup/overlay)
  - Targets All Active Employees or Selected Employees with live deliverable count,
    confirmation prompt, duplicate-click prevention, and SQLite audit logging
"""

from typing import Any, Dict, List, Optional
import uuid
import customtkinter as ctk
from tkinter import messagebox

from app.services.notification_service import (
    get_unread_count,
    list_deliverable_employees_for_notifications,
    list_notifications,
    list_sent_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    preview_manual_notification_recipients,
    send_manual_notification,
)
from app.services.rbac import (
    PERM_NOTIFICATION_SEND,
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
from app.ui.components.scroll_utils import ScrollManager
from app.ui.components.window_utils import (
    atomic_redraw_scope,
    finish_atomic_dialog,
    prepare_atomic_tabs,
)


_TYPE_LABELS: Dict[str, str] = {
    "MANUAL_ANNOUNCEMENT": "Announcement",
    "LEAVE_SUBMITTED": "Leave Request",
    "LEAVE_APPROVED": "Leave Approved",
    "LEAVE_REJECTED": "Leave Rejected",
    "ATTENDANCE_CORRECTION_REQUESTED": "Correction Request",
    "ATTENDANCE_CORRECTION_APPROVED": "Correction Approved",
    "ATTENDANCE_CORRECTION_REJECTED": "Correction Rejected",
    "TASK_EXTENSION_REQUESTED": "Deadline Request",
    "TASK_EXTENSION_APPROVED": "Deadline Approved",
    "TASK_EXTENSION_REJECTED": "Deadline Rejected",
}


class NotificationsPage(ctk.CTkFrame):
    """Dedicated Notification Inbox, Sent Notifications table, and full-page Compose workspace."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.can_send = has_permission(self.session, PERM_NOTIFICATION_SEND)

        self._active_view: str = "inbox"
        self._filter_snap: Dict[str, str] = {}
        self._compose_recipients: List[Dict[str, Any]] = []
        self._compose_check_vars: Dict[int, ctk.BooleanVar] = {}
        self._compose_submission_token: str = uuid.uuid4().hex
        self._send_in_progress: bool = False

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.inbox_container = ctk.CTkFrame(self, fg_color="transparent")
        self.compose_container: Optional[ctk.CTkFrame] = None

        self._build_main_view()
        if self.can_send:
            self.compose_container = ctk.CTkFrame(self, fg_color="transparent")
            self._build_compose_view()

        self.inbox_container.grid(row=0, column=0, sticky="nsew")
        self.load_notifications()

    def _center_dialog(self, dialog: ctk.CTkToplevel, width: int, height: int) -> None:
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

    def _notify_shell_refresh(self) -> None:
        try:
            top = self.winfo_toplevel()
            if hasattr(top, "refresh_notifications"):
                top.refresh_notifications()
        except Exception:
            pass

    def _go_back_to_dashboard(self) -> None:
        try:
            top = self.winfo_toplevel()
            if hasattr(top, "navigate_to"):
                top.navigate_to("Dashboard", reset_filters=False)
        except Exception:
            pass

    def _build_main_view(self) -> None:
        self.inbox_container.grid_rowconfigure(1, weight=1)
        self.inbox_container.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self.inbox_container, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkButton(
            header,
            text="← Dashboard",
            width=116,
            height=34,
            fg_color="gray45",
            hover_color="gray35",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._go_back_to_dashboard,
        ).grid(row=0, column=0, rowspan=2, padx=(14, 14), pady=12, sticky="w")

        ctk.CTkLabel(
            header,
            text="Notifications",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=1, pady=(12, 2), sticky="w")

        self.inbox_subtitle = ctk.CTkLabel(
            header,
            text="Inbox for operational alerts, approvals, and announcements",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.inbox_subtitle.grid(row=1, column=1, pady=(0, 12), sticky="w")

        hdr_actions = ctk.CTkFrame(header, fg_color="transparent")
        hdr_actions.grid(row=0, column=2, rowspan=2, padx=16, pady=12, sticky="e")

        self.mark_all_btn = ctk.CTkButton(
            hdr_actions,
            text="Mark All as Read",
            width=126,
            height=32,
            fg_color="gray45",
            hover_color="gray35",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._handle_mark_all_read,
        )
        self.mark_all_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            hdr_actions,
            text="⟳ Refresh",
            width=92,
            height=32,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.load_notifications,
        ).pack(side="left", padx=(0, 8 if self.can_send else 0))

        if self.can_send:
            self.send_notif_nav_btn = ctk.CTkButton(
                hdr_actions,
                text="+ Send Notification",
                width=148,
                height=32,
                fg_color="#198754",
                hover_color="#157347",
                font=ctk.CTkFont(size=12, weight="bold"),
                command=self.open_compose_panel,
            )
            self.send_notif_nav_btn.pack(side="left")

        if self.can_send:
            def _on_tab_change() -> None:
                close_all_filter_popovers(self.winfo_toplevel())
                close_all_action_overlays(self.winfo_toplevel())

            self.notif_tabview = ctk.CTkTabview(self.inbox_container, corner_radius=8, command=_on_tab_change)
            self.notif_tabview.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
            self.tab_inbox = self.notif_tabview.add("Inbox")
            self.tab_sent = self.notif_tabview.add("Sent Notifications")
            self._build_inbox_tab(self.tab_inbox)
            self._build_sent_tab(self.tab_sent)
            prepare_atomic_tabs(self.notif_tabview)
        else:
            emp_host = ctk.CTkFrame(self.inbox_container, fg_color="transparent")
            emp_host.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
            self._build_inbox_tab(emp_host)

    def _build_inbox_tab(self, host: ctk.CTkFrame) -> None:
        host.grid_rowconfigure(2, weight=1)
        host.grid_columnconfigure(0, weight=1)

        toolbar = ctk.CTkFrame(host, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        toolbar.grid_columnconfigure(0, weight=1)

        left_bar = ctk.CTkFrame(toolbar, fg_color="transparent")
        left_bar.grid(row=0, column=0, sticky="w")
        self.search_entry = ctk.CTkEntry(
            left_bar,
            placeholder_text="Search notification title, message, or type...",
            width=300,
        )
        self.search_entry.pack(side="left", padx=(0, 6))
        self.search_entry.bind("<Return>", lambda _e: self.load_inbox_notifications())
        ctk.CTkButton(left_bar, text="Search", width=78, command=self.load_inbox_notifications).pack(side="left")

        right_bar = ctk.CTkFrame(toolbar, fg_color="transparent")
        right_bar.grid(row=0, column=1, sticky="e")

        def _count_filters() -> int:
            return 1 if self.status_filter_opt.get() != "All Statuses" else 0

        def _snap() -> None:
            self._filter_snap = {"status": self.status_filter_opt.get()}

        def _restore() -> None:
            if self._filter_snap:
                self.status_filter_opt.set(self._filter_snap.get("status", "All Statuses"))

        def _clear() -> None:
            self.status_filter_opt.set("All Statuses")
            self.load_inbox_notifications()

        self.filter_popover = FilterOverlayPopover(
            button_parent=right_bar,
            overlay_parent=host,
            title="Filter Options",
            on_apply=self.load_inbox_notifications,
            on_clear=_clear,
            count_active=_count_filters,
            panel_width=270,
            on_open=_snap,
            on_cancel=_restore,
        )
        self.filter_popover.button.pack(side="left")

        pop = self.filter_popover.body
        ctk.CTkLabel(pop, text="Read Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(
            fill="x", pady=(0, 2)
        )
        self.status_filter_opt = ctk.CTkOptionMenu(
            pop,
            values=["All Statuses", "Unread", "Read"],
            width=230,
        )
        self.status_filter_opt.set("All Statuses")
        self.status_filter_opt.pack(fill="x", pady=(0, 4))

        self.active_bar = ActiveFilterSummaryBar(host)

        self.list_scroll = ctk.CTkScrollableFrame(
            host,
            fg_color=("gray95", "gray14"),
            corner_radius=8,
        )
        self.list_scroll.grid(row=2, column=0, sticky="nsew")
        ScrollManager.install(self.list_scroll)

    def _build_sent_tab(self, host: ctk.CTkFrame) -> None:
        host.grid_rowconfigure(1, weight=1)
        host.grid_columnconfigure(0, weight=1)

        toolbar = ctk.CTkFrame(host, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        toolbar.grid_columnconfigure(0, weight=1)

        left_bar = ctk.CTkFrame(toolbar, fg_color="transparent")
        left_bar.grid(row=0, column=0, sticky="w")
        self.sent_search_entry = ctk.CTkEntry(
            left_bar,
            placeholder_text="Search sent title, message, sender, or recipient...",
            width=320,
        )
        self.sent_search_entry.pack(side="left", padx=(0, 6))
        self.sent_search_entry.bind("<Return>", lambda _e: self.load_sent_notifications())
        ctk.CTkButton(left_bar, text="Search", width=78, command=self.load_sent_notifications).pack(side="left")

        self.sent_count_label = ctk.CTkLabel(
            toolbar,
            text="Sent announcements shown in table form",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="e",
        )
        self.sent_count_label.grid(row=0, column=1, sticky="e")

        self.sent_scroll = ctk.CTkScrollableFrame(
            host,
            fg_color=("gray95", "gray14"),
            corner_radius=8,
        )
        self.sent_scroll.grid(row=1, column=0, sticky="nsew")
        ScrollManager.install(self.sent_scroll)

    def _build_compose_view(self) -> None:
        if self.compose_container is None:
            return
        self.compose_container.grid_rowconfigure(1, weight=1)
        self.compose_container.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self.compose_container, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkButton(
            header,
            text="← Back to Notifications",
            width=165,
            height=34,
            fg_color="gray45",
            hover_color="gray35",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.show_inbox_panel,
        ).grid(row=0, column=0, rowspan=2, padx=(16, 14), pady=12, sticky="w")

        ctk.CTkLabel(
            header,
            text="Send Notification",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=1, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Compose an announcement or operational alert delivered directly to employees' Inbox.",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=1, pady=(0, 12), sticky="w")

        body_card = ctk.CTkFrame(self.compose_container, fg_color=("gray95", "gray14"), corner_radius=8)
        body_card.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        body_card.grid_rowconfigure(2, weight=1)
        body_card.grid_columnconfigure(0, weight=1)
        body_card.grid_columnconfigure(1, weight=1)

        # Left column: Recipient selection
        rec_panel = ctk.CTkFrame(body_card, fg_color=("gray90", "gray17"), corner_radius=8)
        rec_panel.grid(row=0, column=0, rowspan=3, sticky="nsew", padx=(14, 8), pady=14)
        rec_panel.grid_rowconfigure(3, weight=1)
        rec_panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            rec_panel,
            text="1. Recipient Selection",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=14, pady=(12, 6), sticky="w")

        self.target_mode_var = ctk.StringVar(value="SELECTED")
        mode_row = ctk.CTkFrame(rec_panel, fg_color="transparent")
        mode_row.grid(row=1, column=0, padx=14, pady=(0, 8), sticky="ew")

        ctk.CTkRadioButton(
            mode_row,
            text="Selected Employees",
            variable=self.target_mode_var,
            value="SELECTED",
            command=self._on_recipient_mode_changed,
        ).pack(side="left", padx=(0, 16))
        ctk.CTkRadioButton(
            mode_row,
            text="All Active Employees",
            variable=self.target_mode_var,
            value="ALL_ACTIVE",
            command=self._on_recipient_mode_changed,
        ).pack(side="left")

        sel_tools = ctk.CTkFrame(rec_panel, fg_color="transparent")
        sel_tools.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")
        sel_tools.grid_columnconfigure(0, weight=1)

        self.compose_emp_search = ctk.CTkEntry(sel_tools, placeholder_text="Filter recipient list...", height=28)
        self.compose_emp_search.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.compose_emp_search.bind("<KeyRelease>", lambda _e: self._render_recipient_checklist())

        self.select_all_btn = ctk.CTkButton(
            sel_tools, text="Select All", width=78, height=28, fg_color="gray45", hover_color="gray35", command=self._select_all_recipients
        )
        self.select_all_btn.grid(row=0, column=1, padx=(0, 4))
        self.clear_all_btn = ctk.CTkButton(
            sel_tools, text="Clear", width=60, height=28, fg_color="gray45", hover_color="gray35", command=self._clear_all_recipients
        )
        self.clear_all_btn.grid(row=0, column=2)

        self.recipient_scroll = ctk.CTkScrollableFrame(rec_panel, fg_color=("gray96", "gray14"), corner_radius=6)
        self.recipient_scroll.grid(row=3, column=0, padx=14, pady=(0, 8), sticky="nsew")
        ScrollManager.install(self.recipient_scroll)

        self.recipient_count_label = ctk.CTkLabel(
            rec_panel,
            text="Recipients: 0 deliverable employee accounts selected",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#0dcaf0",
            anchor="w",
        )
        self.recipient_count_label.grid(row=4, column=0, padx=14, pady=(0, 12), sticky="w")

        # Right column: Notification Content
        msg_panel = ctk.CTkFrame(body_card, fg_color=("gray90", "gray17"), corner_radius=8)
        msg_panel.grid(row=0, column=1, rowspan=3, sticky="nsew", padx=(8, 14), pady=14)
        msg_panel.grid_rowconfigure(4, weight=1)
        msg_panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            msg_panel,
            text="2. Notification Content",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=14, pady=(12, 8), sticky="w")

        ctk.CTkLabel(msg_panel, text="Notification Title *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").grid(
            row=1, column=0, padx=14, pady=(0, 2), sticky="w"
        )
        self.compose_title_entry = ctk.CTkEntry(
            msg_panel,
            placeholder_text="Enter a clear notification title (e.g., Monthly Townhall Schedule)",
            height=34,
        )
        self.compose_title_entry.grid(row=2, column=0, padx=14, pady=(0, 10), sticky="ew")

        ctk.CTkLabel(msg_panel, text="Message *", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").grid(
            row=3, column=0, padx=14, pady=(0, 2), sticky="w"
        )
        self.compose_message_box = ctk.CTkTextbox(msg_panel)
        self.compose_message_box.grid(row=4, column=0, padx=14, pady=(0, 8), sticky="nsew")

        self.compose_err_label = ctk.CTkLabel(
            msg_panel,
            text="",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#ef4444",
            wraplength=460,
            anchor="w",
            justify="left",
        )
        self.compose_err_label.grid(row=5, column=0, padx=14, pady=(0, 10), sticky="ew")

        footer = ctk.CTkFrame(self.compose_container, fg_color=("gray88", "gray17"), corner_radius=8)
        footer.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 16))
        footer.grid_columnconfigure(0, weight=1)

        btn_bar = ctk.CTkFrame(footer, fg_color="transparent")
        btn_bar.grid(row=0, column=1, padx=14, pady=10, sticky="e")

        ctk.CTkButton(
            btn_bar,
            text="Cancel",
            width=110,
            height=34,
            fg_color="gray45",
            hover_color="gray35",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.show_inbox_panel,
        ).pack(side="left", padx=(0, 8))

        self.compose_send_btn = ctk.CTkButton(
            btn_bar,
            text="Send Notification",
            width=160,
            height=34,
            fg_color="#198754",
            hover_color="#157347",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._handle_send_notification,
        )
        self.compose_send_btn.pack(side="left")

    def open_compose_panel(self) -> bool:
        """Switch atomically from Notifications main view to the full-page Send Notification panel."""
        if not self.can_send or self.compose_container is None:
            messagebox.showerror("Access Denied", "Only Admin and HR Manager may send notifications.")
            return False

        close_all_filter_popovers(self.winfo_toplevel())
        close_all_action_overlays(self.winfo_toplevel())

        self._compose_submission_token = uuid.uuid4().hex
        self._send_in_progress = False
        self.compose_send_btn.configure(state="normal")
        self.compose_title_entry.delete(0, "end")
        self.compose_message_box.delete("1.0", "end")
        self.compose_err_label.configure(text="")
        self.compose_emp_search.delete(0, "end")
        self.target_mode_var.set("SELECTED")

        self._compose_recipients = list_deliverable_employees_for_notifications(self.session)
        self._compose_check_vars = {
            int(r["employee_id"]): ctk.BooleanVar(value=False)
            for r in self._compose_recipients
        }
        self._render_recipient_checklist()
        self._on_recipient_mode_changed()

        with atomic_redraw_scope(self):
            self.inbox_container.grid_forget()
            self.compose_container.grid(row=0, column=0, sticky="nsew")
            self._active_view = "compose"
            self.update_idletasks()
        return True

    def show_inbox_panel(self, select_sent_tab: bool = False) -> None:
        """Switch atomically back to Notifications main view (Inbox or Sent Notifications)."""
        with atomic_redraw_scope(self):
            if self.compose_container is not None:
                self.compose_container.grid_forget()
            self.inbox_container.grid(row=0, column=0, sticky="nsew")
            self._active_view = "inbox"
            if select_sent_tab and self.can_send and hasattr(self, "notif_tabview"):
                self.notif_tabview.set("Sent Notifications")
            self.load_notifications()
            self.update_idletasks()

    def _on_recipient_mode_changed(self) -> None:
        mode = self.target_mode_var.get()
        is_selected = mode == "SELECTED"
        self.select_all_btn.configure(state="normal" if is_selected else "disabled")
        self.clear_all_btn.configure(state="normal" if is_selected else "disabled")
        self.compose_emp_search.configure(state="normal" if is_selected else "disabled")
        self._render_recipient_checklist()
        self._update_recipient_count()

    def _render_recipient_checklist(self) -> None:
        if not hasattr(self, "recipient_scroll"):
            return
        is_selected = self.target_mode_var.get() == "SELECTED"
        q = self.compose_emp_search.get().strip().lower() if hasattr(self, "compose_emp_search") else ""

        with atomic_redraw_scope(self.recipient_scroll):
            for w in self.recipient_scroll.winfo_children():
                w.destroy()

            if not is_selected:
                ctk.CTkLabel(
                    self.recipient_scroll,
                    text=(
                        f"All {len(self._compose_recipients)} Active Employees with active login accounts\n"
                        "will receive this notification cleanly in their Inbox."
                    ),
                    font=ctk.CTkFont(size=12, weight="bold"),
                    text_color=("#198754", "#20c997"),
                    justify="left",
                    anchor="w",
                ).pack(fill="x", padx=12, pady=16)
                return

            matched = [
                r for r in self._compose_recipients
                if not q or q in f"{r['employee_code']} {r['full_name']} {r['department_name']} {r['designation_name']}".lower()
            ]
            if not matched:
                ctk.CTkLabel(
                    self.recipient_scroll,
                    text="No matching active deliverable employees found.",
                    font=ctk.CTkFont(size=11),
                    text_color=("gray45", "gray60"),
                ).pack(padx=12, pady=16)
                return

            for r in matched:
                eid = int(r["employee_id"])
                var = self._compose_check_vars[eid]
                lbl = f"{r['employee_code']} — {r['full_name']} ({r['department_name']} • {r['role']})"
                ctk.CTkCheckBox(
                    self.recipient_scroll,
                    text=lbl,
                    variable=var,
                    command=self._update_recipient_count,
                    font=ctk.CTkFont(size=11),
                ).pack(fill="x", padx=10, pady=4, anchor="w")

    def _select_all_recipients(self) -> None:
        for var in self._compose_check_vars.values():
            var.set(True)
        self._update_recipient_count()

    def _clear_all_recipients(self) -> None:
        for var in self._compose_check_vars.values():
            var.set(False)
        self._update_recipient_count()

    def _selected_employee_ids(self) -> List[int]:
        return [eid for eid, var in self._compose_check_vars.items() if var.get()]

    def _update_recipient_count(self) -> None:
        mode = self.target_mode_var.get()
        if mode == "ALL_ACTIVE":
            cnt = len(self._compose_recipients)
            self.recipient_count_label.configure(
                text=f"Recipients Ready: All {cnt} active deliverable employee account(s)",
                text_color=("#198754", "#20c997") if cnt > 0 else "#dc3545",
            )
        else:
            cnt = len(self._selected_employee_ids())
            self.recipient_count_label.configure(
                text=f"Recipients Ready: {cnt} selected deliverable employee account(s)",
                text_color=("#198754", "#20c997") if cnt > 0 else ("gray45", "gray65"),
            )

    def _handle_send_notification(self) -> None:
        if self._send_in_progress:
            return
        self.compose_err_label.configure(text="")
        mode = self.target_mode_var.get()
        selected_ids = self._selected_employee_ids()
        title_txt = self.compose_title_entry.get().strip()
        msg_txt = self.compose_message_box.get("1.0", "end").strip()

        if len(title_txt) < 2:
            self.compose_err_label.configure(text="Notification Title must be at least 2 characters.")
            return
        if len(msg_txt) < 3:
            self.compose_err_label.configure(text="Message must be at least 3 characters.")
            return

        recipients = preview_manual_notification_recipients(
            self.session,
            target_mode=mode,
            employee_ids=selected_ids,
        )
        if not recipients:
            self.compose_err_label.configure(text="Select at least one active employee with an active account.")
            return

        if not messagebox.askyesno(
            "Confirm Send Notification",
            f"Send '{title_txt}' to {len(recipients)} active employee recipient(s)?",
        ):
            return

        self._send_in_progress = True
        self.compose_send_btn.configure(state="disabled")
        try:
            res = send_manual_notification(
                self.session,
                title=title_txt,
                message=msg_txt,
                target_mode=mode,
                employee_ids=selected_ids,
                submission_token=self._compose_submission_token,
            )
            self.show_inbox_panel(select_sent_tab=True)
            self._notify_shell_refresh()
            messagebox.showinfo(
                "Notification Sent",
                f"Notification delivered to {res['recipient_count']} recipient(s) and recorded in Sent Notifications.",
            )
        except Exception as exc:
            self._send_in_progress = False
            self.compose_send_btn.configure(state="normal")
            self.compose_err_label.configure(text=str(exc))

    def has_active_filters(self) -> bool:
        if self._active_view != "inbox":
            return True
        if hasattr(self, "search_entry") and self.search_entry.get().strip():
            return True
        if hasattr(self, "sent_search_entry") and self.sent_search_entry.get().strip():
            return True
        if hasattr(self, "status_filter_opt") and self.status_filter_opt.get() != "All Statuses":
            return True
        return False

    def reset_filters(self) -> None:
        if self._active_view != "inbox":
            if self.compose_container is not None:
                self.compose_container.grid_forget()
            self.inbox_container.grid(row=0, column=0, sticky="nsew")
            self._active_view = "inbox"
        if hasattr(self, "search_entry"):
            self.search_entry.delete(0, "end")
        if hasattr(self, "sent_search_entry"):
            self.sent_search_entry.delete(0, "end")
        if hasattr(self, "status_filter_opt"):
            self.status_filter_opt.set("All Statuses")
        if self.can_send and hasattr(self, "notif_tabview"):
            try:
                self.notif_tabview.set("Inbox")
            except Exception:
                pass
        self.load_notifications()

    def load_notifications(self) -> None:
        """Refresh Inbox and (for Admin/HR) Sent Notifications tables cleanly."""
        self.load_inbox_notifications()
        if self.can_send:
            self.load_sent_notifications()

    def load_inbox_notifications(self) -> None:
        """Fetch real user Inbox notifications from SQLite and render table atomically."""
        if not hasattr(self, "list_scroll") or not (self.session and self.session.is_authenticated):
            return

        raw_status = self.status_filter_opt.get() if hasattr(self, "status_filter_opt") else "All Statuses"
        read_filter = raw_status.lower() if raw_status in ("Unread", "Read") else None
        q = self.search_entry.get().strip() if hasattr(self, "search_entry") and self.search_entry.get().strip() else None

        chips = []
        if read_filter:
            def _rm_status():
                self.status_filter_opt.set("All Statuses")
                self.load_inbox_notifications()
            chips.append(("status", f"Status: {raw_status}", _rm_status))

        if hasattr(self, "filter_popover"):
            self.filter_popover.refresh_badge()
        if hasattr(self, "active_bar"):
            if chips:
                self.active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.active_bar.set_chips(chips)

        try:
            unread_cnt = get_unread_count(self.session)
            records = list_notifications(self.session, read_filter=read_filter, search_query=q, limit=150)
        except Exception as exc:
            for w in self.list_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.list_scroll, text=f"Error loading notifications: {exc}").pack(padx=20, pady=20)
            return

        self.inbox_subtitle.configure(
            text=f"Showing {len(records)} inbox alert(s)  •  {unread_cnt} unread"
        )
        self.mark_all_btn.configure(state="normal" if unread_cnt > 0 else "disabled")

        columns = [
            {"label": "ID", "minsize": 52, "weight": 0, "anchor": "center"},
            {"label": "Date & Time", "minsize": 135, "weight": 0, "anchor": "center"},
            {"label": "Type", "minsize": 125, "weight": 0, "anchor": "center"},
            {"label": "Title", "minsize": 180, "weight": 2, "anchor": "w"},
            {"label": "Message Preview", "minsize": 240, "weight": 3, "anchor": "w"},
            {"label": "Status", "minsize": 78, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
        ]

        rows: List[Dict[str, Any]] = []
        for n in records:
            is_unread = int(n["is_read"]) == 0
            type_disp = _TYPE_LABELS.get(n["notification_type"], n["notification_type"])
            msg_full = str(n.get("message") or "").replace("\n", " ")
            preview = msg_full if len(msg_full) <= 85 else f"{msg_full[:82]}..."
            bg, fg = ("#0d6efd", "white") if is_unread else ("#6c757d", "white")

            acts: List[Dict[str, Any]] = [
                {
                    "text": "View Details",
                    "bold": True,
                    "command": lambda item=n: self._open_detail_dialog(item),
                }
            ]
            if is_unread:
                acts.append(
                    {
                        "text": "Mark as Read",
                        "fg_color": "#198754",
                        "hover_color": "#157347",
                        "command": lambda nid=n["id"]: self._handle_mark_single_read(nid),
                    }
                )

            rows.append(
                {
                    "cells": [
                        {"text": f"#{n['id']}", "bold": is_unread},
                        {"text": n["created_at"]},
                        {"text": type_disp},
                        {"text": n["title"], "bold": is_unread, "wraplength": 195},
                        {"text": preview, "text_color": ("gray25", "gray80") if is_unread else ("gray45", "gray62"), "wraplength": 270},
                        {"text": "Unread" if is_unread else "Read", "badge_bg": bg, "badge_fg": fg},
                    ],
                    "actions": acts,
                    "actions_title": f"Notification #{n['id']}",
                }
            )

        render_data_table(
            self.list_scroll,
            columns,
            rows,
            empty_message="No notifications found in your Inbox.",
            cell_padx=8,
            cell_pady=7,
        )

    def load_sent_notifications(self) -> None:
        """Render all sent/created notifications for Admin/HR in structured multi-column table format."""
        if not self.can_send or not hasattr(self, "sent_scroll"):
            return

        q = self.sent_search_entry.get().strip() if hasattr(self, "sent_search_entry") and self.sent_search_entry.get().strip() else None
        try:
            batches = list_sent_notifications(self.session, search_query=q, limit=150)
        except Exception as exc:
            for w in self.sent_scroll.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.sent_scroll, text=f"Error loading sent notifications: {exc}").pack(padx=20, pady=20)
            return

        self.sent_count_label.configure(text=f"Showing {len(batches)} sent notification batch(es)")

        columns = [
            {"label": "Batch", "minsize": 60, "weight": 0, "anchor": "center"},
            {"label": "Sent Date & Time", "minsize": 135, "weight": 0, "anchor": "center"},
            {"label": "Sender", "minsize": 100, "weight": 0, "anchor": "center"},
            {"label": "Recipients", "minsize": 180, "weight": 2, "anchor": "w"},
            {"label": "Title", "minsize": 165, "weight": 2, "anchor": "w"},
            {"label": "Message Preview", "minsize": 210, "weight": 3, "anchor": "w"},
            {"label": "Read Status", "minsize": 92, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
        ]

        rows: List[Dict[str, Any]] = []
        for b in batches:
            tot = int(b.get("recipient_count") or 0)
            rd = int(b.get("read_count") or 0)
            scope = b.get("target_scope") or "SELECTED"
            rec_names = str(b.get("recipient_names") or "")
            rec_disp = (
                f"All Active Employees ({tot})"
                if scope == "ALL_ACTIVE"
                else (rec_names if len(rec_names) <= 45 else f"{tot} Selected: {rec_names[:34]}...")
            )
            msg_full = str(b.get("message") or "").replace("\n", " ")
            preview = msg_full if len(msg_full) <= 70 else f"{msg_full[:67]}..."
            bg, fg = ("#198754", "white") if (tot > 0 and rd == tot) else ("#0d6efd", "white")

            rows.append(
                {
                    "cells": [
                        {"text": f"#{b['id']}", "bold": True},
                        {"text": b["sent_at"]},
                        {"text": b.get("sender_username") or "Admin"},
                        {"text": rec_disp, "wraplength": 195},
                        {"text": b["title"], "bold": True, "wraplength": 175},
                        {"text": preview, "text_color": ("gray35", "gray75"), "wraplength": 225},
                        {"text": f"{rd} / {tot} Read", "badge_bg": bg, "badge_fg": fg},
                    ],
                    "actions": [
                        {
                            "text": "View Details",
                            "bold": True,
                            "command": lambda item=b: self._open_sent_detail_dialog(item),
                        }
                    ],
                    "actions_title": f"Sent Notification #{b['id']}",
                }
            )

        render_data_table(
            self.sent_scroll,
            columns,
            rows,
            empty_message="No manual notifications have been sent yet. Click '+ Send Notification' to send one.",
            cell_padx=8,
            cell_pady=7,
        )

    def _handle_mark_single_read(self, notification_id: int) -> None:
        try:
            mark_notification_read(self.session, notification_id)
            self.load_notifications()
            self._notify_shell_refresh()
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _handle_mark_all_read(self) -> None:
        try:
            mark_all_notifications_read(self.session)
            self.load_notifications()
            self._notify_shell_refresh()
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _open_detail_dialog(self, notif: Dict[str, Any]) -> ctk.CTkToplevel:
        was_unread = int(notif["is_read"]) == 0
        if was_unread:
            try:
                mark_notification_read(self.session, notif["id"])
                self.load_notifications()
                self._notify_shell_refresh()
            except Exception:
                pass

        dlg = ctk.CTkToplevel(self)
        dlg.withdraw()
        dlg.title(f"Notification #{notif['id']} Details")
        self._center_dialog(dlg, 540, 360)
        dlg.minsize(460, 300)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(dlg, fg_color=("gray88", "gray18"), corner_radius=8)
        hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        ctk.CTkLabel(
            hdr,
            text=notif["title"],
            font=ctk.CTkFont(size=15, weight="bold"),
            wraplength=480,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 2))
        type_disp = _TYPE_LABELS.get(notif["notification_type"], notif["notification_type"])
        ctk.CTkLabel(
            hdr,
            text=f"Type: {type_disp}  •  Sent: {notif['created_at']}  •  Status: Read",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 10))

        body = ctk.CTkScrollableFrame(dlg, fg_color=("gray94", "gray15"), corner_radius=8)
        body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        ScrollManager.install(body)
        ctk.CTkLabel(
            body,
            text=notif["message"],
            font=ctk.CTkFont(size=12),
            wraplength=470,
            justify="left",
            anchor="nw",
        ).pack(fill="both", expand=True, padx=14, pady=12)

        ctk.CTkButton(dlg, text="Close", width=110, command=dlg.destroy).grid(row=2, column=0, pady=(2, 14))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        finish_atomic_dialog(dlg)
        return dlg

    def _open_sent_detail_dialog(self, batch: Dict[str, Any]) -> ctk.CTkToplevel:
        dlg = ctk.CTkToplevel(self)
        dlg.withdraw()
        dlg.title(f"Sent Notification Batch #{batch['id']}")
        self._center_dialog(dlg, 560, 400)
        dlg.minsize(480, 320)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(dlg, fg_color=("gray88", "gray18"), corner_radius=8)
        hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        ctk.CTkLabel(
            hdr,
            text=batch["title"],
            font=ctk.CTkFont(size=15, weight="bold"),
            wraplength=500,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 2))
        tot = int(batch.get("recipient_count") or 0)
        rd = int(batch.get("read_count") or 0)
        ctk.CTkLabel(
            hdr,
            text=f"Sent by: {batch.get('sender_username') or 'Admin'}  •  {batch['sent_at']}  •  {rd} / {tot} Read",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 10))

        body = ctk.CTkScrollableFrame(dlg, fg_color=("gray94", "gray15"), corner_radius=8)
        body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        ScrollManager.install(body)
        ctk.CTkLabel(
            body,
            text=f"Recipients ({batch.get('target_scope') or 'SELECTED'}):\n{batch.get('recipient_names') or '—'}",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#0dcaf0",
            wraplength=490,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 8))
        ctk.CTkLabel(
            body,
            text=batch["message"],
            font=ctk.CTkFont(size=12),
            wraplength=490,
            justify="left",
            anchor="nw",
        ).pack(fill="both", expand=True, padx=14, pady=(0, 12))

        ctk.CTkButton(dlg, text="Close", width=110, command=dlg.destroy).grid(row=2, column=0, pady=(2, 14))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        finish_atomic_dialog(dlg)
        return dlg
