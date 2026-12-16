"""Environment-driven configuration for catalog-service."""

from dataclasses import dataclass
import os


def _get_trimmed_env(name: str, default: str) -> str:
    value = os.getenv(name)
    if value is None:
        return default
    stripped = value.strip()
    return stripped if stripped else default


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    catalog_db_host: str
    catalog_db_port: int
    catalog_db_name: str
    catalog_db_user: str
    catalog_db_password: str
    document_service_url: str
    internal_api_token: str


def load_settings() -> Settings:
    """Load catalog-service settings from environment variables."""
    port_raw = _get_trimmed_env("CATALOG_DB_PORT", "5432")
    return Settings(
        catalog_db_host=_get_trimmed_env("CATALOG_DB_HOST", "postgres"),
        catalog_db_port=int(port_raw),
        catalog_db_name=_get_trimmed_env("CATALOG_DB_NAME", "catalog_db"),
        catalog_db_user=_get_trimmed_env("CATALOG_DB_USER", "catalog_user"),
        catalog_db_password=os.getenv("CATALOG_DB_PASSWORD", ""),
        document_service_url=_get_trimmed_env(
            "DOCUMENT_SERVICE_URL",
            "http://document-service:8003",
        ).rstrip("/"),
        internal_api_token=os.getenv("INTERNAL_API_TOKEN", "").strip(),
    )


settings = load_settings()
