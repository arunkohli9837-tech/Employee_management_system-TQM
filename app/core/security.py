"""
Cryptographic Security Primitives for Employee Management System.

Adheres to Q01 Reliability & Security requirements:
- PBKDF2-HMAC-SHA256 password hashing with cryptographically secure random salt
- Versioned format: pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>
- Constant-time hash verification via hmac.compare_digest
- Password complexity validation
- Username format validation
"""

import hashlib
import hmac
import os
import re
from typing import Optional, Tuple

from app.core import config


class SecurityError(Exception):
    """Base exception for security-related validation and access errors."""
    pass


class PasswordComplexityError(SecurityError):
    """Raised when a password fails complexity requirements."""
    pass


class InvalidHashFormatError(SecurityError):
    """Raised when a stored password hash string is malformed."""
    pass


def hash_password(password: str, iterations: Optional[int] = None) -> str:
    """
    Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt.

    Args:
        password: Plaintext password string.
        iterations: Number of PBKDF2 iterations. Defaults to config.PBKDF2_ITERATIONS.

    Returns:
        Formatted string: pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>
    """
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")

    iter_count = iterations if iterations is not None else config.PBKDF2_ITERATIONS
    salt = os.urandom(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iter_count)

    salt_hex = salt.hex()
    hash_hex = derived.hex()

    return f"pbkdf2_sha256${iter_count}${salt_hex}${hash_hex}"


def verify_password(password: str, stored_hash: str) -> bool:
    """
    Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash string.
    Uses constant-time comparison to prevent timing side-channel attacks.

    Args:
        password: Candidate plaintext password.
        stored_hash: Stored formatted hash string.

    Returns:
        bool: True if password matches, False otherwise.
    """
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False

    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False

    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_hash = parts[3]
    except (ValueError, TypeError):
        return False

    if iterations < 1000 or len(salt) < 8 or not expected_hash:
        return False

    try:
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        candidate_hex = derived.hex()
        return hmac.compare_digest(candidate_hex, expected_hash)
    except Exception:
        return False


def needs_rehash(stored_hash: str, target_iterations: Optional[int] = None) -> bool:
    """
    Check if a stored password hash was computed with fewer iterations than the target work factor.

    Used to seamlessly upgrade older password hashes (e.g., 100,000 iterations)
    to the current OWASP recommendation (600,000 iterations) upon successful login.

    Args:
        stored_hash: Stored formatted hash string.
        target_iterations: Minimum required iterations. Defaults to config.PBKDF2_ITERATIONS.

    Returns:
        bool: True if the hash should be regenerated, False otherwise.
    """
    if not isinstance(stored_hash, str):
        return True

    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return True

    try:
        iterations = int(parts[1])
    except (ValueError, TypeError):
        return True

    target = target_iterations if target_iterations is not None else config.PBKDF2_ITERATIONS
    return iterations < target


def validate_password_complexity(password: str) -> Tuple[bool, Optional[str]]:
    """
    Enforce password complexity standards:
    - Minimum length (config.PASSWORD_MIN_LENGTH, default 8)
    - At least one uppercase letter [A-Z]
    - At least one lowercase letter [a-z]
    - At least one digit [0-9]
    - At least one special character [!@#$%^&*(),.?":{}|<>-]

    Returns:
        Tuple[bool, Optional[str]]: (is_valid, failure_reason)
    """
    if not isinstance(password, str) or len(password) < config.PASSWORD_MIN_LENGTH:
        return (False, f"Password must be at least {config.PASSWORD_MIN_LENGTH} characters long.")

    if not re.search(r"[A-Z]", password):
        return (False, "Password must contain at least one uppercase letter (A-Z).")

    if not re.search(r"[a-z]", password):
        return (False, "Password must contain at least one lowercase letter (a-z).")

    if not re.search(r"\d", password):
        return (False, "Password must contain at least one digit (0-9).")

    if not re.search(r"[!@#$%^&*(),.?\":{}|<>\-_=+\[\]\\;'/`~]", password):
        return (False, "Password must contain at least one special character.")

    return (True, None)


def validate_username_format(username: str) -> Tuple[bool, Optional[str]]:
    """
    Validate username format:
    - Length between 3 and 30 characters
    - Must start with an alphanumeric character
    - May contain letters, digits, underscores, and hyphens

    Returns:
        Tuple[bool, Optional[str]]: (is_valid, failure_reason)
    """
    if not isinstance(username, str):
        return (False, "Username must be a valid text string.")

    cleaned = username.strip()
    if len(cleaned) < 3 or len(cleaned) > 30:
        return (False, "Username must be between 3 and 30 characters in length.")

    if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9_\-\.]*$", cleaned):
        return (
            False,
            "Username must start with a letter or digit and contain only letters, numbers, underscores, dots, or hyphens."
        )

    return (True, None)
