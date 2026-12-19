"""ExamVault MCP Server (Streamable HTTP over /mcp) with optional in-app Gemini agent."""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from auth import BearerAuthMiddleware, match_bearer_token
import backend
from config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("mcp-service")

mcp = FastMCP(
    name="ExamVault",
    instructions=(
        "ExamVault university past exam and verified solution archive. "
        "Use search_exams to find verified exams, check_solution_status to inspect "
        "a submission's review state, and request_solution_review to ask a human "
        "reviewer to re-check an exam or answer key."
    ),
    host="0.0.0.0",
    port=settings.mcp_port,
    streamable_http_path="/mcp",
    json_response=True,
    stateless_http=True,
    # Bearer token authentication is the security boundary; behind nginx/Caddy the
    # Host header is a public hostname (*.sslip.io, *.cloudapp.azure.com, etc.).
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    ),
)


def _resolve_client_name(ctx: Context) -> str:
    """Resolve authenticated MCP client name for audit attribution."""
    request = getattr(getattr(ctx, "request_context", None), "request", None)
    if request is not None:
        state = getattr(request, "state", None)
        client_name = getattr(state, "mcp_client", None)
        if isinstance(client_name, str) and client_name:
            return client_name

        headers = getattr(request, "headers", None)
        if headers is not None:
            auth_header = headers.get("authorization")
            matched = match_bearer_token(auth_header, settings.tokens)
            if matched:
                return matched

    raise ToolError("Unable to verify MCP client identity")


@mcp.tool(
    annotations=ToolAnnotations(
        title="Search verified exams",
        readOnlyHint=True,
        openWorldHint=False,
    )
)
async def search_exams(
    course_code: Annotated[
        str | None,
        Field(default=None, max_length=32, description="Course code filter, e.g. CSE363"),
    ] = None,
    semester: Annotated[
        str | None,
        Field(default=None, max_length=32, description="Semester filter, e.g. Fall 2026"),
    ] = None,
    exam_type: Annotated[
        str | None,
        Field(default=None, max_length=64, description="Exam type, e.g. Midterm, Final, Quiz 2"),
    ] = None,
    query: Annotated[
        str | None,
        Field(default=None, max_length=100, description="Keyword search across course code and title"),
    ] = None,
    limit: Annotated[
        int,
        Field(default=20, ge=1, le=50, description="Maximum number of results to return (1-50)"),
    ] = 20,
) -> dict[str, Any]:
    """Search published, reviewer-verified exams in the ExamVault public catalog.

    Returns matching verified exams along with download and version-history URLs.
    Unverified (Pending or Rejected) submissions are never included.
    """
    return await backend.search_catalog(
        course_code=course_code,
        semester=semester,
        exam_type=exam_type,
        query=query,
        limit=limit,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        title="Check solution status",
        readOnlyHint=True,
        openWorldHint=False,
    )
)
async def check_solution_status(
    submission_id: Annotated[
        int,
        Field(ge=1, description="Numeric submission ID in ExamVault"),
    ],
) -> dict[str, Any]:
    """Check the current review status, version, reviewer note, and open review requests for a submission."""
    data = await backend.get_submission_status(submission_id)
    status = str(data.get("status", "Unknown"))
    course_code = str(data.get("course_code", ""))
    semester = str(data.get("semester", ""))
    exam_type = str(data.get("exam_type", ""))
    review_requests = data.get("review_requests") or []
    open_count = sum(1 for item in review_requests if item.get("status") == "Open")

    req_phrase = (
        f"{open_count} open review request"
        if open_count == 1
        else f"{open_count} open review requests"
    )
    summary = (
        f"Submission #{submission_id} ({course_code} {semester} {exam_type}) "
        f"is {status} (v{data.get('current_version', 1)}); {req_phrase}."
    )

    return {
        **data,
        "is_published": status == "Verified",
        "summary": summary,
    }


@mcp.tool(
    annotations=ToolAnnotations(
        title="Request human solution review",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    )
)
async def request_solution_review(
    submission_id: Annotated[
        int,
        Field(ge=1, description="Numeric submission ID to flag for human review"),
    ],
    message: Annotated[
        str,
        Field(
            min_length=10,
            max_length=1000,
            description="Clear explanation of what a human reviewer should re-check (10-1000 chars)",
        ),
    ],
    ctx: Context,
) -> dict[str, Any]:
    """Ask a human reviewer to re-check an exam or solution (for example, a suspected wrong answer).

    This creates an Open review request attributed to your MCP client identity.
    It does NOT modify, approve, reject, or overwrite the exam itself.
    """
    client_name = _resolve_client_name(ctx)
    return await backend.create_review_request(
        submission_id=submission_id,
        message=message,
        requested_by=client_name,
    )


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_request: Request) -> JSONResponse:
    """Liveness endpoint for Docker healthchecks."""
    return JSONResponse({"status": "ok", "service": "mcp-service", "tools": 3})


@mcp.custom_route("/agent/status", methods=["GET"])
async def agent_status(_request: Request) -> JSONResponse:
    """Report whether the optional in-app Gemini agent is configured."""
    enabled = bool(settings.gemini_api_key and "app-agent" in settings.tokens)
    return JSONResponse({"enabled": enabled, "model": settings.gemini_model if enabled else None})


