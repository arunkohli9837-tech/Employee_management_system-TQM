"""
Performance Management Service for Employee Management System.

Implements Module 7:
- Periodic performance evaluation (Technical, Quality, Communication, Punctuality ratings 1-5)
- Overall composite score calculation (equal-weight mean across 4 criteria for new reviews;
  historical migrated 3-criteria reviews retain punctuality_rating = NULL and preserved score)
- Status lifecycle: Draft -> Finalized -> Acknowledged
- Finalized immutability protection
- Role-based authorization (Admin/HR create and finalize; Employee views own only)
- Audit log recording for all reviews
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import sqlite3

from app.database.connection import get_connection, transaction
from app.services.audit_service import log_audit_event
from app.services.rbac import (
    PERM_PERFORMANCE_MANAGE_ALL,
    PERM_PERFORMANCE_VIEW_SELF,
    PermissionDeniedError,
    enforce_employee_record_access,
    enforce_permission,
)
from app.services.session import UserSession


class PerformanceServiceError(Exception):
    """Base exception for performance review failures."""
    pass


class PerformanceValidationError(PerformanceServiceError):
    """Raised on invalid ratings, review periods, or mutation of finalized reviews."""
    pass


def _validate_rating(rating: int, criterion_name: str) -> int:
    """Validate that integer rating is strictly between 1 and 5."""
    try:
        r_val = int(rating)
        if r_val < 1 or r_val > 5:
            raise PerformanceValidationError(f"{criterion_name} rating must be an integer between 1 and 5.")
        return r_val
    except (ValueError, TypeError) as exc:
        raise PerformanceValidationError(f"{criterion_name} rating must be an integer between 1 and 5.") from exc


def create_review(
    actor_session: Optional[UserSession],
    employee_id: int,
    review_period: str,
    technical_rating: int,
    quality_rating: int,
    communication_rating: int,
    feedback: str,
    goals: Optional[str] = None,
    status: str = "Draft",
    db_path: Optional[Union[str, Path]] = None,
    punctuality_rating: Optional[int] = None,
) -> int:
    """Create a new 4-criteria performance review. Requires PERM_PERFORMANCE_MANAGE_ALL."""
    enforce_permission(
        actor_session,
        PERM_PERFORMANCE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Performance",
        record_id=str(employee_id),
    )

    if not isinstance(employee_id, int) or employee_id <= 0:
        raise PerformanceValidationError("Valid employee ID is required.")

    period_clean = review_period.strip() if review_period else ""
    if not period_clean:
        raise PerformanceValidationError("Review period (e.g. '2026-Q1') cannot be blank.")

    r_tech = _validate_rating(technical_rating, "Technical")
    r_qual = _validate_rating(quality_rating, "Quality")
    r_comm = _validate_rating(communication_rating, "Communication")
    if punctuality_rating is None:
        raise PerformanceValidationError("Punctuality rating is required and must be an integer between 1 and 5.")
    r_punct = _validate_rating(punctuality_rating, "Punctuality")

    feedback_clean = feedback.strip() if feedback else ""
    if not feedback_clean:
        raise PerformanceValidationError("Feedback and assessment comments cannot be blank.")

    goals_clean = goals.strip() if goals else None
    overall_score = round((r_tech + r_qual + r_comm + r_punct) / 4.0, 2)

    status_clean = status.strip().title() if status else "Draft"
    if status_clean not in ("Draft", "Finalized"):
        status_clean = "Draft"

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM employees WHERE id = ?;", (employee_id,))
        if not cursor.fetchone():
            raise PerformanceValidationError(f"Employee ID {employee_id} does not exist.")
        cursor.close()
    finally:
        conn.close()

    # Verify reviewer user exists in users table for FK integrity
    rev_user_id = actor_session.user_id if actor_session else None
    if rev_user_id is not None:
        conn = get_connection(db_path=db_path)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE id = ?;", (rev_user_id,))
            if not cursor.fetchone():
                rev_user_id = None
            cursor.close()
        finally:
            conn.close()

    try:
        with transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO performance_reviews (
                    employee_id, reviewer_id, review_period, technical_rating,
                    quality_rating, communication_rating, punctuality_rating,
                    overall_score, feedback, goals, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    employee_id,
                    rev_user_id,
                    period_clean,
                    r_tech,
                    r_qual,
                    r_comm,
                    r_punct,
                    overall_score,
                    feedback_clean,
                    goals_clean,
                    status_clean,
                ),
            )
            review_id = cursor.lastrowid
            cursor.close()

        log_audit_event(
            actor_session,
            action="CREATE",
            entity_type="PERFORMANCE",
            record_id=review_id,
            details=f"Created review {period_clean} for emp {employee_id}: Score={overall_score:.2f} ({status_clean})",
            outcome="SUCCESS",
            db_path=db_path,
        )
        return review_id
    except sqlite3.IntegrityError as exc:
        err_msg = f"A review for employee {employee_id} for period '{period_clean}' already exists."
        log_audit_event(
            actor_session,
            action="REVIEW_VALIDATION_FAILED",
            entity_type="PERFORMANCE",
            record_id=f"{employee_id}:{period_clean}",
            details=err_msg,
            outcome="FAILURE",
            module="Performance",
            severity="WARNING",
            error_category="VALIDATION",
            db_path=db_path,
        )
        raise PerformanceValidationError(err_msg) from exc


def finalize_review(
    actor_session: Optional[UserSession],
    review_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Finalize a draft review. Once finalized, a review is locked."""
    enforce_permission(
        actor_session,
        PERM_PERFORMANCE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Performance",
        record_id=str(review_id),
    )

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, status, employee_id, review_period FROM performance_reviews WHERE id = ?;", (review_id,))
        review = cursor.fetchone()
        cursor.close()
        if not review:
            raise PerformanceServiceError(f"Review ID {review_id} not found.")
        if review["status"] == "Finalized":
            return True
    finally:
        conn.close()

    with transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE performance_reviews SET status = 'Finalized', updated_at = datetime('now', 'localtime') WHERE id = ?;",
            (review_id,),
        )
        cursor.close()

    log_audit_event(
        actor_session,
        action="FINALIZE",
        entity_type="PERFORMANCE",
        record_id=review_id,
        details=f"Finalized review ID {review_id} for employee {review['employee_id']}",
        outcome="SUCCESS",
        db_path=db_path,
    )
    return True


