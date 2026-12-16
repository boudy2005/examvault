"""Configuration settings for the submission-review-service."""

from dataclasses import dataclass
import os

MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB
SERVICE_PORT = 8001


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    review_db_host: str
    review_db_port: int
    review_db_name: str
    review_db_user: str
    review_db_password: str
    document_service_url: str
    catalog_service_url: str
    internal_api_token: str
    reviewer_passcode: str


def load_settings() -> Settings:
    """Load service configuration from environment variables."""
    return Settings(
        review_db_host=os.getenv("REVIEW_DB_HOST", "postgres").strip() or "postgres",
        review_db_port=int(os.getenv("REVIEW_DB_PORT", "5432").strip() or "5432"),
        review_db_name=os.getenv("REVIEW_DB_NAME", "review_db").strip() or "review_db",
        review_db_user=os.getenv("REVIEW_DB_USER", "review_user").strip() or "review_user",
        review_db_password=os.getenv("REVIEW_DB_PASSWORD", ""),
        document_service_url=os.getenv(
            "DOCUMENT_SERVICE_URL",
            "http://document-service:8003",
        ).strip().rstrip("/"),
        catalog_service_url=os.getenv(
            "CATALOG_SERVICE_URL",
            "http://catalog-service:8002",
        ).strip().rstrip("/"),
        internal_api_token=os.getenv("INTERNAL_API_TOKEN", "").strip(),
        reviewer_passcode=os.getenv("REVIEWER_PASSCODE", "").strip(),
    )


settings = load_settings()
