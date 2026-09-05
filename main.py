"""
Employee Management System - Application Entry Point

Phase 1, 2 & 3: Foundation, Database & Secure Authentication Setup
Subject: BBAT104 – Fundamentals of Total Quality Management
Session: 2026–27 | Goal: Q01 – Improve Reliability
"""

import sys
import traceback


def check_python_version() -> None:
    """Ensure runtime meets the minimum Python 3.8+ requirement."""
    if sys.version_info < (3, 8):
        sys.stderr.write(
            f"Error: Python 3.8 or higher is required.\n"
            f"Detected runtime: Python {sys.version_info.major}.{sys.version_info.minor}\n"
        )
        sys.exit(1)


def main() -> None:
    """Initialize database schema and start application authentication flow."""
    check_python_version()

    try:
        import customtkinter as ctk  # noqa: F401
    except ImportError as e:
        sys.stderr.write(
            "\n[Startup Error] Missing Required Dependency:\n"
            f"  {e}\n\n"
            "Please ensure virtual environment dependencies are installed:\n"
            "  pip install -r requirements.txt\n\n"
        )
        sys.exit(1)

    # Controlled Database Initialization and Schema Migration
    try:
        from app.database import init_database
        init_database()
    except Exception as exc:
        try:
            from app.services.audit_service import report_application_error

            report_application_error(
                None,
                module="Startup / Database",
                action="STARTUP_DB_FAILED",
                exc=exc,
                entity_type="SYSTEM",
                record_id="INIT_DB",
                severity="CRITICAL",
                error_category="DATABASE",
            )
        except Exception:
            pass
        sys.stderr.write(
            f"\n[Startup Warning] Database initialization encountered an error:\n  {exc}\n"
        )

    try:
        from typing import Optional
        from app.services.session import SessionManager, UserSession
        from app.ui.login_window import LoginWindow
        from app.ui.main_window import MainWindow

        # Application Lifecycle Loop (Login -> Main -> Sign Out -> Login)
        current_session: Optional[UserSession] = None

        while True:
            if current_session is None:
                SessionManager.clear_session()
                login_win = LoginWindow()
                login_win.mainloop()
                current_session = login_win.authenticated_session

                if current_session is None:
                    break
            else:
                SessionManager.set_current_session(current_session)
                main_win = MainWindow(session=current_session)
                main_win.mainloop()

                if main_win.logout_requested:
                    current_session = None
                    SessionManager.clear_session()
                else:
                    break

    except KeyboardInterrupt:
        print("\nApplication terminated by user.")
        sys.exit(0)
    except Exception as exc:
        try:
            from app.services.audit_service import report_application_error

            report_application_error(
                None,
                module="Application Lifecycle",
                action="STARTUP_CRASH",
                exc=exc,
                entity_type="SYSTEM",
                record_id="MAIN_LOOP",
                severity="CRITICAL",
                error_category="SYSTEM",
            )
        except Exception:
            pass
        sys.stderr.write(
            "\n[Startup Error] An unexpected error occurred while running the application:\n"
            f"  {type(exc).__name__}: {exc}\n\n"
        )
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
