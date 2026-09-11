"""
Initial Administrator Account Provisioning Utility.

BBAT104 - Fundamentals of Total Quality Management
Session: 2026-27 | Quality Goal: Q01 - Improve Reliability

Allows provisioning the initial Admin account ONLY when zero user accounts exist.
Security Policy:
    Plaintext password CLI arguments are disabled to prevent exposure in
    process tables (e.g. ps, Task Manager) and shell history files.
    All password inputs are strictly collected via masked getpass prompts.

Usage:
    Interactive (prompts for username and password):
        python bootstrap_admin.py

    Pre-supplying username (prompts for password via getpass):
        python bootstrap_admin.py --username admin
"""

import argparse
import getpass
import sys
from typing import List, Optional

from app.core.security import validate_username_format
from app.database import init_database
from app.services.auth_service import bootstrap_first_admin, has_any_users


def build_parser() -> argparse.ArgumentParser:
    """Construct command-line argument parser without password flags."""
    parser = argparse.ArgumentParser(
        description="Bootstrap the initial Admin user account for Employee Management System."
    )
    parser.add_argument(
        "--username",
        help="Admin username (optional; if omitted, you will be prompted interactively).",
    )
    return parser


def run_interactive(initial_username: Optional[str] = None) -> int:
    """
    Prompt student interactively for Admin credentials using masked getpass.

    Guarantees:
    - Passwords are typed with getpass (never visible on screen).
    - Confirmation prompt prevents typos.
    - Plaintext passwords and hashes are never printed or logged.
    """
    print("=" * 65)
    print("  EMPLOYEE MANAGEMENT SYSTEM — INITIAL ADMIN PROVISIONING")
    print("  Subject: BBAT104 (2026-27) | Goal: Q01 - Improve Reliability")
    print("=" * 65)

    if has_any_users():
        print("\n[Security Notice] User accounts already exist in the database.")
        print("Initial Admin bootstrap is only permitted for fresh installations.")
        return 1

    print("\nPlease choose credentials for the primary System Administrator.")
    print("Requirements:")
    print("  - Username: 3-30 characters (letters, numbers, underscore, hyphen)")
    print("  - Password: At least 8 characters, uppercase, lowercase, number, special char\n")

    if initial_username:
        username = initial_username.strip()
        print(f"Admin username: {username}")
    else:
        username = input("Enter Admin username: ").strip()

    if not username:
        print("\nError: Username cannot be empty.", file=sys.stderr)
        return 1

    valid_user, user_err = validate_username_format(username)
    if not valid_user:
        print(f"\nError: {user_err}", file=sys.stderr)
        return 1

    password = getpass.getpass("Enter Admin password: ")
    if not password:
        print("\nError: Password cannot be empty.", file=sys.stderr)
        return 1

    confirm = getpass.getpass("Confirm Admin password: ")
    if password != confirm:
        print("\nError: Passwords do not match. Bootstrap aborted.", file=sys.stderr)
        return 1

    success, message = bootstrap_first_admin(username, password)
    if success:
        print(f"\n[Success] {message}")
        print("You may now launch the desktop application and sign in:\n  python main.py\n")
        return 0
    else:
        print(f"\n[Failed] {message}\n", file=sys.stderr)
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    init_database()

    return run_interactive(initial_username=args.username)


if __name__ == "__main__":
    sys.exit(main())