def _clean_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Strip JSON-Schema keywords unsupported by Gemini functionDeclarations."""
    allowed_keys = {"type", "description", "enum", "items", "properties", "required"}
    cleaned: dict[str, Any] = {}
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        non_null = [item for item in schema["anyOf"] if item.get("type") != "null"]
        if non_null:
            base = _clean_gemini_schema(non_null[0])
            if "description" in schema and "description" not in base:
                base["description"] = schema["description"]
            return base
    for key, val in schema.items():
        if key not in allowed_keys:
            continue
        if key == "properties" and isinstance(val, dict):
            cleaned[key] = {k: _clean_gemini_schema(v) for k, v in val.items()}
        elif key == "items" and isinstance(val, dict):
            cleaned[key] = _clean_gemini_schema(val)
        else:
            cleaned[key] = val
    return cleaned


@mcp.custom_route("/agent/chat", methods=["POST"])
async def agent_chat(request: Request) -> JSONResponse:
    """Optional in-app Gemini agent calling ExamVault's own MCP endpoint via app-agent token."""
    app_agent_token = settings.tokens.get("app-agent")
    if not settings.gemini_api_key or not app_agent_token:
        return JSONResponse({"error": "agent disabled"}, status_code=503)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    user_message = str((body or {}).get("message", "")).strip()
    if not user_message or len(user_message) > 500:
        return JSONResponse(
            {"error": "message must be between 1 and 500 characters"},
            status_code=400,
        )

    mcp_local_url = f"http://127.0.0.1:{settings.mcp_port}/mcp"
    gemini_url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    tools_used: list[str] = []

    try:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {app_agent_token}"},
            timeout=15.0,
        ) as mcp_http:
            async with streamable_http_client(mcp_local_url, http_client=mcp_http) as (
                read_stream,
                write_stream,
                _get_session_id,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    listed = await session.list_tools()

                    declarations = [
                        {
                            "name": tool.name,
                            "description": tool.description or "",
                            "parameters": _clean_gemini_schema(tool.inputSchema or {"type": "object"}),
                        }
                        for tool in listed.tools
                    ]

                    contents: list[dict[str, Any]] = [
                        {"role": "user", "parts": [{"text": user_message}]}
                    ]

                    async with httpx.AsyncClient(timeout=25.0) as gemini_http:
                        for _turn in range(4):
                            resp = await gemini_http.post(
                                gemini_url,
                                headers={"x-goog-api-key": settings.gemini_api_key},
                                json={
                                    "system_instruction": {
                                        "parts": [
                                            {
                                                "text": (
                                                    "You are the ExamVault study archive assistant. "
                                                    "Use the provided MCP tools to search verified exams, "
                                                    "check submission status, or submit human review requests. "
                                                    "Be concise and never invent exam records."
                                                )
                                            }
                                        ]
                                    },
                                    "contents": contents,
                                    "tools": [{"functionDeclarations": declarations}],
                                },
                            )
                            if resp.status_code >= 400:
                                logger.warning("Gemini API error: HTTP %d", resp.status_code)
                                return JSONResponse(
                                    {"error": "Upstream AI service unavailable"},
                                    status_code=502,
                                )

                            payload = resp.json()
                            candidates = payload.get("candidates") or []
                            if not candidates:
                                return JSONResponse(
                                    {"reply": "No response generated.", "tools_used": tools_used}
                                )

                            model_content = candidates[0].get("content") or {}
                            parts = model_content.get("parts") or []
                            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]

                            if not fn_calls:
                                reply_text = "\n".join(
                                    p.get("text", "") for p in parts if "text" in p
                                ).strip()
                                return JSONResponse(
                                    {
                                        "reply": reply_text or "Done.",
                                        "tools_used": tools_used,
                                    }
                                )

                            contents.append({"role": "model", "parts": parts})
                            tool_response_parts: list[dict[str, Any]] = []
                            for call in fn_calls:
                                fn_name = str(call["name"])
                                fn_args = call.get("args") or {}
                                tools_used.append(fn_name)
                                tool_res = await session.call_tool(fn_name, fn_args)
                                text_out = "\n".join(
                                    getattr(c, "text", str(c)) for c in (tool_res.content or [])
                                )
                                try:
                                    parsed_out: Any = json.loads(text_out)
                                except ValueError:
                                    parsed_out = {"result": text_out}
                                if not isinstance(parsed_out, dict):
                                    parsed_out = {"result": parsed_out}
                                tool_response_parts.append(
                                    {
                                        "functionResponse": {
                                            "name": fn_name,
                                            "response": parsed_out,
                                        }
                                    }
                                )
                            contents.append({"role": "user", "parts": tool_response_parts})

                    return JSONResponse(
                        {
                            "reply": "Reached tool call limit before completing the answer.",
                            "tools_used": tools_used,
                        }
                    )
    except Exception as exc:
        logger.warning("In-app agent error: %s", type(exc).__name__)
        return JSONResponse({"error": "Agent request failed"}, status_code=502)


app = BearerAuthMiddleware(mcp.streamable_http_app())
