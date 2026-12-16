"""Configuration settings for the ExamVault document service."""

import os


def _get_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return int(raw)


STORAGE_DIR: str = os.getenv("STORAGE_DIR", "./data/objects").strip() or "./data/objects"
MAX_FILE_SIZE_BYTES: int = 20 * 1024 * 1024  # 20 MB
PORT: int = _get_int_env("DOCUMENT_SERVICE_PORT", 8003)
