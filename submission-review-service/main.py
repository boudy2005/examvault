"""FastAPI application for exam submissions, reviewer moderation, and catalog sync."""

from contextlib import asynccontextmanager
import hmac
import logging
import re
from typing import Any, AsyncIterator, Iterator, Mapping, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Path, Query, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator
import uvicorn

import config
from config import MAX_FILE_SIZE_BYTES, SERVICE_PORT
from db import (
    ensure_schema_ready,
    get_connection,
    init_db,
    serialize_review_request,
    serialize_submission,
)

logger = logging.getLogger(__name__)

ALLOWED_STATUSES = {"Pending", "Verified", "Rejected"}
_STATUS_BY_LOWER = {status.lower(): status for status in ALLOWED_STATUSES}
ALLOWED_REVIEW_REQUEST_STATUSES = {"Open", "Resolved"}
_REVIEW_REQ_STATUS_BY_LOWER = {s.lower(): s for s in ALLOWED_REVIEW_REQUEST_STATUSES}
_REQUESTED_BY_PATTERN = re.compile(r"^[a-z0-9_-]{2,32}$")
_MAX_OPEN_REQUESTS_PER_CLIENT_PER_SUBMISSION = 5
_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB
_STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB


def sanitize_filename(display_title: str) -> str:
    """Produce a safe ``.pdf`` filename derived from a display title."""
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "", display_title or "")
    cleaned = re.sub(r"\s+", "_", cleaned)
    stem = cleaned.strip("._- ")
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4].strip("._- ")
    if not stem:
        stem = "exam"
    return f"{stem}.pdf"


def _normalize_required_text(value: str, field_name: str, *, uppercase: bool = False) -> str:
    """Strip whitespace from a required field and reject empty values."""
    normalized = value.strip()
    if uppercase:
        normalized = normalized.upper()
    if not normalized:
        raise HTTPException(status_code=400, detail=f"{field_name} must not be empty")
    return normalized


def _read_and_validate_pdf(file: UploadFile) -> tuple[str, bytes]:
    """Validate uploaded PDF extension, maximum 20 MB size, and ``%PDF-`` magic header."""
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files are allowed")

    chunks: list[bytes] = []
    total_size = 0
    while True:
        chunk = file.file.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="File exceeds maximum allowed size of 20 MB",
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data or not data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF file: must be non-empty and start with %PDF-",
        )
    return filename, data


def _extract_error_detail(resp: httpx.Response, fallback: str) -> str:
    """Extract a readable error detail message from a downstream JSON response."""
    try:
        body = resp.json()
        if isinstance(body, dict) and "detail" in body:
            return str(body["detail"])
    except ValueError:
        pass
    return fallback


def _parse_json_dict(resp: httpx.Response, service_name: str) -> dict[str, Any]:
    """Parse a downstream JSON object response or raise HTTP 502 on malformed payloads."""
    try:
        data = resp.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Invalid JSON response from {service_name}",
        ) from exc
    if not isinstance(data, dict):
        raise HTTPException(
            status_code=502,
            detail=f"Unexpected response format from {service_name}",
        )
    return data


