"""
Database package for Employee Management System.

Provides SQLite3 connection handling, transaction management,
and schema initialization adhering to Q01 Reliability goals.

Note: Importing this package does NOT create database files or execute queries automatically.
Database initialization must be explicitly invoked via init_database().
"""

from app.database.connection import (
    DatabaseConnectionError,
    DatabaseError,
    DataIntegrityError,
    SchemaError,
    TransactionError,
    close_connection,
    get_connection,
    transaction,
)
from app.database.schema import (
    CORE_TABLES,
    TABLE_DEPARTMENTS,
    TABLE_DESIGNATIONS,
    TABLE_EMPLOYEES,
    TABLE_SCHEMA_VERSION,
    TABLE_USERS,
    get_schema_version,
    init_database,
    verify_tables_exist,
)

__all__ = [
    "get_connection",
    "close_connection",
    "transaction",
    "init_database",
    "get_schema_version",
    "verify_tables_exist",
    "CORE_TABLES",
    "TABLE_DEPARTMENTS",
    "TABLE_DESIGNATIONS",
    "TABLE_EMPLOYEES",
    "TABLE_SCHEMA_VERSION",
    "TABLE_USERS",
    "DatabaseError",
    "DatabaseConnectionError",
    "DataIntegrityError",
    "SchemaError",
    "TransactionError",
]
