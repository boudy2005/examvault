"""Fail-closed environment configuration for ExamVault mcp-service."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re

CLIENT_NAME_PATTERN = re.compile(r"^[a-z0-9_-]{2,32}$")
VALID_ROLES = {"readonly", "student", "reviewer"}
MIN_TOKEN_LENGTH = 24


@dataclass(frozen=True)
class ClientIdentity:
    """Authenticated MCP caller mapped from an individual Bearer token."""

    name: str
    role: str
    token: str


def _parse_mcp_tokens(raw: str) -> dict[str, ClientIdentity]:
    """Parse ``name:role:token,...`` (or legacy ``name:token,...`` defaulting to ``student``).

    Roles:
      - ``readonly``: read-only tools (search_exams, check_solution_status); write tools denied.
      - ``student``:  read + request_solution_review; check_solution_status scoped to own requests.
      - ``reviewer``: read + request_solution_review + can view all callers' review requests.

    Fails closed by raising RuntimeError on missing, malformed, short, or duplicate tokens.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        raise RuntimeError(
            "MCP_TOKENS must be configured as 'client_name:role:token,...' "
            "(valid roles: readonly, student, reviewer; each token >= 24 characters)."
        )

    identities: dict[str, ClientIdentity] = {}
    seen_tokens: set[str] = set()

    for entry in cleaned.split(","):
        item = entry.strip()
        if not item:
            continue
        parts = [p.strip() for p in item.split(":")]
        if len(parts) == 2:
            name, token = parts
            role = "student"
        elif len(parts) == 3:
            name, role, token = parts
            role = role.lower()
        else:
            raise RuntimeError(
                "Invalid MCP_TOKENS entry: expected 'name:role:token' or 'name:token'."
            )

        if not CLIENT_NAME_PATTERN.fullmatch(name):
            raise RuntimeError(
                f"Invalid MCP client name '{name}': must match ^[a-z0-9_-]{{2,32}}$."
            )
        if role not in VALID_ROLES:
            raise RuntimeError(
                f"Invalid role '{role}' for MCP client '{name}': "
                f"must be one of {sorted(VALID_ROLES)}."
            )
        if len(token) < MIN_TOKEN_LENGTH:
            raise RuntimeError(
                f"MCP token for client '{name}' must be at least {MIN_TOKEN_LENGTH} characters."
            )
        if name in identities:
            raise RuntimeError(f"Duplicate MCP client name in MCP_TOKENS: '{name}'.")
        if token in seen_tokens:
            raise RuntimeError(f"Duplicate MCP token value detected for client '{name}'.")

        identities[name] = ClientIdentity(name=name, role=role, token=token)
        seen_tokens.add(token)

    if not identities:
        raise RuntimeError("MCP_TOKENS yielded zero valid client tokens.")

    return identities


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for mcp-service."""

    mcp_port: int
    identities: dict[str, ClientIdentity]
    internal_api_token: str
    catalog_service_url: str
    submission_service_url: str
    public_base_url: str
    rate_limit_per_min: int
    gemini_api_key: str
    gemini_model: str
    openai_api_key: str
    openai_base_url: str
    openai_model: str

    @property
    def agent_provider(self) -> str | None:
        if "app-agent" not in self.identities:
            return None
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        return None

    @property
    def active_agent_model(self) -> str | None:
        provider = self.agent_provider
        if provider == "gemini":
            return self.gemini_model
        if provider == "openai":
            return self.openai_model
        return None


def load_settings() -> Settings:
    """Load and strictly validate mcp-service configuration."""
    identities = _parse_mcp_tokens(os.getenv("MCP_TOKENS", ""))

    internal_api_token = os.getenv("INTERNAL_API_TOKEN", "").strip()
    if not internal_api_token:
        raise RuntimeError("INTERNAL_API_TOKEN must be set for mcp-service.")

    mcp_port = int(os.getenv("MCP_PORT", "8004").strip() or "8004")
    rate_limit = int(os.getenv("MCP_RATE_LIMIT_PER_MIN", "60").strip() or "60")
    if rate_limit < 1:
        raise RuntimeError("MCP_RATE_LIMIT_PER_MIN must be >= 1.")

    return Settings(
        mcp_port=mcp_port,
        identities=identities,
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
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=(
            os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
            or "https://api.openai.com/v1"
        ).rstrip("/"),
        openai_model=(
            os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
        ),
    )


settings = load_settings()
