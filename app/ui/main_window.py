"""
Main Window for Employee Management System.

Implements the desktop layout with:
- Responsive left navigation sidebar displaying approved modules
- User identity display and role badge
- Role-based navigation and centralized permission enforcement
- Clean view switching with frame destruction to avoid leaks
- Functional logout and session termination
"""

from pathlib import Path
import threading
from typing import Any, Callable, Dict, Optional, Tuple
import customtkinter as ctk

from app.core import config
from app.services.audit_service import log_audit_event, report_application_error
from app.services.auth_service import logout_user
from app.services.employee_service import get_employee
from app.services.notification_service import get_unread_count
from app.services.rbac import PermissionDeniedError, can_access_module
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import close_all_action_overlays, close_all_filter_popovers
from app.ui.components.scroll_utils import install_app_scrolling
from app.ui.components.window_utils import (
    apply_maximized_state,
    atomic_redraw_scope,
    configure_maximized_startup,
)
from app.ui.pages.attendance_leave_page import AttendanceLeavePage
from app.ui.pages.backup_audit_page import BackupAuditPage
from app.ui.pages.dashboard_page import DashboardPage
from app.ui.pages.department_page import DepartmentPage
from app.ui.pages.employee_page import EmployeePage
from app.ui.pages.notifications_page import NotificationsPage
from app.ui.pages.payroll_page import PayrollPage
from app.ui.pages.performance_tasks_page import PerformanceTasksPage
from app.ui.pages.placeholder_page import PlaceholderPage
from app.ui.pages.user_management_page import UserManagementPage


