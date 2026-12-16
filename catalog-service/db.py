"""PostgreSQL connection management, schema setup, and row serialization."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any

import psycopg2
import psycopg2.extras

from config import settings

logger = logging.getLogger("catalog-service.db")

CREATE_VERIFIED_EXAMS_SQL = """
CREATE TABLE IF NOT EXISTS verified_exams (
    submission_id INTEGER PRIMARY KEY,
    course_code TEXT NOT NULL,
    semester TEXT NOT NULL,
    exam_type TEXT NOT NULL,
    display_title TEXT NOT NULL,
    object_key TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    reviewer_note TEXT DEFAULT '',
    published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

_schema_lock = threading.Lock()
_schema_initialized = False


@contextmanager
def get_connection(connect_timeout: int = 5) -> Iterator[psycopg2.extensions.connection]:
    """Open a RealDictCursor PostgreSQL connection and guarantee cleanup."""
    conn = psycopg2.connect(
        host=settings.catalog_db_host,
        port=settings.catalog_db_port,
        dbname=settings.catalog_db_name,
        user=settings.catalog_db_user,
        password=settings.catalog_db_password,
        cursor_factory=psycopg2.extras.RealDictCursor,
        connect_timeout=connect_timeout,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        if not conn.closed:
            conn.rollback()
        raise
    finally:
        if not conn.closed:
            conn.close()


@contextmanager
def get_cursor(connect_timeout: int = 5) -> Iterator[psycopg2.extras.RealDictCursor]:
    """Yield a RealDictCursor within a managed PostgreSQL transaction."""
    with get_connection(connect_timeout=connect_timeout) as conn:
        with conn.cursor() as cur:
            yield cur


def _create_verified_exams_table() -> None:
    """Execute DDL to create the ``verified_exams`` table if it does not exist."""
    with get_cursor() as cur:
        cur.execute(CREATE_VERIFIED_EXAMS_SQL)


def init_db(max_attempts: int = 5, delay_seconds: float = 1.0) -> None:
    """Create the verified_exams table on startup with brief transient retry."""
    global _schema_initialized

    for attempt in range(1, max_attempts + 1):
        try:
            _create_verified_exams_table()
            with _schema_lock:
                _schema_initialized = True
            logger.info("Initialized catalog_db schema (verified_exams ready).")
            return
        except Exception as exc:
            logger.warning(
                "Database initialization attempt %d/%d failed (%s): %s",
                attempt,
                max_attempts,
                type(exc).__name__,
                exc,
            )
            if attempt >= max_attempts:
                logger.error("Exhausted retries initializing catalog_db schema.")
                raise
            time.sleep(delay_seconds)


def ensure_schema_ready() -> None:
    """Lazily initialize the schema if startup initialization could not reach the DB."""
    global _schema_initialized

    if _schema_initialized:
        return
    with _schema_lock:
        if _schema_initialized:
            return
        _create_verified_exams_table()
        _schema_initialized = True


def _format_timestamp(value: Any) -> str:
    """Format a database timestamp as an ISO-8601 UTC string with trailing Z."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def serialize_verified_exam(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a verified_exams DB row into the VerifiedExam JSON payload."""
    return {
        "submission_id": int(row["submission_id"]),
        "course_code": str(row["course_code"]),
        "semester": str(row["semester"]),
        "exam_type": str(row["exam_type"]),
        "display_title": str(row["display_title"]),
        "object_key": str(row["object_key"]),
        "current_version": int(row["current_version"]),
        "reviewer_note": str(row.get("reviewer_note") or ""),
        "published_at": _format_timestamp(row["published_at"]),
    }