def _upload_to_document_service(
    method: str,
    filename: str,
    pdf_bytes: bytes,
    *,
    params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Upload a PDF payload to document-service and return its JSON metadata."""
    settings = config.settings
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.request(
                method,
                f"{settings.document_service_url}/objects",
                params=params,
                files={"file": (filename, pdf_bytes, "application/pdf")},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Document service unavailable: {exc}",
        ) from exc

    if resp.status_code in (400, 413):
        raise HTTPException(
            status_code=resp.status_code,
            detail=_extract_error_detail(resp, "Document rejected by document-service"),
        )
    if resp.status_code >= 400:
        detail = _extract_error_detail(resp, f"HTTP {resp.status_code}")
        raise HTTPException(
            status_code=502,
            detail=f"Document service error: {detail}",
        )

    return _parse_json_dict(resp, "document-service")


def _sync_catalog(row: Mapping[str, Any]) -> None:
    """Synchronize a submission's published state with catalog-service.

    Raises HTTP 502 if catalog-service is unreachable or returns an error status.
    """
    settings = config.settings
    submission_id = int(row["id"])
    headers = {"X-Internal-Token": settings.internal_api_token}
    status = str(row["status"])

    try:
        with httpx.Client(timeout=10.0) as client:
            if status == "Verified":
                payload = {
                    "course_code": row["course_code"],
                    "semester": row["semester"],
                    "exam_type": row["exam_type"],
                    "display_title": row["display_title"],
                    "object_key": row["object_key"],
                    "current_version": int(row["current_version"]),
                    "reviewer_note": str(row["reviewer_note"]) if row["reviewer_note"] is not None else "",
                }
                resp = client.put(
                    f"{settings.catalog_service_url}/internal/exams/{submission_id}",
                    headers=headers,
                    json=payload,
                )
            else:
                resp = client.delete(
                    f"{settings.catalog_service_url}/internal/exams/{submission_id}",
                    headers=headers,
                )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Catalog service unavailable during sync: {exc}",
        ) from exc

    if resp.status_code >= 400:
        detail = _extract_error_detail(resp, f"HTTP {resp.status_code}")
        raise HTTPException(
            status_code=502,
            detail=f"Catalog service sync failed: {detail}",
        )


def _check_http_dependency(url: str) -> str:
    """Ping a downstream HTTP dependency health endpoint with a 3-second timeout."""
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(url)
        if resp.status_code == 200:
            return "ok"
        return f"error: HTTP {resp.status_code}"
    except httpx.HTTPError as exc:
        return f"error: {exc}"


def require_reviewer_passcode(
    x_reviewer_passcode: Optional[str] = Header(default=None, alias="X-Reviewer-Passcode"),
) -> None:
    """Enforce ``X-Reviewer-Passcode`` when ``REVIEWER_PASSCODE`` is configured."""
    expected = config.settings.reviewer_passcode
    if not expected:
        return
    if x_reviewer_passcode is None or not hmac.compare_digest(
        x_reviewer_passcode.encode("utf-8"),
        expected.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing reviewer passcode",
        )


def verify_internal_token(
    x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token"),
) -> None:
    """Fail closed unless X-Internal-Token matches INTERNAL_API_TOKEN."""
    expected = config.settings.internal_api_token
    if (
        not expected
        or not x_internal_token
        or not hmac.compare_digest(
            x_internal_token.encode("utf-8"),
            expected.encode("utf-8"),
        )
    ):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: invalid internal token",
        )


class PasscodeVerifyRequest(BaseModel):
    """Request payload for verifying a reviewer passcode."""

    passcode: str = ""


class ReviewRequestCreate(BaseModel):
    """Internal payload for recording a human review request from an AI/MCP client."""

    model_config = ConfigDict(extra="forbid")

    submission_id: int = Field(ge=1)
    message: str
    requested_by: str

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("message must be at least 10 characters")
        if len(cleaned) > 1000:
            raise ValueError("message must be at most 1000 characters")
        return cleaned

    @field_validator("requested_by")
    @classmethod
    def _validate_requested_by(cls, value: str) -> str:
        cleaned = value.strip()
        if not _REQUESTED_BY_PATTERN.fullmatch(cleaned):
            raise ValueError("requested_by must match ^[a-z0-9_-]{2,32}$")
        return cleaned


class ReviewRequestUpdate(BaseModel):
    """Reviewer payload to resolve or reopen an AI/MCP review request."""

    model_config = ConfigDict(extra="forbid")

    status: str
    resolution_note: str = ""

    @field_validator("status")
    @classmethod
    def _validate_req_status(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in ALLOWED_REVIEW_REQUEST_STATUSES:
            raise ValueError("status must be Open or Resolved")
        return cleaned

    @field_validator("resolution_note")
    @classmethod
    def _validate_resolution_note(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) > 1000:
            raise ValueError("resolution_note must be at most 1000 characters")
        return cleaned


class SubmissionUpdateRequest(BaseModel):
    """Allowed fields for updating a submission; forbids ``object_key`` and unknown fields."""

    model_config = ConfigDict(extra="forbid")

    course_code: Optional[str] = None
    exam_type: Optional[str] = None
    display_title: Optional[str] = None
    reviewer_note: Optional[str] = None
    status: Optional[str] = None

    @field_validator("course_code")
    @classmethod
    def _validate_course_code(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("course_code cannot be null")
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("course_code must not be empty")
        return cleaned

    @field_validator("exam_type", "display_title")
    @classmethod
    def _validate_non_empty_text(cls, value: Optional[str], info: Any) -> str:
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} must not be empty")
        return cleaned

    @field_validator("reviewer_note")
    @classmethod
    def _normalize_reviewer_note(cls, value: Optional[str]) -> str:
        return (value or "").strip()

    @field_validator("status")
    @classmethod
    def _validate_status(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("status cannot be null")
        cleaned = value.strip()
        if cleaned not in ALLOWED_STATUSES:
            allowed = ", ".join(sorted(ALLOWED_STATUSES))
            raise ValueError(f"status must be one of: {allowed}")
        return cleaned


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize database schema on startup without blocking degraded health checks."""
    try:
        init_db()
    except Exception as exc:
        logger.error("Initial database setup failed; will retry on first request: %s", exc)
    yield


app = FastAPI(title="ExamVault Submission & Review Service", lifespan=lifespan)


@app.get("/api/submissions/health")
def health_check() -> JSONResponse:
    """Check review_db, document-service, and catalog-service readiness."""
    settings = config.settings
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        review_db_status = "ok"
    except Exception as exc:
        review_db_status = f"error: {exc}"

    doc_status = _check_http_dependency(f"{settings.document_service_url}/health")
    catalog_status = _check_http_dependency(f"{settings.catalog_service_url}/api/catalog/health")

    all_ok = (
        review_db_status == "ok"
        and doc_status == "ok"
        and catalog_status == "ok"
    )
    payload = {
        "status": "ok" if all_ok else "degraded",
        "service": "submission-review-service",
        "dependencies": {
            "review_db": review_db_status,
            "document_service": doc_status,
            "catalog_service": catalog_status,
        },
    }
    return JSONResponse(status_code=200 if all_ok else 503, content=payload)


@app.get("/api/submissions/auth-status")
def auth_status() -> dict[str, bool]:
    """Report whether the optional reviewer passcode gate is enabled."""
    return {"passcode_required": bool(config.settings.reviewer_passcode)}


@app.post("/api/submissions/verify-passcode")
def verify_passcode(payload: PasscodeVerifyRequest) -> dict[str, bool]:
    """Validate the reviewer passcode when passcode protection is enabled."""
    expected = config.settings.reviewer_passcode
    if not expected:
        return {"authenticated": True, "passcode_required": False}
    if hmac.compare_digest(payload.passcode.encode("utf-8"), expected.encode("utf-8")):
        return {"authenticated": True, "passcode_required": True}
    raise HTTPException(status_code=401, detail="Invalid reviewer passcode")


@app.post("/api/submissions", status_code=201)
def create_submission(
    course_code: str = Form(...),
    semester: str = Form(...),
    exam_type: str = Form(...),
    display_title: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload a new PDF exam submission and store it in Pending review status."""
    norm_course_code = _normalize_required_text(course_code, "course_code", uppercase=True)
    norm_semester = _normalize_required_text(semester, "semester")
    norm_exam_type = _normalize_required_text(exam_type, "exam_type")
    norm_display_title = _normalize_required_text(display_title, "display_title")

    filename, pdf_bytes = _read_and_validate_pdf(file)
    ensure_schema_ready()

    doc_data = _upload_to_document_service("POST", filename, pdf_bytes)
    if "object_key" not in doc_data:
        raise HTTPException(status_code=502, detail="Missing object_key from document-service")
    object_key = str(doc_data["object_key"])
    version = int(doc_data.get("version", 1))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO submissions (
                    course_code,
                    semester,
                    exam_type,
                    display_title,
                    object_key,
                    current_version,
                    status,
                    reviewer_note
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'Pending', '')
                RETURNING *
                """,
                (
                    norm_course_code,
                    norm_semester,
                    norm_exam_type,
                    norm_display_title,
                    object_key,
                    version,
                ),
            )
            row = cur.fetchone()
        conn.commit()

    return serialize_submission(row)


@app.get("/api/submissions", dependencies=[Depends(require_reviewer_passcode)])
def list_submissions(
    status: Optional[str] = Query(default=None),
    course_code: Optional[str] = Query(default=None),
    semester: Optional[str] = Query(default=None),
    exam_type: Optional[str] = Query(default=None),
) -> dict[str, Any]:
    """List submissions ordered by most recently updated, with optional case-insensitive filters."""
    clauses: list[str] = []
    params: list[Any] = []

    if status is not None and status.strip():
        canonical_status = _STATUS_BY_LOWER.get(status.strip().lower())
        if canonical_status is None:
            allowed = ", ".join(sorted(ALLOWED_STATUSES))
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status filter. Must be one of: {allowed}",
            )
        clauses.append("LOWER(status) = LOWER(%s)")
        params.append(canonical_status)

    if course_code is not None and course_code.strip():
        clauses.append("LOWER(course_code) = LOWER(%s)")
        params.append(course_code.strip())

    if semester is not None and semester.strip():
        clauses.append("LOWER(semester) = LOWER(%s)")
        params.append(semester.strip())

    if exam_type is not None and exam_type.strip():
        clauses.append("LOWER(exam_type) = LOWER(%s)")
        params.append(exam_type.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query_sql = f"""
        SELECT *
        FROM submissions
        {where_sql}
        ORDER BY updated_at DESC, id DESC
    """

    ensure_schema_ready()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query_sql, tuple(params))
            rows = cur.fetchall()

    items = [serialize_submission(row) for row in rows]
    return {"items": items, "total": len(items)}


