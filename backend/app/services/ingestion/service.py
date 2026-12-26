"""Validation and storage helpers for incoming text, URL, PDF, and image submissions."""

import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile, status

from app.config import settings
from app.core.exceptions import TrustTraceError
from app.core.security import SSRFValidationError, validate_url_syntax
from app.schemas.enums import InputType
from app.services.ingestion.signatures import validate_file_signature

# Initial allow-lists; M4 adds strict magic-byte inspection for uploads.
ALLOWED_UPLOAD_EXTENSIONS: dict[InputType, set[str]] = {
    InputType.PDF: {".pdf"},
    InputType.IMAGE: {".png", ".jpg", ".jpeg", ".webp"},
}
CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB


def sha256_text(text: str) -> str:
    """Compute SHA-256 hex digest of normalized UTF-8 text."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def validate_submission_url(raw_url: str) -> str:
    """Validate URL syntax and block direct private/metadata targets at submission time.

    Full DNS resolution and per-hop redirect validation happen inside SafeURLFetcher
    during asynchronous processing.
    """
    try:
        cleaned, _scheme, _hostname, _port = validate_url_syntax(raw_url)
    except SSRFValidationError as exc:
        raise TrustTraceError(
            code="INVALID_URL" if exc.code in {"EMPTY_URL", "DISALLOWED_SCHEME", "EMPTY_HOST", "INVALID_HOST", "INVALID_PORT"} else "UNSAFE_URL",
            message=exc.message,
            status_code=422,
            details={"reason": exc.code},
        ) from exc
    return cleaned


async def save_upload_safely(
    upload: UploadFile,
    input_type: InputType,
    upload_dir: str | None = None,
    max_size_mb: int | None = None,
) -> tuple[str, str]:
    """Stream an uploaded file to disk under a generated UUID filename.

    Returns `(relative_storage_path, sha256_hex)`.
    """
    filename = upload.filename or ""
    suffix = Path(filename).suffix.lower()
    allowed_exts = ALLOWED_UPLOAD_EXTENSIONS.get(input_type, set())
    if suffix not in allowed_exts:
        raise TrustTraceError(
            code="UNSUPPORTED_FILE_TYPE",
            message=f"File extension '{suffix or '(none)'}' is not allowed for input_type '{input_type.value}'.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            details={"allowed_extensions": sorted(allowed_exts)},
        )

    base_dir = Path(upload_dir or settings.UPLOAD_DIR).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{suffix}"
    target_path = (base_dir / stored_name).resolve()

    # Defense-in-depth against path traversal.
    if base_dir not in target_path.parents:
        raise TrustTraceError(
            code="INVALID_UPLOAD_PATH",
            message="Rejected invalid upload destination.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    max_bytes = (max_size_mb or settings.MAX_UPLOAD_SIZE_MB) * 1024 * 1024
    digest = hashlib.sha256()
    bytes_written = 0
    header_checked = False

    try:
        with target_path.open("wb") as handle:
            while True:
                chunk = await upload.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                if not header_checked:
                    try:
                        validate_file_signature(chunk[:16], input_type)
                    except ValueError as exc:
                        raise TrustTraceError(
                            code="INVALID_FILE_SIGNATURE",
                            message=str(exc),
                            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                        ) from exc
                    header_checked = True
                bytes_written += len(chunk)
                if bytes_written > max_bytes:
                    raise TrustTraceError(
                        code="FILE_TOO_LARGE",
                        message=f"Uploaded file exceeds the {max_size_mb or settings.MAX_UPLOAD_SIZE_MB} MB limit.",
                        status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
                    )
                digest.update(chunk)
                handle.write(chunk)
    except Exception:
        if target_path.exists():
            target_path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()

    if bytes_written == 0:
        target_path.unlink(missing_ok=True)
        raise TrustTraceError(
            code="EMPTY_FILE",
            message="Uploaded file is empty.",
            status_code=422,
        )

    return stored_name, digest.hexdigest()
