"""Abstract storage interface, local filesystem backend, and PDF validation helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any
import uuid

from config import MAX_FILE_SIZE_BYTES, STORAGE_DIR

OBJECT_KEY_PATTERN = re.compile(r"^exams/([0-9a-fA-F-]+)\.pdf\Z")
PDF_MAGIC_HEADER = b"%PDF-"
DEFAULT_STREAM_CHUNK_SIZE = 64 * 1024  # 64 KiB


class StorageError(Exception):
    """Base domain exception for document storage failures."""


class InvalidObjectKeyError(StorageError):
    """Raised when an object key fails strict format or traversal validation."""


class ObjectNotFoundError(StorageError):
    """Raised when the requested object key does not exist in storage."""


class VersionNotFoundError(StorageError):
    """Raised when the requested version of an object does not exist."""


class InvalidDocumentError(StorageError):
    """Raised when an uploaded file fails PDF filename or header validation."""


class DocumentTooLargeError(StorageError):
    """Raised when an uploaded document exceeds MAX_FILE_SIZE_BYTES."""


def validate_object_key(object_key: str) -> str:
    """Validate object_key strictly and return the object directory identifier."""
    if not isinstance(object_key, str):
        raise InvalidObjectKeyError("Object key must be a string")
    match = OBJECT_KEY_PATTERN.fullmatch(object_key)
    if match is None:
        raise InvalidObjectKeyError(
            "Invalid object key format; expected 'exams/<uuid>.pdf'"
        )
    return match.group(1)


def validate_pdf_filename(filename: str | None) -> None:
    """Ensure the uploaded filename ends with a .pdf extension (case-insensitive)."""
    if not isinstance(filename, str):
        raise InvalidDocumentError("Uploaded file must have a .pdf filename")
    cleaned = filename.strip()
    if not cleaned or not cleaned.lower().endswith(".pdf"):
        raise InvalidDocumentError("Only .pdf files are accepted")


def validate_pdf_bytes(
    data: bytes, max_size_bytes: int = MAX_FILE_SIZE_BYTES
) -> None:
    """Validate PDF size limit, non-empty content, and %PDF- magic header."""
    if len(data) > max_size_bytes:
        raise DocumentTooLargeError("File exceeds 20 MB limit")
    if not data:
        raise InvalidDocumentError("Uploaded PDF file is empty")
    if not data.startswith(PDF_MAGIC_HEADER):
        raise InvalidDocumentError("Invalid PDF file: missing %PDF- header")


def _utc_timestamp_z() -> str:
    """Return current UTC timestamp in ISO-8601 format with trailing Z."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class StorageBackend(ABC):
    """Abstract storage driver isolating object versioning and streaming I/O."""

    @abstractmethod
    def create_object(self, data: bytes) -> dict[str, Any]:
        """Store version 1 of a new object and return version metadata."""

    @abstractmethod
    def add_version(self, object_key: str, data: bytes) -> dict[str, Any]:
        """Append a new immutable version for an existing object key."""

    @abstractmethod
    def get_versions(self, object_key: str) -> dict[str, Any]:
        """Return metadata and ascending version list for an existing object key."""

    @abstractmethod
    def open_version_stream(
        self, object_key: str, version: int | None = None
    ) -> tuple[Iterator[bytes], int, int]:
        """Open a byte stream for an object version.

        Returns:
            Tuple of (chunk_iterator, resolved_version, size_bytes).
        """


