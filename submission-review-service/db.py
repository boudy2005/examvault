"""Database helpers and schema initialization for submission-review-service."""

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Iterator, Mapping, Optional

import psycopg2
import psycopg2.extras

import config

logger = logging.getLogger(__name__)

CREATE_SUBMISSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS submissions (
    id SERIAL PRIMARY KEY,
    course_code TEXT NOT NULL,
    semester TEXT NOT NULL,
    exam_type TEXT NOT NULL,
    display_title TEXT NOT NULL,
    object_key TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'Pending',
    reviewer_note TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_REVIEW_REQUESTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS review_requests (
    id SERIAL PRIMARY KEY,
    submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Resolved')),
    resolution_note TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP NULL
);

CREATE INDEX IF NOT EXISTS idx_review_requests_submission
    ON review_requests(submission_id);
"""

_schema_lock = threading.Lock()
_schema_initialized = False


@contextmanager
def get_connection() -> Iterator[psycopg2.extensions.connection]:
    """Yield a PostgreSQL connection with RealDictCursor and explicit transaction control.

    Callers are responsible for calling ``conn.commit()`` when persisting writes.
    Exceptions automatically trigger ``conn.rollback()``, and the connection is always closed.
    """
    settings = config.settings
    conn = psycopg2.connect(
        host=settings.review_db_host,
        port=settings.review_db_port,
        dbname=settings.review_db_name,
        user=settings.review_db_user,
        password=settings.review_db_password,
        cursor_factory=psycopg2.extras.RealDictCursor,
        connect_timeout=5,
    )
    try:
        yield conn
    except Exception:
        if not conn.closed:
            conn.rollback()
        raise
    finally:
        if not conn.closed:
            conn.close()


def _create_submissions_table() -> None:
    """Execute DDL to create the ``submissions`` and ``review_requests`` tables if absent."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(CREATE_SUBMISSIONS_TABLE_SQL)
            cur.execute(CREATE_REVIEW_REQUESTS_TABLE_SQL)
        conn.commit()


def init_db(max_attempts: int = 5, delay_seconds: float = 1.0) -> None:
    """Create the ``submissions`` table if absent, retrying transient DB startup errors."""
    global _schema_initialized

    last_error: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        try:
            _create_submissions_table()
            with _schema_lock:
                _schema_initialized = True
            logger.info("Database schema verified (table: submissions).")
            return
        except psycopg2.OperationalError as exc:
            last_error = exc
            logger.warning(
                "Database initialization attempt %d/%d failed: %s",
                attempt,
                max_attempts,
                exc,
            )
            if attempt < max_attempts:
                time.sleep(delay_seconds)

    if last_error is not None:
        raise last_error


def ensure_schema_ready() -> None:
    """Lazily initialize the schema if startup initialization could not reach the DB."""
    global _schema_initialized

    if _schema_initialized:
        return
    with _schema_lock:
        if _schema_initialized:
            return
        _create_submissions_table()
        _schema_initialized = True


def _format_timestamp(value: Any) -> str:
    """Format a database timestamp as an ISO-8601 UTC string."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def serialize_submission(row: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a database submission row into the public Submission JSON payload."""
    return {
        "id": int(row["id"]),
        "course_code": str(row["course_code"]),
        "semester": str(row["semester"]),
        "exam_type": str(row["exam_type"]),
        "display_title": str(row["display_title"]),
        "object_key": str(row["object_key"]),
        "current_version": int(row["current_version"]),
        "status": str(row["status"]),
        "reviewer_note": str(row["reviewer_note"]) if row["reviewer_note"] is not None else "",
        "created_at": _format_timestamp(row["created_at"]),
        "updated_at": _format_timestamp(row["updated_at"]),
    }


def serialize_review_request(row: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a database review_requests row into a JSON-serializable payload."""
    payload: dict[str, Any] = {
        "id": int(row["id"]),
        "submission_id": int(row["submission_id"]),
        "message": str(row["message"]),
        "requested_by": str(row["requested_by"]),
        "status": str(row["status"]),
        "resolution_note": str(row["resolution_note"]) if row["resolution_note"] is not None else "",
        "created_at": _format_timestamp(row["created_at"]),
        "resolved_at": _format_timestamp(row["resolved_at"]) if row["resolved_at"] is not None else None,
    }
    for extra_key in ("course_code", "semester", "exam_type", "display_title", "submission_status"):
        if extra_key in row and row[extra_key] is not None:
            payload[extra_key] = str(row[extra_key])
    return payload