class MainWindow(ctk.CTk):
    """Primary application window handling top-level layout, navigation, and role access."""

    def __init__(
        self,
        session: Optional[UserSession] = None,
        on_logout: Optional[Callable[[], None]] = None,
    ):
        super().__init__()

        if session is not None:
            self.session = session
            SessionManager.set_current_session(session)
        elif SessionManager.is_authenticated():
            self.session = SessionManager.get_current_session()
        else:
            # Default to Admin session when instantiated directly in test harness
            self.session = UserSession(
                user_id=1,
                username="admin",
                role=config.ROLE_ADMIN,
                is_authenticated=True,
            )
            SessionManager.set_current_session(self.session)

        if getattr(self.session, "must_change_password", False):
            SessionManager.clear_session()
            try:
                super().destroy()
            except Exception:
                pass
            raise PermissionDeniedError(
                "Mandatory password change required before entering EMS Desktop."
            )

        self.on_logout = on_logout
        self.logout_requested: bool = False
        self._logout_in_progress: bool = False
        self.last_logout_result: Optional[Dict[str, Any]] = None
        self.logout_btn: Optional[ctk.CTkButton] = None

        self.title(f"{config.APP_TITLE} - {config.DEVELOPMENT_STATUS}")
        self.geometry(f"{config.DEFAULT_WINDOW_WIDTH}x{config.DEFAULT_WINDOW_HEIGHT}")
        self.minsize(config.MIN_WINDOW_WIDTH, config.MIN_WINDOW_HEIGHT)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        ctk.set_appearance_mode(config.APPEARANCE_MODE)
        ctk.set_default_color_theme(config.COLOR_THEME)

        self.current_page_name: Optional[str] = None
        self.current_page_frame: Optional[ctk.CTkFrame] = None
        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._nav_fonts = {
            "active": ctk.CTkFont(size=12, weight="bold"),
            "normal": ctk.CTkFont(size=12, weight="normal"),
            "locked": ctk.CTkFont(size=11, weight="normal"),
        }
        self._prev_highlighted_module: Optional[str] = None
        self._page_cache: Dict[str, Tuple[ctk.CTkFrame, Tuple[int, int, int]]] = {}

        self._setup_layout()
        self._build_sidebar()
        self._build_content_area()

        install_app_scrolling(self)
        self.navigate_to("Dashboard")
        configure_maximized_startup(self)
        self.report_callback_exception = self._handle_tk_callback_exception

    def _handle_tk_callback_exception(self, exc_type, exc_value, exc_tb) -> None:
        """Capture unexpected Tkinter UI callback exceptions centrally without swallowing."""
        err_obj = exc_value if isinstance(exc_value, Exception) else Exception(str(exc_value))
        try:
            report_application_error(
                self.session,
                module="UI / Tkinter",
                action="GUI_CALLBACK_ERROR",
                exc=err_obj,
                entity_type="SYSTEM",
                record_id=self.current_page_name or "MainWindow",
                severity="ERROR",
                error_category="SYSTEM",
            )
        except Exception:
            pass
        super().report_callback_exception(exc_type, exc_value, exc_tb)

    def deiconify(self) -> None:
        """Preserve maximized window state when CustomTkinter maps the MainWindow in mainloop()."""
        super().deiconify()
        apply_maximized_state(self)

    def _setup_layout(self) -> None:
        """Configure grid layout for root window."""
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

    def _build_sidebar(self) -> None:
        """Construct the left navigation sidebar with user badge and role-filtered modules."""
        self.sidebar_frame = ctk.CTkFrame(self, width=240, corner_radius=0)
        self.sidebar_frame.grid(row=0, column=0, sticky="nsew")
        self.sidebar_frame.grid_rowconfigure(1, weight=1)
        self.sidebar_frame.grid_propagate(False)

        header_frame = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        header_frame.grid(row=0, column=0, padx=16, pady=(16, 8), sticky="ew")

        app_title = ctk.CTkLabel(
            header_frame,
            text="EMS Desktop",
            font=ctk.CTkFont(size=18, weight="bold"),
            anchor="w",
        )
        app_title.pack(fill="x")

        subtitle = ctk.CTkLabel(
            header_frame,
            text=f"{config.QUALITY_GOAL}",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        subtitle.pack(fill="x")

        user_badge_frame = ctk.CTkFrame(header_frame, fg_color=("gray85", "gray20"), corner_radius=6)
        user_badge_frame.pack(fill="x", pady=(10, 0))

        emp_sidebar_meta = None
        if self.session.role == config.ROLE_EMPLOYEE and self.session.employee_id:
            try:
                emp_sidebar_meta = get_employee(self.session, self.session.employee_id)
            except Exception:
                emp_sidebar_meta = None

        primary_user_text = (
            emp_sidebar_meta["full_name"]
            if emp_sidebar_meta and emp_sidebar_meta.get("full_name")
            else f"User: {self.session.username}"
        )
        user_label = ctk.CTkLabel(
            user_badge_frame,
            text=primary_user_text,
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        )
        user_label.pack(fill="x", padx=10, pady=(6, 1))

        if emp_sidebar_meta:
            emp_sub = f"{emp_sidebar_meta.get('employee_code', '')} • {emp_sidebar_meta.get('designation_name', '')}".strip(" •")
            if emp_sub:
                ctk.CTkLabel(
                    user_badge_frame,
                    text=emp_sub,
                    font=ctk.CTkFont(size=10),
                    text_color=("gray40", "gray70"),
                    anchor="w",
                ).pack(fill="x", padx=10, pady=(0, 2))

        role_colors = {
            config.ROLE_ADMIN: ("#0d6efd", "#0d6efd"),
            config.ROLE_HR_MANAGER: ("#198754", "#198754"),
            config.ROLE_EMPLOYEE: ("#6c757d", "#6c757d"),
        }
        role_color = role_colors.get(self.session.role, ("#6c757d", "#6c757d"))

        role_badge = ctk.CTkLabel(
            user_badge_frame,
            text=f"Role: {self.session.role}",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=role_color,
            anchor="w",
        )
        role_badge.pack(fill="x", padx=10, pady=(0, 6))

        self.nav_scroll = ctk.CTkScrollableFrame(
            self.sidebar_frame,
            fg_color="transparent",
            label_text="NAVIGATION MODULES",
            label_font=ctk.CTkFont(size=11, weight="bold"),
            label_text_color=("gray40", "gray60"),
        )
        self.nav_scroll.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)

        emp_label_map = {
            "Employee Management": "My Profile",
            "Payroll Management": "My Payslips",
        }

        # Generate Navigation Buttons only for role-accessible modules
        for module_name in config.MODULES:
            if not can_access_module(self.session.role, module_name):
                continue

            display_label = (
                emp_label_map.get(module_name, module_name)
                if self.session.role == config.ROLE_EMPLOYEE
                else module_name
            )
            btn = ctk.CTkButton(
                self.nav_scroll,
                text=display_label,
                font=ctk.CTkFont(size=12),
                anchor="w",
                height=36,
                corner_radius=6,
                fg_color="transparent",
                text_color=("gray10", "gray90"),
                hover_color=("gray80", "gray25"),
                command=lambda name=module_name: self.navigate_to(name, reset_filters=True),
            )
            btn.pack(fill="x", pady=2, padx=4)
            self.nav_buttons[module_name] = btn

        footer_frame = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        footer_frame.grid(row=2, column=0, padx=16, pady=(6, 14), sticky="ew")

        logout_btn = ctk.CTkButton(
            footer_frame,
            text="Sign Out",
            font=ctk.CTkFont(size=11, weight="bold"),
            height=30,
            corner_radius=6,
            fg_color=("#dc3545", "#c82333"),
            hover_color=("#bd2130", "#a71d2a"),
            command=self.logout,
        )
        self.logout_btn = logout_btn
        logout_btn.pack(fill="x", pady=(0, 8 if self.session.role != config.ROLE_EMPLOYEE else 0))

        if self.session.role != config.ROLE_EMPLOYEE:
            version_label = ctk.CTkLabel(
                footer_frame,
                text=f"v{config.APP_VERSION} (RBAC Active)",
                font=ctk.CTkFont(size=10),
                text_color=("gray50", "gray50"),
                anchor="w",
            )
            version_label.pack(fill="x")

            session_label = ctk.CTkLabel(
                footer_frame,
                text=f"Session: {config.ACADEMIC_SESSION}",
                font=ctk.CTkFont(size=10),
                text_color=("gray50", "gray50"),
                anchor="w",
            )
            session_label.pack(fill="x")

    def _build_content_area(self) -> None:
        """Construct the main content container and sync sidebar unread notification badge."""
        self.content_container = ctk.CTkFrame(self, fg_color=("gray95", "gray13"), corner_radius=0)
        self.content_container.grid(row=0, column=1, sticky="nsew")
        self.refresh_notifications()

    def refresh_notifications(self) -> None:
        """Sync the notification icon badge on the cached Dashboard page when unread count changes."""
        if getattr(self, "_is_destroyed", False):
            return
        dash_entry = self._page_cache.get("Dashboard")
        if dash_entry and dash_entry[0].winfo_exists():
            fn = getattr(dash_entry[0], "refresh_notification_badge", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass

    def open_notifications(self) -> bool:
        """Open the dedicated Notifications view cleanly from the Dashboard notification icon."""
        return self.navigate_to("Notifications", reset_filters=False)

    @staticmethod
    def _get_state_signature(include_backups: bool = False) -> Tuple[int, int, int]:
        """Lightweight mtime_ns check to refresh cached pages only when SQLite/backup files change."""
        try:
            db_p = Path(config.DEFAULT_DB_PATH)
            wal_p = Path(f"{db_p}-wal")
            db_t = db_p.stat().st_mtime_ns if db_p.is_file() else 0
            wal_t = wal_p.stat().st_mtime_ns if wal_p.is_file() else 0
            bak_t = 0
            if include_backups:
                bak_d = Path(config.BACKUP_DIR)
                if bak_d.is_dir():
                    bak_t = bak_d.stat().st_mtime_ns
            return (db_t, wal_t, bak_t)
        except Exception:
            return (0, 0, 0)

    def _refresh_cached_page(self, module_name: str, frame: ctk.CTkFrame) -> None:
        refresh_map = {
            "Dashboard": ("load_data",),
            "Employee Management": ("load_employees",),
            "Attendance & Leave": ("load_attendance", "load_leaves"),
            "Payroll Management": ("load_payroll",),
            "Department & Designation": ("load_departments", "load_designations"),
            "Performance & Tasks": ("load_reviews", "load_tasks"),
            "User & Role Management": ("load_users",),
            "Backup & Audit Logs": ("load_backups", "load_audit_logs"),
            "Notifications": ("load_notifications",),
        }
        for method_name in refresh_map.get(module_name, ()):
            fn = getattr(frame, method_name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass

    def navigate_to(self, module_name: str, reset_filters: bool = False) -> bool:
        """
        Switch view to the specified module page, validating RBAC permissions.
        Caches built module frames cleanly in-session and refreshes selectively
        whenever SQLite/backup timestamps change so navigation stays responsive.
        When reset_filters=True (sidebar navigation), resets any temporary view filters
        left behind by Dashboard KPI card shortcuts back to their clean defaults.

        Returns:
            bool: True if navigation succeeded, False if rejected by scope or RBAC.
        """
        # Allow sidebar modules plus internal Dashboard-launched 'Notifications' view
        is_internal_notif = module_name == "Notifications"
        if not is_internal_notif and module_name not in config.MODULES:
            return False

        # Enforce RBAC module access permission
        if is_internal_notif:
            if not (self.session and self.session.is_authenticated):
                return False
        elif not can_access_module(self.session.role, module_name):
            try:
                log_audit_event(
                    self.session,
                    action="PERMISSION_DENIED",
                    entity_type="AUTH",
                    record_id=module_name,
                    details=f"Blocked unauthorized navigation attempt to '{module_name}' by role '{self.session.role}'.",
                    outcome="DENIED",
                    module="Navigation",
                    severity="WARNING",
                    error_category="RBAC",
                )
            except Exception:
                pass
            # Unauthorized access attempt: keep existing view and reject
            return False

        self._update_nav_highlighting("Dashboard" if is_internal_notif else module_name)
        self.refresh_notifications()

        close_all_filter_popovers(self)
        close_all_action_overlays(self)

        cur_sig = self._get_state_signature(include_backups=(module_name == "Backup & Audit Logs"))

        if self.current_page_name == module_name and self.current_page_frame is not None:
            cached = self._page_cache.get(module_name)
            has_active_fn = getattr(self.current_page_frame, "has_active_filters", None)
            if reset_filters and hasattr(self.current_page_frame, "reset_filters"):
                if not callable(has_active_fn) or has_active_fn():
                    try:
                        self.current_page_frame.reset_filters()
                        self._page_cache[module_name] = (self.current_page_frame, cur_sig)
                    except Exception:
                        pass
                elif cached and cached[1] != cur_sig:
                    self._refresh_cached_page(module_name, self.current_page_frame)
                    self._page_cache[module_name] = (self.current_page_frame, cur_sig)
            elif cached and cached[0] is self.current_page_frame and cached[1] != cur_sig:
                self._refresh_cached_page(module_name, self.current_page_frame)
                self._page_cache[module_name] = (self.current_page_frame, cur_sig)
            return True

        old_frame = self.current_page_frame
        if old_frame is not None:
            if hasattr(old_frame, "close_audit_filter_overlay"):
                try:
                    old_frame.close_audit_filter_overlay(cancelled=True)
                except Exception:
                    pass
            for child_win in list(old_frame.winfo_children()):
                if isinstance(child_win, ctk.CTkToplevel):
                    try:
                        child_win.grab_release()
                    except Exception:
                        pass
                    try:
                        child_win.destroy()
                    except Exception:
                        pass

        target_frame: Optional[ctk.CTkFrame] = None
        cached_entry = self._page_cache.get(module_name)
        if cached_entry is not None:
            cached_frame, last_sig = cached_entry
            try:
                if cached_frame.winfo_exists():
                    target_frame = cached_frame
                    has_active_fn = getattr(cached_frame, "has_active_filters", None)
                    if reset_filters and hasattr(cached_frame, "reset_filters") and (not callable(has_active_fn) or has_active_fn()):
                        cached_frame.reset_filters()
                    elif cur_sig != last_sig:
                        self._refresh_cached_page(module_name, cached_frame)
                    self._page_cache[module_name] = (cached_frame, cur_sig)
            except Exception:
                self._page_cache.pop(module_name, None)
                target_frame = None

        if target_frame is None:
            page_map = {
                "Dashboard": DashboardPage,
                "Employee Management": EmployeePage,
                "Attendance & Leave": AttendanceLeavePage,
                "Payroll Management": PayrollPage,
                "Department & Designation": DepartmentPage,
                "Performance & Tasks": PerformanceTasksPage,
                "User & Role Management": UserManagementPage,
                "Backup & Audit Logs": BackupAuditPage,
                "Notifications": NotificationsPage,
            }
            page_cls = page_map.get(module_name, PlaceholderPage)
            if page_cls is PlaceholderPage:
                target_frame = PlaceholderPage(
                    master=self.content_container,
                    module_name=module_name,
                )
            else:
                target_frame = page_cls(
                    master=self.content_container,
                    session=self.session,
                )
                target_frame.module_name = module_name

        # Stage off-screen at full target dimensions and swap under Win32 redraw lock so no section paints progressively
        with atomic_redraw_scope(self.content_container):
            try:
                cw = max(int(self.content_container.winfo_width() or 0), 800)
                ch = max(int(self.content_container.winfo_height() or 0), 560)
                if not target_frame.winfo_ismapped():
                    target_frame.place(x=-20000, y=0, width=cw, height=ch)
                target_frame.update_idletasks()
            except Exception:
                pass

            if old_frame is not None and old_frame is not target_frame:
                try:
                    old_frame.place_forget()
                    old_frame.pack_forget()
                except Exception:
                    pass

            try:
                target_frame.place_forget()
            except Exception:
                pass
            self.current_page_name = module_name
            self.current_page_frame = target_frame
            target_frame.pack(fill="both", expand=True)
            try:
                self.content_container.update_idletasks()
            except Exception:
                pass
        self._page_cache[module_name] = (target_frame, cur_sig)
        return True

    def _update_nav_highlighting(self, active_module: str) -> None:
        """Visual indication of the currently selected sidebar item without redrawing unchanged buttons."""
        prev = self._prev_highlighted_module
        targets = set(self.nav_buttons.keys()) if prev is None else {prev, active_module}
        for name in targets:
            btn = self.nav_buttons.get(name)
            if btn is None:
                continue
            if name == active_module:
                btn.configure(
                    fg_color=("gray75", "#1f538d"),
                    text_color=("black", "white"),
                    font=self._nav_fonts["active"],
                )
            else:
                is_permitted = can_access_module(self.session.role, name)
                btn.configure(
                    fg_color="transparent",
                    text_color=("gray10", "gray90") if is_permitted else ("gray60", "gray40"),
                    font=self._nav_fonts["normal"] if is_permitted else self._nav_fonts["locked"],
                )
        self._prev_highlighted_module = active_module

    def _on_close(self) -> None:
        """Handle window close event from titlebar X button."""
        self.logout_requested = False
        self.destroy()

    def logout(self) -> None:
        """
        Terminate the active session cleanly:
        - Guards against duplicate Sign Out submissions
        - Creates & verifies an automatic SQLite logout backup while pumping UI tasks
        - Logs LOGOUT event and clears SessionManager even if backup fails
        - Transitions back to LoginWindow reliably
        """
        if self._logout_in_progress or getattr(self, "_is_destroyed", False):
            return
        self._logout_in_progress = True
        self.logout_requested = True

        if self.logout_btn is not None:
            try:
                self.logout_btn.configure(text="Signing Out...", state="disabled")
                self.update_idletasks()
            except Exception:
                pass

        prev_session = self.session
        logout_outcome: Dict[str, Any] = {}

        def _run_logout() -> None:
            try:
                logout_outcome["result"] = logout_user(prev_session)
            except Exception as exc:
                logout_outcome["error"] = str(exc)
            finally:
                SessionManager.clear_session()

        worker = threading.Thread(target=_run_logout, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(timeout=0.02)
            try:
                self.update_idletasks()
            except Exception:
                pass

        SessionManager.clear_session()
        self.last_logout_result = logout_outcome.get("result")
        self.session = None

        if self.on_logout:
            try:
                self.on_logout()
            except Exception:
                pass

        try:
            self.withdraw()
            self.update_idletasks()
        except Exception:
            pass

        self.destroy()

    def destroy(self) -> None:
        """Safely cancel any pending after callbacks, clear page cache, stop mainloop, and destroy root window."""
        if getattr(self, "_is_destroyed", False):
            return
        self._is_destroyed = True
        self._page_cache.clear()
        try:
            for after_id in self.tk.call("after", "info"):
                try:
                    self.after_cancel(after_id)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            self.quit()
        except Exception:
            pass
        try:
            super().destroy()
        except Exception:
            pass