class LocalStorageBackend(StorageBackend):
    """Filesystem-backed versioned PDF storage rooted at STORAGE_DIR."""

    def __init__(
        self,
        root_dir: str | Path = STORAGE_DIR,
        chunk_size: int = DEFAULT_STREAM_CHUNK_SIZE,
    ) -> None:
        self.root_dir = Path(root_dir)
        self.exams_dir = self.root_dir / "exams"
        self._chunk_size = chunk_size
        self._locks_guard = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}

    def _get_key_lock(self, object_key: str) -> threading.Lock:
        # Normalize lock key case so Windows case-insensitive paths share one lock.
        lock_name = object_key.lower()
        with self._locks_guard:
            lock = self._key_locks.get(lock_name)
            if lock is None:
                lock = threading.Lock()
                self._key_locks[lock_name] = lock
            return lock

    def _resolve_object_dir(self, object_key: str) -> Path:
        object_id = validate_object_key(object_key)
        exams_root = self.exams_dir.resolve()
        object_dir = (exams_root / object_id).resolve()
        if object_dir.parent != exams_root:
            raise InvalidObjectKeyError("Invalid object key path")
        return object_dir

    @staticmethod
    def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(target_path.parent),
                prefix=f".{target_path.stem}_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(data)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, target_path)
        except Exception:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            raise

    @classmethod
    def _atomic_write_json(cls, target_path: Path, payload: dict[str, Any]) -> None:
        encoded = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        cls._atomic_write_bytes(target_path, encoded)

    @staticmethod
    def _read_metadata(object_dir: Path, object_key: str) -> dict[str, Any]:
        metadata_path = object_dir / "metadata.json"
        if not metadata_path.is_file():
            raise ObjectNotFoundError(f"Object not found: {object_key}")
        with metadata_path.open("r", encoding="utf-8") as meta_file:
            metadata = json.load(meta_file)
        if metadata.get("object_key") != object_key:
            raise ObjectNotFoundError(f"Object not found: {object_key}")
        return metadata

    def create_object(self, data: bytes) -> dict[str, Any]:
        object_id = uuid.uuid4().hex
        object_key = f"exams/{object_id}.pdf"
        object_dir = self._resolve_object_dir(object_key)
        uploaded_at = _utc_timestamp_z()
        size_bytes = len(data)
        version_record = {
            "version": 1,
            "uploaded_at": uploaded_at,
            "size_bytes": size_bytes,
        }
        metadata = {
            "object_key": object_key,
            "current_version": 1,
            "versions": [version_record],
        }

        with self._get_key_lock(object_key):
            self.exams_dir.mkdir(parents=True, exist_ok=True)
            object_dir.mkdir(exist_ok=False)
            try:
                self._atomic_write_bytes(object_dir / "v1.pdf", data)
                self._atomic_write_json(object_dir / "metadata.json", metadata)
            except Exception:
                shutil.rmtree(object_dir, ignore_errors=True)
                raise

        return {
            "object_key": object_key,
            "version": 1,
            "size_bytes": size_bytes,
            "uploaded_at": uploaded_at,
        }

    def add_version(self, object_key: str, data: bytes) -> dict[str, Any]:
        object_dir = self._resolve_object_dir(object_key)
        uploaded_at = _utc_timestamp_z()
        size_bytes = len(data)

        with self._get_key_lock(object_key):
            metadata = self._read_metadata(object_dir, object_key)
            existing_versions = sorted(
                metadata.get("versions", []),
                key=lambda entry: int(entry["version"]),
            )
            highest_existing = (
                int(existing_versions[-1]["version"]) if existing_versions else 0
            )
            current_version = max(int(metadata.get("current_version", 0)), highest_existing)
            next_version = current_version + 1
            version_path = object_dir / f"v{next_version}.pdf"
            if version_path.exists():
                raise StorageError(
                    f"Version file v{next_version}.pdf already exists for {object_key}"
                )

            new_entry = {
                "version": next_version,
                "uploaded_at": uploaded_at,
                "size_bytes": size_bytes,
            }
            updated_versions = [*existing_versions, new_entry]
            updated_metadata = {
                "object_key": metadata["object_key"],
                "current_version": next_version,
                "versions": updated_versions,
            }

            self._atomic_write_bytes(version_path, data)
            try:
                self._atomic_write_json(object_dir / "metadata.json", updated_metadata)
            except Exception:
                version_path.unlink(missing_ok=True)
                raise

        return {
            "object_key": metadata["object_key"],
            "version": next_version,
            "size_bytes": size_bytes,
            "uploaded_at": uploaded_at,
        }

    def get_versions(self, object_key: str) -> dict[str, Any]:
        object_dir = self._resolve_object_dir(object_key)
        with self._get_key_lock(object_key):
            metadata = self._read_metadata(object_dir, object_key)

        versions = sorted(
            metadata.get("versions", []),
            key=lambda entry: int(entry["version"]),
        )
        return {
            "object_key": metadata["object_key"],
            "current_version": int(metadata["current_version"]),
            "versions": [
                {
                    "version": int(entry["version"]),
                    "uploaded_at": str(entry["uploaded_at"]),
                    "size_bytes": int(entry["size_bytes"]),
                }
                for entry in versions
            ],
        }

    def open_version_stream(
        self, object_key: str, version: int | None = None
    ) -> tuple[Iterator[bytes], int, int]:
        object_dir = self._resolve_object_dir(object_key)
        with self._get_key_lock(object_key):
            metadata = self._read_metadata(object_dir, object_key)
            target_version = (
                int(metadata["current_version"]) if version is None else int(version)
            )
            known_versions = {
                int(entry["version"]) for entry in metadata.get("versions", [])
            }
            if target_version < 1 or target_version not in known_versions:
                raise VersionNotFoundError(
                    f"Version {target_version} not found for {object_key}"
                )

            version_path = object_dir / f"v{target_version}.pdf"
            if not version_path.is_file():
                raise VersionNotFoundError(
                    f"Version {target_version} file missing for {object_key}"
                )

            file_handle = version_path.open("rb")
            try:
                size_bytes = os.fstat(file_handle.fileno()).st_size
            except Exception:
                file_handle.close()
                raise

        def _iter_chunks() -> Iterator[bytes]:
            try:
                while True:
                    chunk = file_handle.read(self._chunk_size)
                    if not chunk:
                        break
                    yield chunk
            finally:
                file_handle.close()

        return _iter_chunks(), target_version, size_bytes
