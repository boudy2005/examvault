"""FastAPI internal service for versioned PDF document storage and streaming."""

import asyncio
from fastapi import Depends, FastAPI, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from config import MAX_FILE_SIZE_BYTES, PORT, STORAGE_DIR
from storage import (
    DocumentTooLargeError,
    InvalidDocumentError,
    InvalidObjectKeyError,
    LocalStorageBackend,
    ObjectNotFoundError,
    StorageBackend,
    StorageError,
    VersionNotFoundError,
    validate_object_key,
    validate_pdf_bytes,
    validate_pdf_filename,
)

READ_CHUNK_SIZE = 1024 * 1024  # 1 MiB
_EXCEPTION_STATUS_MAP: tuple[tuple[type[StorageError], int], ...] = (
    (InvalidObjectKeyError, 400),
    (InvalidDocumentError, 400),
    (DocumentTooLargeError, 413),
    (ObjectNotFoundError, 404),
    (VersionNotFoundError, 404),
)


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    service: str


class ObjectUploadResponse(BaseModel):
    """Metadata returned after creating or updating a versioned object."""

    object_key: str
    version: int
    size_bytes: int
    uploaded_at: str


class VersionEntry(BaseModel):
    """Metadata for a single immutable document version."""

    version: int
    uploaded_at: str
    size_bytes: int


class ObjectVersionsResponse(BaseModel):
    """Full version history payload for an object."""

    object_key: str
    current_version: int
    versions: list[VersionEntry]


async def _read_validated_pdf(file: UploadFile) -> bytes:
    """Read an uploaded PDF in bounded chunks and enforce extension, size, and header."""
    validate_pdf_filename(file.filename)
    chunks: list[bytes] = []
    total_read = 0

    try:
        while True:
            remaining = (MAX_FILE_SIZE_BYTES + 1) - total_read
            if remaining <= 0:
                break
            chunk = await file.read(min(READ_CHUNK_SIZE, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            total_read += len(chunk)
            if total_read > MAX_FILE_SIZE_BYTES:
                raise DocumentTooLargeError("File exceeds 20 MB limit")
    finally:
        await file.close()

    data = b"".join(chunks)
    validate_pdf_bytes(data, max_size_bytes=MAX_FILE_SIZE_BYTES)
    return data


def _register_exception_handlers(application: FastAPI) -> None:
    """Map domain storage and document exceptions to clean HTTP responses."""
    for exc_type, status_code in _EXCEPTION_STATUS_MAP:

        def _make_handler(code: int):
            async def _handler(_request: Request, exc: Exception) -> JSONResponse:
                return JSONResponse(status_code=code, content={"detail": str(exc)})

            return _handler

        application.add_exception_handler(exc_type, _make_handler(status_code))


def create_app(storage_backend: StorageBackend | None = None) -> FastAPI:
    """Create the FastAPI application wired to a StorageBackend implementation."""
    application = FastAPI(title="ExamVault Document Service", version="1.0.0")
    application.state.storage = storage_backend or LocalStorageBackend(STORAGE_DIR)
    _register_exception_handlers(application)

    def get_storage(request: Request) -> StorageBackend:
        return request.app.state.storage

    @application.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service="document-service")

    @application.post(
        "/objects",
        status_code=201,
        response_model=ObjectUploadResponse,
    )
    async def create_object(
        file: UploadFile = File(...),
        storage: StorageBackend = Depends(get_storage),
    ) -> dict:
        data = await _read_validated_pdf(file)
        return await asyncio.to_thread(storage.create_object, data)

    @application.put(
        "/objects",
        status_code=200,
        response_model=ObjectUploadResponse,
    )
    async def upload_object_version(
        key: str = Query(...),
        file: UploadFile = File(...),
        storage: StorageBackend = Depends(get_storage),
    ) -> dict:
        validate_object_key(key)
        data = await _read_validated_pdf(file)
        return await asyncio.to_thread(storage.add_version, key, data)

    @application.get(
        "/objects/versions",
        status_code=200,
        response_model=ObjectVersionsResponse,
    )
    async def list_object_versions(
        key: str = Query(...),
        storage: StorageBackend = Depends(get_storage),
    ) -> dict:
        return await asyncio.to_thread(storage.get_versions, key)

    @application.get("/objects/download")
    async def download_object(
        key: str = Query(...),
        version: int | None = Query(default=None, ge=1),
        storage: StorageBackend = Depends(get_storage),
    ) -> StreamingResponse:
        stream, resolved_version, size_bytes = await asyncio.to_thread(
            storage.open_version_stream, key, version
        )
        headers = {
            "X-Document-Version": str(resolved_version),
            "Content-Length": str(size_bytes),
        }
        return StreamingResponse(
            stream,
            media_type="application/pdf",
            headers=headers,
        )

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
