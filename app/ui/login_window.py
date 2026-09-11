"""
CustomTkinter Login Screen for Employee Management System.

Presents a secure desktop authentication interface with:
- Window opened in a maximized state on Windows while preserving minimize/maximize/close controls
- Centered authentication card layout adaptable to various display resolutions
- Username and password inputs
- Show/Hide password toggle
- Keyboard navigation (Enter key bindings)
- Clear validation and rate-limiting messages
- Direct session establishment without fake authentication
"""

import sys
from typing import Callable, Optional
import customtkinter as ctk

from app.core import config
from app.services.auth_service import (
    authenticate_user,
    complete_first_login_password_change,
    has_any_users,
    logout_user,
)
from app.services.session import SessionManager, UserSession
from app.ui.components.window_utils import apply_maximized_state, configure_maximized_startup


class LoginWindow(ctk.CTk):
    """Primary desktop authentication window."""

    def __init__(self, on_login_success: Optional[Callable[[UserSession], None]] = None):
        super().__init__()

        self.on_login_success = on_login_success
        self.authenticated_session: Optional[UserSession] = None

        self.title(f"{config.APP_TITLE} - Sign In")
        self.geometry("520x650")
        self.minsize(480, 560)
        self.resizable(True, True)

        ctk.set_appearance_mode(config.APPEARANCE_MODE)
        ctk.set_default_color_theme(config.COLOR_THEME)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_ui()
        configure_maximized_startup(self)

    def deiconify(self) -> None:
        """Preserve maximized window state when CustomTkinter maps the window in mainloop()."""
        super().deiconify()
        apply_maximized_state(self)

    def _on_close(self) -> None:
        """Handle window close event from titlebar X button."""
        self.authenticated_session = None
        SessionManager.clear_session()
        self.destroy()

    def _build_ui(self) -> None:
        """Construct the centered login card interface."""
        self.center_wrapper = ctk.CTkFrame(self, fg_color="transparent", width=440)
        self.center_wrapper.pack(expand=True, padx=20, pady=20)

        header_frame = ctk.CTkFrame(self.center_wrapper, fg_color="transparent")
        header_frame.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            header_frame,
            text=config.APP_TITLE,
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack()

        ctk.CTkLabel(
            header_frame,
            text=f"{config.ACADEMIC_SUBJECT}\nSession {config.ACADEMIC_SESSION}",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            justify="center",
        ).pack(pady=(2, 0))

        self.card = ctk.CTkFrame(self.center_wrapper, width=420, corner_radius=10)
        self.card.pack(fill="x", padx=10, pady=4)

        self._render_sign_in_card()

        ctk.CTkLabel(
            self.center_wrapper,
            text="Assigned Goal: Q01 – Improve Reliability (User Roles & Access Control)",
            font=ctk.CTkFont(size=10, slant="italic"),
            text_color=("gray40", "gray60"),
        ).pack(pady=(8, 0))

    def _render_sign_in_card(self) -> None:
        """Render standard username/password Sign In widgets inside self.card."""
        for child in self.card.winfo_children():
            child.destroy()

        card = self.card
        self.first_login_session = None
        self.title(f"{config.APP_TITLE} - Sign In")

        ctk.CTkLabel(
            card,
            text="User Authentication",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(pady=(20, 4))

        ctk.CTkLabel(
            card,
            text="Sign in to access your authorized modules",
            font=ctk.CTkFont(size=12),
            text_color=("gray30", "gray70"),
        ).pack(pady=(0, 12))

        if not has_any_users():
            notice_frame = ctk.CTkFrame(card, fg_color=("#fff3cd", "#4a3c00"), corner_radius=6)
            notice_frame.pack(fill="x", padx=24, pady=(0, 12))
            ctk.CTkLabel(
                notice_frame,
                text="System Setup Required:\nNo user accounts exist yet.\nRun 'python bootstrap_admin.py' to provision.",
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=("#856404", "#ffd966"),
                justify="center",
            ).pack(padx=12, pady=8)

        ctk.CTkLabel(
            card,
            text="Username",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=28, pady=(4, 2))

        self.username_entry = ctk.CTkEntry(
            card,
            placeholder_text="Enter your username",
            height=36,
            corner_radius=6,
        )
        self.username_entry.pack(fill="x", padx=28, pady=(0, 12))
        self.username_entry.bind("<Return>", lambda event: self.password_entry.focus_set())

        ctk.CTkLabel(
            card,
            text="Password",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=28, pady=(0, 2))

        self.password_entry = ctk.CTkEntry(
            card,
            placeholder_text="Enter your password",
            show="*",
            height=36,
            corner_radius=6,
        )
        self.password_entry.pack(fill="x", padx=28, pady=(0, 6))
        self.password_entry.bind("<Return>", lambda event: self._handle_login())

        self.show_password_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            card,
            text="Show password",
            variable=self.show_password_var,
            command=self._toggle_password_visibility,
            font=ctk.CTkFont(size=11),
            checkbox_width=18,
            checkbox_height=18,
        ).pack(anchor="w", padx=28, pady=(0, 14))

        self.status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("red", "#ff6b6b"),
            wraplength=340,
            justify="center",
        )
        self.status_label.pack(fill="x", padx=24, pady=(0, 10))

        self.login_button = ctk.CTkButton(
            card,
            text="Sign In",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=40,
            corner_radius=6,
            command=self._handle_login,
        )
        self.login_button.pack(fill="x", padx=28, pady=(0, 16))
        self.username_entry.focus_set()

    def _render_first_login_password_card(self, pending_session: UserSession) -> None:
        """Render mandatory first-login/reset password replacement inside the same LoginWindow."""
        for child in self.card.winfo_children():
            child.destroy()

        card = self.card
        self.first_login_session = pending_session
        self.title(f"{config.APP_TITLE} - Change Password Required")

        ctk.CTkLabel(
            card,
            text="Mandatory Password Change",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(pady=(20, 4))

        ctk.CTkLabel(
            card,
            text=f"Signed in as '{pending_session.username}' with a temporary password.\nChoose a permanent password to enter your workspace.",
            font=ctk.CTkFont(size=11),
            text_color=("gray30", "gray70"),
            wraplength=350,
            justify="center",
        ).pack(pady=(0, 10))

        ctk.CTkLabel(
            card,
            text="New Password",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=28, pady=(4, 2))
        self.new_password_entry = ctk.CTkEntry(
            card,
            placeholder_text="Min 8 chars, upper, lower, digit & special",
            show="*",
            height=36,
            corner_radius=6,
        )
        self.new_password_entry.pack(fill="x", padx=28, pady=(0, 10))
        self.new_password_entry.bind("<Return>", lambda _e: self.confirm_password_entry.focus_set())

        ctk.CTkLabel(
            card,
            text="Confirm Password",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=28, pady=(0, 2))
        self.confirm_password_entry = ctk.CTkEntry(
            card,
            placeholder_text="Re-enter your new password",
            show="*",
            height=36,
            corner_radius=6,
        )
        self.confirm_password_entry.pack(fill="x", padx=28, pady=(0, 6))
        self.confirm_password_entry.bind("<Return>", lambda _e: self._handle_first_login_password_update())

        self.first_login_show_var = ctk.BooleanVar(value=False)

        def _toggle_first_pw() -> None:
            mask = "" if self.first_login_show_var.get() else "*"
            self.new_password_entry.configure(show=mask)
            self.confirm_password_entry.configure(show=mask)

        ctk.CTkCheckBox(
            card,
            text="Show password",
            variable=self.first_login_show_var,
            command=_toggle_first_pw,
            font=ctk.CTkFont(size=11),
            checkbox_width=18,
            checkbox_height=18,
        ).pack(anchor="w", padx=28, pady=(0, 10))

        self.first_login_status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("red", "#ff6b6b"),
            wraplength=340,
            justify="center",
        )
        self.first_login_status_label.pack(fill="x", padx=24, pady=(0, 10))

        self.update_password_btn = ctk.CTkButton(
            card,
            text="Update Password & Continue",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            corner_radius=6,
            command=self._handle_first_login_password_update,
        )
        self.update_password_btn.pack(fill="x", padx=28, pady=(0, 8))

        self.cancel_password_change_btn = ctk.CTkButton(
            card,
            text="Cancel & Sign Out",
            height=34,
            corner_radius=6,
            fg_color="gray42",
            hover_color="gray32",
            command=self._cancel_first_login_password_change,
        )
        self.cancel_password_change_btn.pack(fill="x", padx=28, pady=(0, 16))
        self.new_password_entry.focus_set()

    def _handle_first_login_password_update(self) -> None:
        """Validate and persist mandatory first-login password replacement."""
        if self.first_login_session is None:
            return
        new_pw = self.new_password_entry.get()
        confirm_pw = self.confirm_password_entry.get()
        try:
            updated_session = complete_first_login_password_change(
                self.first_login_session,
                new_pw,
                confirm_pw,
            )
        except Exception as exc:
            self.first_login_status_label.configure(
                text=str(exc),
                text_color=("#cc0000", "#ff6b6b"),
            )
            return

        self.first_login_status_label.configure(
            text="Password updated successfully. Opening workspace...",
            text_color=("#008000", "#51cf66"),
        )
        self.update_idletasks()
        self._complete_authenticated_transition(updated_session)

    def _cancel_first_login_password_change(self) -> None:
        """Sign out of temporary pending session cleanly and return to Sign In view."""
        if self.first_login_session is not None:
            try:
                logout_user(self.first_login_session, create_backup_on_logout=False)
            except Exception:
                SessionManager.clear_session()
        self.authenticated_session = None
        self._render_sign_in_card()

    def _complete_authenticated_transition(self, session: UserSession) -> None:
        """Finalize login window completion cleanly and hand verified session to MainWindow."""
        self.authenticated_session = session
        if self.on_login_success:
            try:
                self.on_login_success(session)
            except Exception:
                pass
        try:
            self.withdraw()
            self.update_idletasks()
        except Exception:
            pass
        self.destroy()

    def _toggle_password_visibility(self) -> None:
        """Toggle password field masking."""
        if self.show_password_var.get():
            self.password_entry.configure(show="")
        else:
            self.password_entry.configure(show="*")

    def _handle_login(self) -> None:
        """Process authentication request."""
        username = self.username_entry.get().strip()
        password = self.password_entry.get()

        if not username:
            self._set_status_message("Please enter your username.", is_error=True)
            self.username_entry.focus_set()
            return

        if not password:
            self._set_status_message("Please enter your password.", is_error=True)
            self.password_entry.focus_set()
            return

        self.login_button.configure(state="disabled", text="Verifying...")
        self.update_idletasks()

        success, session, message = authenticate_user(username, password)

        self.login_button.configure(state="normal", text="Sign In")

        if not success or session is None:
            self._set_status_message(message, is_error=True)
            self.password_entry.delete(0, "end")
            self.password_entry.focus_set()
            return

        # Mandatory first-login / reset password replacement before workspace access
        if getattr(session, "must_change_password", False):
            SessionManager.set_current_session(session)
            self._render_first_login_password_card(session)
            return

        self._set_status_message("Authentication successful. Opening application...", is_error=False)
        self.update_idletasks()
        self._complete_authenticated_transition(session)

    def _set_status_message(self, message: str, is_error: bool = True) -> None:
        """Display feedback message."""
        color = ("#cc0000", "#ff6b6b") if is_error else ("#008000", "#51cf66")
        self.status_label.configure(text=message, text_color=color)

    def destroy(self) -> None:
        """Safely cancel any pending after callbacks, stop mainloop, and destroy root window."""
        if getattr(self, "_is_destroyed", False):
            return
        self._is_destroyed = True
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