def update_review(
    actor_session: Optional[UserSession],
    review_id: int,
    technical_rating: int,
    quality_rating: int,
    communication_rating: int,
    punctuality_rating: int,
    feedback: str,
    goals: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> bool:
    """Update a Draft performance review (all 4 criteria). Strictly blocked once Finalized."""
    enforce_permission(
        actor_session,
        PERM_PERFORMANCE_MANAGE_ALL,
        log_denial=True,
        db_path=db_path,
        module="Performance",
        record_id=str(review_id),
    )

    r_tech = _validate_rating(technical_rating, "Technical")
    r_qual = _validate_rating(quality_rating, "Quality")
    r_comm = _validate_rating(communication_rating, "Communication")
    r_punct = _validate_rating(punctuality_rating, "Punctuality")

    feedback_clean = feedback.strip() if feedback else ""
    if not feedback_clean:
        raise PerformanceValidationError("Feedback and assessment comments cannot be blank.")
    goals_clean = goals.strip() if goals and goals.strip() else None
    overall_score = round((r_tech + r_qual + r_comm + r_punct) / 4.0, 2)

    with transaction(db_path=db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, status, employee_id, review_period FROM performance_reviews WHERE id = ?;", (review_id,))
        existing = cur.fetchone()
        if not existing:
            raise PerformanceServiceError(f"Review ID {review_id} not found.")
        if existing["status"] == "Finalized":
            raise PerformanceValidationError(
                f"Review #{review_id} is Finalized and permanently locked against editing."
            )

        cur.execute(
            """
            UPDATE performance_reviews
            SET technical_rating = ?, quality_rating = ?, communication_rating = ?,
                punctuality_rating = ?, overall_score = ?, feedback = ?, goals = ?,
                updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status != 'Finalized';
            """,
            (r_tech, r_qual, r_comm, r_punct, overall_score, feedback_clean, goals_clean, review_id),
        )
        cur.close()

    log_audit_event(
        actor_session,
        action="UPDATE",
        entity_type="PERFORMANCE",
        record_id=review_id,
        details=f"Updated draft review #{review_id} ({existing['review_period']}): Score={overall_score:.2f}",
        outcome="SUCCESS",
        module="Performance",
        db_path=db_path,
    )
    return True


def list_reviews(
    actor_session: Optional[UserSession],
    employee_id: Optional[int] = None,
    review_period: Optional[str] = None,
    status: Optional[str] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """List reviews according to role permissions."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        query = """
            SELECT 
                pr.id, pr.employee_id, e.employee_code, e.full_name,
                d.name AS department_name, des.name AS designation_name,
                pr.reviewer_id, COALESCE(u.username, 'Admin') AS reviewer_name,
                pr.review_period, pr.technical_rating, pr.quality_rating,
                pr.communication_rating, pr.punctuality_rating, pr.overall_score, pr.feedback, pr.goals,
                pr.status, pr.created_at, pr.updated_at
            FROM performance_reviews pr
            JOIN employees e ON pr.employee_id = e.id
            JOIN designations des ON e.designation_id = des.id
            JOIN departments d ON des.department_id = d.id
            LEFT JOIN users u ON pr.reviewer_id = u.id
            WHERE 1=1
        """
        params: List[Any] = []

        if actor_session.role == "Employee":
            if not actor_session.employee_id:
                return []
            query += " AND pr.employee_id = ? AND pr.status = 'Finalized'"
            params.append(actor_session.employee_id)
        elif employee_id is not None:
            query += " AND pr.employee_id = ?"
            params.append(employee_id)

        if review_period and review_period.strip():
            query += " AND pr.review_period = ?"
            params.append(review_period.strip())
        if actor_session.role != "Employee" and status and status.strip() and status.strip().lower() not in ("all", "all statuses"):
            query += " AND pr.status = ?"
            params.append(status.strip().title())

        query += " ORDER BY pr.id DESC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()

        results = []
        for r in rows:
            results.append({
                "id": r["id"],
                "employee_id": r["employee_id"],
                "employee_code": r["employee_code"],
                "full_name": r["full_name"],
                "department_name": r["department_name"],
                "designation_name": r["designation_name"],
                "reviewer_id": r["reviewer_id"],
                "reviewer_name": r["reviewer_name"],
                "review_period": r["review_period"],
                "technical_rating": r["technical_rating"],
                "quality_rating": r["quality_rating"],
                "communication_rating": r["communication_rating"],
                "punctuality_rating": r["punctuality_rating"],
                "overall_score": r["overall_score"],
                "feedback": r["feedback"],
                "goals": r["goals"],
                "status": r["status"],
                "created_at": r["created_at"],
            })
        return results
    finally:
        conn.close()


def get_review(
    actor_session: Optional[UserSession],
    review_id: int,
    db_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Retrieve a single review, enforcing privacy checks."""
    if actor_session is None or not actor_session.is_authenticated:
        raise PermissionDeniedError("Authentication required.")

    conn = get_connection(db_path=db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 
                pr.id, pr.employee_id, e.employee_code, e.full_name,
                d.name AS department_name, des.name AS designation_name,
                pr.reviewer_id, COALESCE(u.username, 'Admin') AS reviewer_name,
                pr.review_period, pr.technical_rating, pr.quality_rating,
                pr.communication_rating, pr.punctuality_rating, pr.overall_score, pr.feedback, pr.goals,
                pr.status, pr.created_at, pr.updated_at
            FROM performance_reviews pr
            JOIN employees e ON pr.employee_id = e.id
            JOIN designations des ON e.designation_id = des.id
            JOIN departments d ON des.department_id = d.id
            LEFT JOIN users u ON pr.reviewer_id = u.id
            WHERE pr.id = ?;
            """,
            (review_id,),
        )
        row = cursor.fetchone()
        cursor.close()
        if not row:
            return None

        enforce_employee_record_access(actor_session, row["employee_id"])
        if actor_session.role == "Employee" and row["status"] != "Finalized":
            log_audit_event(
                actor_session,
                action="PERMISSION_DENIED",
                entity_type="PERFORMANCE",
                record_id=review_id,
                details=f"Blocked Employee '{actor_session.username}' from viewing unfinalized Draft review #{review_id}.",
                outcome="DENIED",
                module="Performance",
                severity="WARNING",
                error_category="RBAC",
                db_path=db_path,
            )
            raise PermissionDeniedError("Draft performance reviews are not visible until Finalized.")

        return {
            "id": row["id"],
            "employee_id": row["employee_id"],
            "employee_code": row["employee_code"],
            "full_name": row["full_name"],
            "department_name": row["department_name"],
            "designation_name": row["designation_name"],
            "reviewer_id": row["reviewer_id"],
            "reviewer_name": row["reviewer_name"],
            "review_period": row["review_period"],
            "technical_rating": row["technical_rating"],
            "quality_rating": row["quality_rating"],
            "communication_rating": row["communication_rating"],
            "punctuality_rating": row["punctuality_rating"],
            "overall_score": row["overall_score"],
            "feedback": row["feedback"],
            "goals": row["goals"],
            "status": row["status"],
            "created_at": row["created_at"],
        }
    finally:
        conn.close()
