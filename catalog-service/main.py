"""FastAPI application for ExamVault catalog-service (port 8002)."""

from collections.abc import Iterator
from contextlib import asynccontextmanager
import hmac
import logging
import re
import sys

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, status
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from pydantic import BaseModel, Field, field_validator
import uvicorn

from config import settings
from db import ensure_schema_ready, get_cursor, init_db, serialize_verified_exam

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("catalog-service")

OBJECT_KEY_PATTERN = re.compile(r"^exams/[0-9a-fA-F-]+\.pdf$")
FILENAME_INVALID_CHARS = re.compile(r"[^A-Za-z0-9._ -]")
WHITESPACE_RUN = re.compile(r"\s+")


def sanitize_filename(display_title: str) -> str:
    """Produce a safe, portable PDF download filename from a display title."""
    cleaned = FILENAME_INVALID_CHARS.sub("", display_title or "")
    cleaned = WHITESPACE_RUN.sub("_", cleaned)
    cleaned = cleaned.strip("._- ")
    if cleaned.lower().endswith(".pdf"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.strip("._- ")
    stem = cleaned or "exam"
    return f"{stem}.pdf"


def verify_internal_token(
    x_internal_token: str | None = Header(default=None, alias="X-Internal-Token"),
) -> None:
    """Fail closed unless X-Internal-Token matches INTERNAL_API_TOKEN."""
    expected = settings.internal_api_token
    if (
        not expected
        or not x_internal_token
        or not hmac.compare_digest(
            x_internal_token.encode("utf-8"),
            expected.encode("utf-8"),
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: invalid internal token",
        )


class VerifiedExam(BaseModel):
    submission_id: int
    course_code: str
    semester: str
    exam_type: str
    display_title: str
    object_key: str
    current_version: int
    reviewer_note: str
    published_at: str


class ExamListResponse(BaseModel):
    items: list[VerifiedExam]
    total: int


class VersionItem(BaseModel):
    version: int
    uploaded_at: str
    size_bytes: int


class ExamVersionsResponse(BaseModel):
    submission_id: int
    object_key: str
    current_version: int
    versions: list[VersionItem]


class ExamUpsertRequest(BaseModel):
    course_code: str
    semester: str
    exam_type: str
    display_title: str
    object_key: str
    current_version: int = Field(ge=1)
    reviewer_note: str = ""

    @field_validator("course_code")
    @classmethod
    def validate_course_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("course_code must not be empty")
        return cleaned

    @field_validator("semester", "exam_type", "display_title")
    @classmethod
    def validate_non_empty_trimmed(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field must not be empty")
        return cleaned

    @field_validator("object_key")
    @classmethod
    def validate_object_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not OBJECT_KEY_PATTERN.fullmatch(cleaned):
            raise ValueError("object_key must match ^exams/[0-9a-fA-F-]+\\.pdf$")
        return cleaned

    @field_validator("reviewer_note", mode="before")
    @classmethod
    def normalize_reviewer_note(cls, value: object) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("reviewer_note must be a string")
        return value


class DeleteExamResponse(BaseModel):
    deleted: bool
    submission_id: int


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        init_db()
    except Exception as exc:
        logger.error("Initial database setup failed; will retry on first request: %s", exc)
    yield


app = FastAPI(title="ExamVault Catalog Service", lifespan=lifespan)


@app.get("/api/catalog/health")
def health_check() -> JSONResponse:
    """Check connectivity to catalog_db and document-service."""
    try:
        with get_cursor(connect_timeout=3) as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        db_status = "ok"
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        db_status = f"error: {detail}"

    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{settings.document_service_url}/health")
        if resp.status_code == status.HTTP_200_OK:
            doc_status = "ok"
        else:
            doc_status = f"error: HTTP {resp.status_code}"
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        doc_status = f"error: {detail}"

    all_ok = db_status == "ok" and doc_status == "ok"
    return JSONResponse(
        status_code=status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "ok" if all_ok else "degraded",
            "service": "catalog-service",
            "dependencies": {
                "catalog_db": db_status,
                "document_service": doc_status,
            },
        },
    )


@app.get("/api/catalog/exams", response_model=ExamListResponse)
def list_exams(
    course_code: str | None = Query(default=None),
    semester: str | None = Query(default=None),
    exam_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> ExamListResponse:
    """List verified exams with optional case-insensitive filters and search."""
    clauses: list[str] = []
    params: list[str] = []

    exact_filters = (
        ("course_code", course_code),
        ("semester", semester),
        ("exam_type", exam_type),
    )
    for column, raw_value in exact_filters:
        if raw_value is not None:
            trimmed = raw_value.strip()
            if trimmed:
                clauses.append(f"LOWER({column}) = LOWER(%s)")
                params.append(trimmed)

    if q is not None:
        trimmed_q = q.strip()
        if trimmed_q:
            pattern = f"%{_escape_like(trimmed_q)}%"
            clauses.append("(course_code ILIKE %s ESCAPE '\\' OR display_title ILIKE %s ESCAPE '\\')")
            params.extend([pattern, pattern])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT
            submission_id,
            course_code,
            semester,
            exam_type,
            display_title,
            object_key,
            current_version,
            reviewer_note,
            published_at
        FROM verified_exams
        {where_sql}
        ORDER BY published_at DESC, submission_id DESC
    """

    ensure_schema_ready()
    with get_cursor() as cur:
        cur.execute(query, params)
        rows = cur.fetchall()

    items = [VerifiedExam(**serialize_verified_exam(row)) for row in rows]
    return ExamListResponse(items=items, total=len(items))


@app.get("/api/catalog/exams/{submission_id}/versions", response_model=ExamVersionsResponse)
def get_exam_versions(submission_id: int) -> ExamVersionsResponse:
    """Return revision metadata from document-service for a verified exam."""
    ensure_schema_ready()
    with get_cursor() as cur:
        cur.execute(
            "SELECT submission_id, object_key, current_version FROM verified_exams WHERE submission_id = %s",
            (submission_id,),
        )
        row = cur.fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verified exam not found",
        )

    object_key = str(row["object_key"])
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{settings.document_service_url}/objects/versions",
                params={"key": object_key},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Document service unreachable: {type(exc).__name__}",
        ) from exc

    if resp.status_code == status.HTTP_404_NOT_FOUND:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exam document not found",
        )
    if resp.status_code >= status.HTTP_400_BAD_REQUEST:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Document service error ({resp.status_code})",
        )

    try:
        data = resp.json()
        versions = data["versions"]
        if not isinstance(versions, list):
            raise ValueError("versions must be a list")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid response from document service",
        ) from exc

    return ExamVersionsResponse(
        submission_id=int(row["submission_id"]),
        object_key=object_key,
        current_version=int(row["current_version"]),
        versions=versions,
    )


@app.get("/api/catalog/exams/{submission_id}/download")
def download_exam(
    submission_id: int,
    version: int | None = Query(default=None, ge=1),
) -> StreamingResponse:
    """Stream the requested or latest PDF version from document-service."""
    ensure_schema_ready()
    with get_cursor() as cur:
        cur.execute(
            "SELECT display_title, object_key FROM verified_exams WHERE submission_id = %s",
            (submission_id,),
        )
        row = cur.fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verified exam not found",
        )

    params: dict[str, str | int] = {"key": str(row["object_key"])}
    if version is not None:
        params["version"] = version

    client = httpx.Client(timeout=30.0)
    stream_ctx = None
    resp = None
    try:
        stream_ctx = client.stream(
            "GET",
            f"{settings.document_service_url}/objects/download",
            params=params,
        )
        resp = stream_ctx.__enter__()
    except httpx.HTTPError as exc:
        if stream_ctx is not None and resp is not None:
            stream_ctx.__exit__(type(exc), exc, exc.__traceback__)
        client.close()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Document service unreachable: {type(exc).__name__}",
        ) from exc
    except Exception:
        if stream_ctx is not None and resp is not None:
            stream_ctx.__exit__(*sys.exc_info())
        client.close()
        raise

    if resp.status_code != status.HTTP_200_OK:
        upstream_status = resp.status_code
        stream_ctx.__exit__(None, None, None)
        client.close()
        if upstream_status == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested exam version not found",
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Document service error ({upstream_status})",
        )

    try:
        filename = sanitize_filename(str(row["display_title"]))
        headers: dict[str, str] = {
            "Content-Disposition": f'attachment; filename="{filename}"',
        }
        doc_version = resp.headers.get("X-Document-Version")
        if doc_version:
            headers["X-Document-Version"] = doc_version
        content_length = resp.headers.get("Content-Length")
        if content_length and not resp.headers.get("Content-Encoding"):
            headers["Content-Length"] = content_length
    except Exception:
        stream_ctx.__exit__(*sys.exc_info())
        client.close()
        raise

    def iter_pdf_chunks() -> Iterator[bytes]:
        try:
            yield from resp.iter_bytes(chunk_size=65536)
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


@app.put(
    "/internal/exams/{submission_id}",
    response_model=VerifiedExam,
    dependencies=[Depends(verify_internal_token)],
)
def upsert_internal_exam(
    payload: ExamUpsertRequest,
    submission_id: int = Path(..., ge=1),
) -> VerifiedExam:
    """Internal-only upsert called by submission-review-service upon verification."""
    ensure_schema_ready()
    upsert_sql = """
        INSERT INTO verified_exams (
            submission_id,
            course_code,
            semester,
            exam_type,
            display_title,
            object_key,
            current_version,
            reviewer_note,
            published_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
        ON CONFLICT (submission_id) DO UPDATE SET
            course_code = EXCLUDED.course_code,
            semester = EXCLUDED.semester,
            exam_type = EXCLUDED.exam_type,
            display_title = EXCLUDED.display_title,
            object_key = EXCLUDED.object_key,
            current_version = EXCLUDED.current_version,
            reviewer_note = EXCLUDED.reviewer_note,
            published_at = CURRENT_TIMESTAMP
        RETURNING
            submission_id,
            course_code,
            semester,
            exam_type,
            display_title,
            object_key,
            current_version,
            reviewer_note,
            published_at
    """
    with get_cursor() as cur:
        cur.execute(
            upsert_sql,
            (
                submission_id,
                payload.course_code,
                payload.semester,
                payload.exam_type,
                payload.display_title,
                payload.object_key,
                payload.current_version,
                payload.reviewer_note,
            ),
        )
        row = cur.fetchone()

    return VerifiedExam(**serialize_verified_exam(row))


@app.delete(
    "/internal/exams/{submission_id}",
    response_model=DeleteExamResponse,
    dependencies=[Depends(verify_internal_token)],
)
def delete_internal_exam(submission_id: int) -> DeleteExamResponse:
    """Internal-only idempotent delete when a submission is unverified/rejected."""
    ensure_schema_ready()
    with get_cursor() as cur:
        cur.execute(
            "DELETE FROM verified_exams WHERE submission_id = %s",
            (submission_id,),
        )
        deleted = cur.rowcount > 0

    return DeleteExamResponse(deleted=deleted, submission_id=submission_id)


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8002)
