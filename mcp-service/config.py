"""Fail-closed environment configuration for ExamVault mcp-service."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re

CLIENT_NAME_PATTERN = re.compile(r"^[a-z0-9_-]{2,32}$")
MIN_TOKEN_LENGTH = 24


def _parse_mcp_tokens(raw: str) -> dict[str, str]:
    """Parse ``name:token,name:token`` into a validated ``{name: token}`` map.

    Fails closed by raising RuntimeError when no valid tokens are configured,
    when any client name fails validation, when any token is shorter than 24
    characters, or when duplicate client names or tokens appear.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        raise RuntimeError(
            "MCP_TOKENS must be configured as 'client_name:token,...' "
            "(each token >= 24 characters)."
        )

    tokens: dict[str, str] = {}
    seen_tokens: set[str] = set()

    for entry in cleaned.split(","):
        item = entry.strip()
        if not item:
            continue
        if ":" not in item:
            raise RuntimeError("Invalid MCP_TOKENS entry: expected 'name:token'.")
        name, token = item.split(":", 1)
        name = name.strip()
        token = token.strip()

        if not CLIENT_NAME_PATTERN.fullmatch(name):
            raise RuntimeError(
                f"Invalid MCP client name '{name}': must match ^[a-z0-9_-]{{2,32}}$."
            )
        if len(token) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"MCP token for client '{name}' must be at least {MIN_TOKEN_LENGTH} characters."
            )
        if name in tokens:
            raise RuntimeError(f"Duplicate MCP client name in MCP_TOKENS: '{name}'.")
        if token in seen_tokens:
            raise RuntimeError(f"Duplicate MCP token value detected for client '{name}'.")

        tokens[name] = token
        seen_tokens.add(token)

    if not tokens:
        raise RuntimeError("MCP_TOKENS yielded zero valid client tokens.")

    return tokens


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for mcp-service."""

    mcp_port: int
    tokens: dict[str, str]
    internal_api_token: str
    catalog_service_url: str
    submission_service_url: str
    public_base_url: str
    rate_limit_per_min: int
    gemini_api_key: str
    gemini_model: str


def load_settings() -> Settings:
    """Load and strictly validate mcp-service configuration."""
    tokens = _parse_mcp_tokens(os.getenv("MCP_TOKENS", ""))

    internal_api_token = os.getenv("INTERNAL_API_TOKEN", "").strip()
    if not internal_api_token:
        raise RuntimeError("INTERNAL_API_TOKEN must be set for mcp-service.")

    mcp_port = int(os.getenv("MCP_PORT", "8004").strip() or "8004")
    rate_limit = int(os.getenv("MCP_RATE_LIMIT_PER_MIN", "60").strip() or "60")
    if rate_limit < 1:
        raise RuntimeError("MCP_RATE_LIMIT_PER_MIN must be >= 1.")

    return Settings(
        mcp_port=mcp_port,
        tokens=tokens,
        internal_api_token=internal_api_token,
        catalog_service_url=(
            os.getenv("CATALOG_SERVICE_URL", "http://catalog-service:8002").strip()
            or "http://catalog-service:8002"
        ).rstrip("/"),
        submission_service_url=(
            os.getenv("SUBMISSION_SERVICE_URL", "http://submission-review-service:8001").strip()
            or "http://submission-review-service:8001"
        ).rstrip("/"),
        public_base_url=(
            os.getenv("PUBLIC_BASE_URL", "http://localhost:8080").strip()
            or "http://localhost:8080"
        ).rstrip("/"),
        rate_limit_per_min=rate_limit,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=(
            os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
        ),
    )


settings = load_settings()