@app.get(
    "/api/submissions/review-requests",
    dependencies=[Depends(require_reviewer_passcode)],
)
def list_review_requests(
    status: Optional[str] = Query(default=None),
) -> dict[str, Any]:
    """List AI/MCP solution review requests for human reviewers."""
    clauses: list[str] = []
    params: list[Any] = []

    if status is not None and status.strip():
        canonical = _REVIEW_REQ_STATUS_BY_LOWER.get(status.strip().lower())
        if canonical is None:
            raise HTTPException(
                status_code=400,
                detail="Invalid status filter. Must be one of: Open, Resolved",
            )
        clauses.append("rr.status = %s")
        params.append(canonical)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query_sql = f"""
        SELECT
            rr.*,
            s.course_code,
            s.semester,
            s.exam_type,
            s.display_title,
            s.status AS submission_status
        FROM review_requests rr
        JOIN submissions s ON s.id = rr.submission_id
        {where_sql}
        ORDER BY
            CASE WHEN rr.status = 'Open' THEN 0 ELSE 1 END,
            rr.created_at DESC,
            rr.id DESC
    """

    ensure_schema_ready()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query_sql, tuple(params))
            rows = cur.fetchall()

    items = [serialize_review_request(row) for row in rows]
    return {"items": items, "total": len(items)}


