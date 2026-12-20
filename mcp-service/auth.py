"""Pure ASGI Bearer-token authentication, role mapping, and rate limiting."""

from __future__ import annotations

from collections import deque
import hmac
import json
import logging
import time
from typing import Any, Awaitable, Callable

from config import ClientIdentity, settings

logger = logging.getLogger("mcp-service.auth")

ASGIApp = Callable[[dict[str, Any], Any, Any], Awaitable[None]]

_WINDOW_SECONDS = 60.0
_AGENT_IP_RATE_LIMIT_PER_MIN = 10


def match_bearer_token(
    auth_header: str | None,
    identities: dict[str, ClientIdentity],
) -> ClientIdentity | None:
    """Validate ``Authorization: Bearer <token>`` across every configured identity.

    Always compares against all configured tokens via ``hmac.compare_digest``
    without early exit to reduce timing leakage. Never logs secret values.
    """
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    candidate = parts[1].strip().encode("utf-8")
    if not candidate:
        return None

    matched: ClientIdentity | None = None
    for identity in identities.values():
        if hmac.compare_digest(candidate, identity.token.encode("utf-8")):
            matched = identity
    return matched


class SlidingWindowLimiter:
    """Simple per-key in-memory sliding-window rate limiter."""

    def __init__(self, limit: int, window_seconds: float = _WINDOW_SECONDS) -> None:
        self._limit = limit
        self._window = window_seconds
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self._window
        bucket = self._events.setdefault(key, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self._limit:
            return False
        bucket.append(now)
        return True


def _extract_header(scope: dict[str, Any], name_lower: bytes) -> str | None:
    for key, val in scope.get("headers") or ():
        if key.lower() == name_lower:
            return val.decode("latin-1")
    return None


def _extract_client_ip(scope: dict[str, Any]) -> str:
    forwarded = _extract_header(scope, b"x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    real_ip = _extract_header(scope, b"x-real-ip")
    if real_ip:
        return real_ip.strip()
    client = scope.get("client")
    if client and len(client) >= 1:
        return str(client[0])
    return "unknown"


async def _send_json(
    send: Any,
    status_code: int,
    payload: dict[str, Any],
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = json.dumps(payload).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class BearerAuthMiddleware:
    """Enforce per-user/role Bearer auth and sliding-window rate limits on MCP routes."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self._client_limiter = SlidingWindowLimiter(settings.rate_limit_per_min)
        self._agent_ip_limiter = SlidingWindowLimiter(_AGENT_IP_RATE_LIMIT_PER_MIN)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))

        if method == "GET" and path in ("/healthz", "/agent/status"):
            await self._app(scope, receive, send)
            return

        if method == "POST" and path == "/agent/chat":
            client_ip = _extract_client_ip(scope)
            if not self._agent_ip_limiter.allow(client_ip):
                logger.info(
                    "client=agent-ip:%s method=%s path=%s status=429",
                    client_ip,
                    method,
                    path,
                )
                await _send_json(
                    send,
                    429,
                    {"error": "rate_limit_exceeded"},
                    extra_headers=[(b"retry-after", b"60")],
                )
                return
            await self._app(scope, receive, send)
            return

        auth_header = _extract_header(scope, b"authorization")
        identity = match_bearer_token(auth_header, settings.identities)
        if identity is None:
            logger.info("client=anonymous role=none method=%s path=%s status=401", method, path)
            await _send_json(
                send,
                401,
                {"error": "unauthorized"},
                extra_headers=[(b"www-authenticate", b'Bearer realm="examvault-mcp"')],
            )
            return

        if not self._client_limiter.allow(identity.name):
            logger.info(
                "client=%s role=%s method=%s path=%s status=429",
                identity.name,
                identity.role,
                method,
                path,
            )
            await _send_json(
                send,
                429,
                {"error": "rate_limit_exceeded"},
                extra_headers=[(b"retry-after", b"60")],
            )
            return

        state = scope.setdefault("state", {})
        state["mcp_client"] = identity.name
        state["mcp_role"] = identity.role

        status_holder = {"code": 500}

        async def _logging_send(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                status_holder["code"] = int(message.get("status", 500))
            await send(message)

        try:
            await self._app(scope, receive, _logging_send)
        finally:
            logger.info(
                "client=%s role=%s method=%s path=%s status=%d",
                identity.name,
                identity.role,
                method,
                path,
                status_holder["code"],
            )
