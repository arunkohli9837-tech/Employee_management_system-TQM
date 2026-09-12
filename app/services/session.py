"""
Authentication Session Management for Employee Management System.

Maintains identity and authorization credentials for active user sessions.
Security Guarantees:
- Passwords and password hashes are never stored in the session.
- Immutable UserSession dataclass prevents accidental tampering.
- Centralized session state with explicit clearing on logout.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class UserSession:
    """Immutable user session token holding current authentication state."""
    user_id: int
    username: str
    role: str
    employee_id: Optional[int] = None
    is_authenticated: bool = True
    login_time: str = ""
    must_change_password: bool = False

    def __post_init__(self):
        if not self.login_time:
            object.__setattr__(self, "login_time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


class SessionManager:
    """Centralized in-memory session manager for local desktop runtime."""

    _current_session: Optional[UserSession] = None

    @classmethod
    def get_current_session(cls) -> Optional[UserSession]:
        """Return the active UserSession or None if not authenticated."""
        return cls._current_session

    @classmethod
    def set_current_session(cls, session: UserSession) -> None:
        """Set the active user session upon successful authentication."""
        if not isinstance(session, UserSession):
            raise TypeError("Session must be an instance of UserSession.")
        cls._current_session = session

    @classmethod
    def clear_session(cls) -> None:
        """Clear active user session on logout or timeout."""
        cls._current_session = None

    @classmethod
    def is_authenticated(cls) -> bool:
        """Check if an active, authenticated session is established."""
        return cls._current_session is not None and cls._current_session.is_authenticated

    @classmethod
    def get_role(cls) -> Optional[str]:
        """Return the role of the active user, or None."""
        return cls._current_session.role if cls._current_session else None

    @classmethod
    def get_user_id(cls) -> Optional[int]:
        """Return the active user_id, or None."""
        return cls._current_session.user_id if cls._current_session else None

    @classmethod
    def get_employee_id(cls) -> Optional[int]:
        """Return the active employee_id linked to the user, or None."""
        return cls._current_session.employee_id if cls._current_session else None