@app.patch(
    "/api/submissions/review-requests/{request_id}",
    dependencies=[Depends(require_reviewer_passcode)],
)
def update_review_request(
    payload: ReviewRequestUpdate,
    request_id: int = Path(..., ge=1),
) -> dict[str, Any]:
    """Mark an AI/MCP solution review request Resolved or reopen it."""
    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            if payload.status == "Resolved":
                cur.execute(
                    """
                    UPDATE review_requests
                    SET status = 'Resolved',
                        resolution_note = %s,
                        resolved_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    RETURNING *
                    """,
                    (payload.resolution_note, request_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE review_requests
                    SET status = 'Open',
                        resolution_note = %s,
                        resolved_at = NULL
                    WHERE id = %s
                    RETURNING *
                    """,
                    (payload.resolution_note, request_id),
                )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                raise HTTPException(status_code=404, detail="Review request not found")
        conn.commit()

    return serialize_review_request(row)


@app.get(
    "/internal/submissions/{submission_id}/status",
    dependencies=[Depends(verify_internal_token)],
)
def internal_submission_status(
    submission_id: int = Path(..., ge=1),
    requested_by: Optional[str] = Query(default=None),
) -> dict[str, Any]:
    """Internal status lookup for mcp-service (intentionally omits object_key).

    When ``requested_by`` is provided (non-reviewer MCP callers), ``review_requests``
    are strictly scoped at the database query level to that caller so one user can
    never read another user's review requests.
    """
    scoped_client: Optional[str] = None
    if requested_by is not None and requested_by.strip():
        cleaned_caller = requested_by.strip()
        if not _REQUESTED_BY_PATTERN.fullmatch(cleaned_caller):
            raise HTTPException(
                status_code=400,
                detail="Invalid requested_by filter",
            )
        scoped_client = cleaned_caller

    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id,
                    course_code,
                    semester,
                    exam_type,
                    display_title,
                    status,
                    reviewer_note,
                    current_version,
                    created_at,
                    updated_at
                FROM submissions
                WHERE id = %s
                """,
                (submission_id,),
            )
            sub = cur.fetchone()
            if sub is None:
                raise HTTPException(status_code=404, detail="Submission not found")

            if scoped_client is not None:
                cur.execute(
                    """
                    SELECT *
                    FROM review_requests
                    WHERE submission_id = %s
                      AND requested_by = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT 20
                    """,
                    (submission_id, scoped_client),
                )
            else:
                cur.execute(
                    """
                    SELECT *
                    FROM review_requests
                    WHERE submission_id = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT 20
                    """,
                    (submission_id,),
                )
            req_rows = cur.fetchall()

    # Reuse serializer field formatting without exposing object_key.
    serialized_sub = serialize_submission({**sub, "object_key": ""})
    serialized_sub.pop("object_key", None)
    serialized_sub["review_requests"] = [serialize_review_request(r) for r in req_rows]
    return serialized_sub


@app.post(
    "/internal/review-requests",
    status_code=201,
    dependencies=[Depends(verify_internal_token)],
)
def internal_create_review_request(payload: ReviewRequestCreate) -> dict[str, Any]:
    """Internal endpoint allowing mcp-service to file a human review request."""
    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM submissions WHERE id = %s FOR UPDATE",
                (payload.submission_id,),
            )
            if cur.fetchone() is None:
                conn.rollback()
                raise HTTPException(status_code=404, detail="Submission not found")

            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM review_requests
                WHERE submission_id = %s
                  AND requested_by = %s
                  AND status = 'Open'
                """,
                (payload.submission_id, payload.requested_by),
            )
            cnt_row = cur.fetchone()
            if cnt_row and int(cnt_row["cnt"]) >= _MAX_OPEN_REQUESTS_PER_CLIENT_PER_SUBMISSION:
                conn.rollback()
                raise HTTPException(
                    status_code=429,
                    detail="Too many open review requests for this submission",
                )

            cur.execute(
                """
                INSERT INTO review_requests (submission_id, message, requested_by, status, resolution_note)
                VALUES (%s, %s, %s, 'Open', '')
                RETURNING *
                """,
                (payload.submission_id, payload.message, payload.requested_by),
            )
            created = cur.fetchone()
        conn.commit()

    return serialize_review_request(created)


@app.patch("/api/submissions/{submission_id}", dependencies=[Depends(require_reviewer_passcode)])
def update_submission(
    submission_id: int,
    payload: SubmissionUpdateRequest,
) -> dict[str, Any]:
    """Update editable submission metadata/status and transactionally sync catalog-service."""
    ensure_schema_ready()

    set_clauses = ["updated_at = CURRENT_TIMESTAMP"]
    values: list[Any] = []

    if "course_code" in payload.model_fields_set:
        set_clauses.append("course_code = %s")
        values.append(payload.course_code)
    if "exam_type" in payload.model_fields_set:
        set_clauses.append("exam_type = %s")
        values.append(payload.exam_type)
    if "display_title" in payload.model_fields_set:
        set_clauses.append("display_title = %s")
        values.append(payload.display_title)
    if "reviewer_note" in payload.model_fields_set:
        set_clauses.append("reviewer_note = %s")
        values.append(payload.reviewer_note)
    if "status" in payload.model_fields_set:
        set_clauses.append("status = %s")
        values.append(payload.status)

    values.append(submission_id)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM submissions WHERE id = %s FOR UPDATE",
                (submission_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                conn.rollback()
                raise HTTPException(status_code=404, detail="Submission not found")

            cur.execute(
                f"UPDATE submissions SET {', '.join(set_clauses)} WHERE id = %s RETURNING *",
                tuple(values),
            )
            updated_row = cur.fetchone()

        # Sync catalog only when the submission is or was Verified so Pending/Rejected
        # draft edits succeed even if catalog-service is temporarily offline.
        if updated_row["status"] == "Verified" or existing["status"] == "Verified":
            try:
                _sync_catalog(updated_row)
            except Exception:
                conn.rollback()
                raise
        conn.commit()

    return serialize_submission(updated_row)


@app.post(
    "/api/submissions/{submission_id}/revisions",
    dependencies=[Depends(require_reviewer_passcode)],
)
def upload_revision(
    submission_id: int,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload a new PDF revision for an existing submission while keeping ``object_key`` immutable."""
    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, object_key FROM submissions WHERE id = %s",
                (submission_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise HTTPException(status_code=404, detail="Submission not found")
            object_key = str(existing["object_key"])

    filename, pdf_bytes = _read_and_validate_pdf(file)
    doc_data = _upload_to_document_service(
        "PUT",
        filename,
        pdf_bytes,
        params={"key": object_key},
    )
    if "version" not in doc_data:
        raise HTTPException(status_code=502, detail="Missing version from document-service")
    new_version = int(doc_data["version"])

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM submissions WHERE id = %s FOR UPDATE",
                (submission_id,),
            )
            locked_row = cur.fetchone()
            if locked_row is None:
                conn.rollback()
                raise HTTPException(status_code=404, detail="Submission not found")

            cur.execute(
                """
                UPDATE submissions
                SET current_version = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                RETURNING *
                """,
                (new_version, submission_id),
            )
            updated_row = cur.fetchone()

        if updated_row["status"] == "Verified":
            try:
                _sync_catalog(updated_row)
            except Exception:
                conn.rollback()
                raise
        conn.commit()

    return serialize_submission(updated_row)


