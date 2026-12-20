"""Async backend HTTP helpers connecting mcp-service to ExamVault APIs."""

from __future__ import annotations

from typing import Any

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from config import settings

_TIMEOUT = httpx.Timeout(10.0)


def _extract_detail(resp: httpx.Response) -> str | None:
    try:
        data = resp.json()
        if isinstance(data, dict) and "detail" in data:
            detail = data["detail"]
            if isinstance(detail, list) and detail:
                first = detail[0]
                if isinstance(first, dict) and "msg" in first:
                    return str(first["msg"])
            return str(detail)
    except ValueError:
        pass
    return None


async def search_catalog(
    *,
    course_code: str | None = None,
    semester: str | None = None,
    exam_type: str | None = None,
    query: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Query verified exams from catalog-service and attach public URLs."""
    params: dict[str, str] = {}
    if course_code and course_code.strip():
        params["course_code"] = course_code.strip().upper()
    if semester and semester.strip():
        params["semester"] = semester.strip()
    if exam_type and exam_type.strip():
        params["exam_type"] = exam_type.strip()
    if query and query.strip():
        params["q"] = query.strip()

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{settings.catalog_service_url}/api/catalog/exams",
                params=params,
            )
    except httpx.HTTPError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    if resp.status_code in (400, 422):
        raise ToolError(_extract_detail(resp) or "Invalid search parameters")
    if resp.status_code >= 500 or resp.status_code >= 400:
        raise ToolError("ExamVault backend unavailable")

    try:
        data = resp.json()
    except ValueError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    raw_items = data.get("items") or []
    total = int(data.get("total", len(raw_items)))
    base = settings.public_base_url

    items: list[dict[str, Any]] = []
    for entry in raw_items[:limit]:
        sid = int(entry["submission_id"])
        items.append(
            {
                "submission_id": sid,
                "course_code": str(entry.get("course_code", "")),
                "semester": str(entry.get("semester", "")),
                "exam_type": str(entry.get("exam_type", "")),
                "display_title": str(entry.get("display_title", "")),
                "current_version": int(entry.get("current_version", 1)),
                "reviewer_note": str(entry.get("reviewer_note") or ""),
                "published_at": str(entry.get("published_at") or ""),
                "download_url": f"{base}/api/catalog/exams/{sid}/download",
                "versions_url": f"{base}/api/catalog/exams/{sid}/versions",
            }
        )

    return {"total": total, "items": items}


async def get_submission_status(
    submission_id: int,
    *,
    requested_by: str | None = None,
) -> dict[str, Any]:
    """Retrieve submission status and caller-scoped review requests via internal route."""
    headers = {"X-Internal-Token": settings.internal_api_token}
    params: dict[str, str] = {}
    if requested_by:
        params["requested_by"] = requested_by
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{settings.submission_service_url}/internal/submissions/{submission_id}/status",
                headers=headers,
                params=params,
            )
    except httpx.HTTPError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    if resp.status_code == 404:
        raise ToolError(f"Submission #{submission_id} not found")
    if resp.status_code in (400, 422):
        raise ToolError(_extract_detail(resp) or "Invalid submission_id")
    if resp.status_code >= 400:
        raise ToolError("ExamVault backend unavailable")

    try:
        data = resp.json()
    except ValueError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    if not isinstance(data, dict):
        raise ToolError("ExamVault backend unavailable")
    return data


async def create_review_request(
    *,
    submission_id: int,
    message: str,
    requested_by: str,
) -> dict[str, Any]:
    """File a human solution review request via submission-review-service."""
    headers = {"X-Internal-Token": settings.internal_api_token}
    payload = {
        "submission_id": submission_id,
        "message": message,
        "requested_by": requested_by,
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{settings.submission_service_url}/internal/review-requests",
                headers=headers,
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    if resp.status_code == 404:
        raise ToolError(f"Submission #{submission_id} not found")
    if resp.status_code == 429:
        raise ToolError("Too many open review requests for this submission")
    if resp.status_code in (400, 422):
        raise ToolError(_extract_detail(resp) or "Invalid review request payload")
    if resp.status_code >= 400:
        raise ToolError("ExamVault backend unavailable")

    try:
        data = resp.json()
    except ValueError as exc:
        raise ToolError("ExamVault backend unavailable") from exc

    if not isinstance(data, dict):
        raise ToolError("ExamVault backend unavailable")
    return data
