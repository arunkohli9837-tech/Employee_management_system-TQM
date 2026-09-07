"""
Database Connection and Transaction Management for Employee Management System.

Adheres to Q01 Reliability requirements:
- Mandatory foreign key enforcement (PRAGMA foreign_keys = ON)
- Strict transaction lifecycle management (atomic commit / automatic rollback)
- Safe connection closure and resource cleanup
- Diagnostic exception hierarchy
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional, Union

from app.core import config


class DatabaseError(Exception):
    """Base exception for all database-related operations."""
    pass


class DatabaseConnectionError(DatabaseError):
    """Raised when establishing or configuring a database connection fails."""
    pass


class DataIntegrityError(DatabaseError):
    """Raised when database integrity constraints (FK, unique, check) are violated."""
    pass


class SchemaError(DatabaseError):
    """Raised when schema validation or migration fails."""
    pass


class TransactionError(DatabaseError):
    """Raised when a transaction fails to commit or roll back."""
    pass


def get_connection(
    db_path: Optional[Union[str, Path]] = None,
    timeout: Optional[float] = None,
) -> sqlite3.Connection:
    """
    Establish a connection to the SQLite database with strict reliability settings.

    Reliability Guarantees:
    1. Foreign keys are explicitly enabled on every connection (PRAGMA foreign_keys = ON).
    2. Connection timeout is applied to prevent indefinite lock waits.
    3. Row factory is configured to sqlite3.Row for field-name accessibility.
    4. Target directory is verified/created automatically for file-based paths.

    Args:
        db_path: Path to database file, or ':memory:'. Defaults to config.DEFAULT_DB_PATH.
        timeout: Lock acquisition timeout in seconds. Defaults to config.DB_TIMEOUT_SECONDS.

    Returns:
        sqlite3.Connection configured with foreign keys enabled.

    Raises:
        DatabaseConnectionError: If connection cannot be established or foreign keys fail to enable.
    """
    target_path = db_path if db_path is not None else config.DEFAULT_DB_PATH
    timeout_val = timeout if timeout is not None else config.DB_TIMEOUT_SECONDS

    if isinstance(target_path, (str, Path)) and str(target_path) != ":memory:":
        target_path_obj = Path(target_path).resolve()
        try:
            target_path_obj.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise DatabaseConnectionError(
                f"Failed to create database directory '{target_path_obj.parent}': {e}"
            ) from e
        db_str = str(target_path_obj)
    else:
        db_str = str(target_path)

    try:
        conn = sqlite3.connect(db_str, timeout=timeout_val)
        conn.row_factory = sqlite3.Row

        # Q01 Reliability: Enable and verify foreign key constraints
        cursor = conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON;")
        cursor.execute("PRAGMA foreign_keys;")
        fk_status = cursor.fetchone()

        if fk_status is None or fk_status[0] != 1:
            conn.close()
            raise DatabaseConnectionError(
                "Failed to enable SQLite foreign key constraints (PRAGMA foreign_keys returned 0)."
            )

        # Set a generous busy timeout in SQLite engine as well
        cursor.execute(f"PRAGMA busy_timeout = {int(timeout_val * 1000)};")
        cursor.close()

        return conn

    except sqlite3.Error as exc:
        raise DatabaseConnectionError(
            f"SQLite connection error for target '{db_str}': {exc}"
        ) from exc


def close_connection(conn: Optional[sqlite3.Connection]) -> None:
    """
    Safely close a database connection, suppressing errors if already closed.

    Args:
        conn: The sqlite3.Connection to close, or None.
    """
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:
            pass


@contextmanager
def transaction(
    conn: Optional[sqlite3.Connection] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> Generator[sqlite3.Connection, None, None]:
    """
    Context manager for atomic database transactions.

    Guarantees:
    - Commits the transaction if the block completes without exception.
    - Rolls back the transaction on any exception before re-raising.
    - Closes connection on exit if connection was created by this context manager.
    - Re-raises exceptions with original context without silent suppression.

    Args:
        conn: Optional existing connection. If None, a new connection is opened and closed automatically.
        db_path: Optional target database path (used only if conn is None).

    Yields:
        sqlite3.Connection ready for executing parameterized queries.
    """
    owns_connection = False
    active_conn = conn

    if active_conn is None:
        active_conn = get_connection(db_path)
        owns_connection = True

    try:
        # Ensure foreign keys remain enforced in this transaction context
        active_conn.execute("PRAGMA foreign_keys = ON;")
        yield active_conn
        active_conn.commit()

    except Exception as exc:
        try:
            active_conn.rollback()
        except sqlite3.Error as rb_err:
            raise TransactionError(
                f"Transaction rollback failed after initial error ({exc}): {rb_err}"
            ) from exc
        raise

    finally:
        if owns_connection:
            close_connection(active_conn)