@app.get(
    "/api/submissions/{submission_id}/versions",
    dependencies=[Depends(require_reviewer_passcode)],
)
def get_submission_versions(submission_id: int) -> dict[str, Any]:
    """Return revision history metadata for a submission from document-service."""
    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, object_key, current_version FROM submissions WHERE id = %s",
                (submission_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Submission not found")

    object_key = str(row["object_key"])
    settings = config.settings
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{settings.document_service_url}/objects/versions",
                params={"key": object_key},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Document service unavailable: {exc}",
        ) from exc

    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Document object not found")
    if resp.status_code >= 400:
        detail = _extract_error_detail(resp, f"HTTP {resp.status_code}")
        raise HTTPException(
            status_code=502,
            detail=f"Document service error: {detail}",
        )

    doc_data = _parse_json_dict(resp, "document-service")
    return {
        "submission_id": int(row["id"]),
        "object_key": object_key,
        "current_version": int(row["current_version"]),
        "versions": doc_data.get("versions", []),
    }


@app.get(
    "/api/submissions/{submission_id}/preview",
    dependencies=[Depends(require_reviewer_passcode)],
)
def preview_submission(
    submission_id: int,
    version: Optional[int] = Query(default=None, ge=1),
) -> StreamingResponse:
    """Stream a PDF submission (or specific version) inline from document-service."""
    ensure_schema_ready()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT object_key, display_title FROM submissions WHERE id = %s",
                (submission_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Submission not found")

    object_key = str(row["object_key"])
    display_title = str(row["display_title"])
    params: dict[str, Any] = {"key": object_key}
    if version is not None:
        params["version"] = version

    settings = config.settings
    client = httpx.Client(timeout=30.0)
    stream_ctx = client.stream(
        "GET",
        f"{settings.document_service_url}/objects/download",
        params=params,
    )
    try:
        resp = stream_ctx.__enter__()
    except httpx.HTTPError as exc:
        client.close()
        raise HTTPException(
            status_code=502,
            detail=f"Document service unavailable: {exc}",
        ) from exc

    try:
        if resp.status_code >= 400:
            status_code = resp.status_code
            resp.read()
            detail = _extract_error_detail(resp, f"HTTP {status_code}")
            if status_code == 404:
                raise HTTPException(status_code=404, detail=detail)
            if status_code == 400:
                raise HTTPException(status_code=400, detail=detail)
            raise HTTPException(status_code=502, detail=f"Document service error: {detail}")

        filename = sanitize_filename(display_title)
        headers: dict[str, str] = {
            "Content-Disposition": f'inline; filename="{filename}"',
        }
        if "X-Document-Version" in resp.headers:
            headers["X-Document-Version"] = resp.headers["X-Document-Version"]
        if "Content-Length" in resp.headers and not resp.headers.get("Content-Encoding"):
            headers["Content-Length"] = resp.headers["Content-Length"]
    except Exception:
        try:
            stream_ctx.__exit__(None, None, None)
        finally:
            client.close()
        raise

    def iter_pdf_chunks() -> Iterator[bytes]:
        try:
            for chunk in resp.iter_bytes(chunk_size=_STREAM_CHUNK_BYTES):
                if chunk:
                    yield chunk
        finally:
            try:
                stream_ctx.__exit__(None, None, None)
            finally:
                client.close()

    return StreamingResponse(
        iter_pdf_chunks(),
        media_type="application/pdf",
        headers=headers,
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=SERVICE_PORT)
