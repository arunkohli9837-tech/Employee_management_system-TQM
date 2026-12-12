"""
Centralized Safe Error Classification, Sanitization & Local Fallback Logger.

Supports Q01 Reliability & Audit Logging:
- Redacts passwords, PBKDF2 hashes, and credential secrets before logging
- Classifies validation, RBAC, database, backup/restore, I/O, and system failures accurately
- Writes bounded rotating fallback log entries when SQLite is unavailable
- Uses thread-local re-entrancy protection to prevent infinite logging loops
"""

from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple, Union

from app.core import config

_LOG_LOCK = threading.Lock()
_REENTRANCY = threading.local()

_HASH_PATTERN = re.compile(r"pbkdf2_sha256\$\d+\$[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+")
_SECRET_KV_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|new_password|initial_password|secret|token)\b\s*([:=])\s*([^\s,;]+)"
)


def sanitize_log_text(text: Optional[str], max_length: int = 1200) -> str:
    """Redact credentials/hashes and clamp diagnostic text to safe bounded length."""
    if not text:
        return ""
    cleaned = _HASH_PATTERN.sub("[REDACTED_HASH]", str(text))
    cleaned = _SECRET_KV_PATTERN.sub(r"\1\2[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.splitlines()).strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 3] + "..."
    return cleaned


def resolve_fallback_log_path(
    db_path: Optional[Union[str, Path]] = None,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> Path:
    """
    Resolve the local fallback diagnostic log file cleanly.
    Isolated test databases automatically receive their own companion logs/ folder
    instead of polluting the user's workspace data/logs directory.
    """
    if fallback_log_path is not None:
        return Path(fallback_log_path)
    if db_path is not None and str(db_path) != ":memory:":
        return Path(db_path).resolve().parent / "logs" / "ems_fallback_errors.log"
    return config.DATA_DIR / "logs" / "ems_fallback_errors.log"


def classify_error(
    exc: Exception,
    default_severity: str = "ERROR",
    default_category: str = "SYSTEM",
) -> Tuple[str, str, str]:
    """
    Classify an exception into (outcome, severity, error_category).
    Distinguishes user-input/business validation warnings cleanly from system failures.
    """
    exc_name = type(exc).__name__.lower()
    if "permissiondenied" in exc_name or "securityerror" in exc_name:
        return ("DENIED", "WARNING", "RBAC")
    if isinstance(exc, ValueError) or "validationerror" in exc_name:
        return ("FAILURE", "WARNING", "VALIDATION")
    if "backup" in exc_name or "restore" in exc_name:
        return ("FAILURE", "ERROR", "BACKUP_RESTORE")
    if "sqlite" in exc_name or "database" in exc_name or "schema" in exc_name or "integrity" in exc_name:
        return ("FAILURE", "ERROR", "DATABASE")
    if isinstance(exc, OSError):
        return ("FAILURE", "ERROR", "FILE_IO")
    sev = default_severity if default_severity in ("INFO", "WARNING", "ERROR", "CRITICAL") else "ERROR"
    return ("FAILURE", sev, default_category)


def write_fallback_diagnostic_entry(
    *,
    username: str,
    actor_role: Optional[str],
    module: str,
    action: str,
    entity_type: str,
    record_id: Optional[str],
    outcome: str,
    severity: str,
    error_category: Optional[str],
    details: Optional[str],
    actor_user_id: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
    fallback_log_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Append one bounded JSON diagnostic record to the local rotating fallback log file.
    Protected by thread-local re-entrancy guard and short lock; never raises.
    """
    if getattr(_REENTRANCY, "writing_fallback", False):
        return False

    _REENTRANCY.writing_fallback = True
    try:
        log_file = resolve_fallback_log_path(db_path=db_path, fallback_log_path=fallback_log_path)
        log_file.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "actor_user_id": actor_user_id,
            "username": sanitize_log_text(username or "SYSTEM", max_length=80) or "SYSTEM",
            "actor_role": sanitize_log_text(actor_role, max_length=40) if actor_role else None,
            "module": module or "System",
            "action": action or "SYSTEM_EVENT",
            "entity_type": entity_type or "SYSTEM",
            "record_id": sanitize_log_text(record_id, max_length=120) if record_id is not None else None,
            "outcome": outcome if outcome in ("SUCCESS", "FAILURE", "DENIED") else "FAILURE",
            "severity": severity if severity in ("INFO", "WARNING", "ERROR", "CRITICAL") else "ERROR",
            "error_category": error_category,
            "event_source": "FALLBACK_LOG",
            "details": sanitize_log_text(details),
        }
        line = json.dumps(payload, ensure_ascii=False)

        with _LOG_LOCK:
            handler = RotatingFileHandler(
                str(log_file),
                maxBytes=512 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            try:
                handler.setFormatter(logging.Formatter("%(message)s"))
                record = logging.LogRecord(
                    name="ems.fallback",
                    level=logging.ERROR,
                    pathname=__file__,
                    lineno=0,
                    msg=line,
                    args=(),
                    exc_info=None,
                )
                handler.emit(record)
                handler.flush()
            finally:
                handler.close()
        return True
    except Exception:
        return False
    finally:
        _REENTRANCY.writing_fallback = False


def read_fallback_diagnostic_entries(
    *,
    db_path: Optional[Union[str, Path]] = None,
    fallback_log_path: Optional[Union[str, Path]] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Read local fallback diagnostic log entries in reverse chronological order cleanly."""
    log_file = resolve_fallback_log_path(db_path=db_path, fallback_log_path=fallback_log_path)
    if not log_file.is_file():
        return []

    entries: List[Dict[str, Any]] = []
    try:
        with _LOG_LOCK:
            lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, raw in enumerate(reversed(lines), start=1):
            raw_clean = raw.strip()
            if not raw_clean:
                continue
            try:
                data = json.loads(raw_clean)
            except Exception:
                continue
            entries.append(
                {
                    "id": f"FB-{idx}",
                    "actor_user_id": data.get("actor_user_id"),
                    "username": data.get("username") or "SYSTEM",
                    "actor_role": data.get("actor_role") or "N/A",
                    "module": data.get("module") or "System",
                    "action": data.get("action") or "FALLBACK_EVENT",
                    "entity_type": data.get("entity_type") or "SYSTEM",
                    "record_id": data.get("record_id"),
                    "details": data.get("details") or "",
                    "outcome": data.get("outcome") or "FAILURE",
                    "severity": data.get("severity") or "ERROR",
                    "error_category": data.get("error_category"),
                    "event_source": "FALLBACK_LOG",
                    "timestamp": data.get("timestamp") or "",
                }
            )
            if len(entries) >= limit:
                break
        return entries
    except Exception:
        return []
