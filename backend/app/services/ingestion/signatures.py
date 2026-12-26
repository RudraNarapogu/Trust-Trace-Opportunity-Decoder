"""File signature (magic-byte) validation for uploaded PDFs and images.

Never trust file extensions or client-supplied Content-Type headers alone.
"""

from app.schemas.enums import InputType

MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),  # also checks bytes[8:12] == b"WEBP"
}


def detect_file_kind(header: bytes) -> str | None:
    """Detect supported file format from the leading magic bytes."""
    if not header:
        return None
    if header.startswith(b"%PDF-"):
        return "pdf"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return None


def validate_file_signature(header: bytes, input_type: InputType) -> str:
    """Verify magic bytes match the declared submission `input_type`.

    Returns the detected kind (`pdf`, `png`, `jpeg`, `webp`) or raises `ValueError`.
    """
    detected = detect_file_kind(header)
    if input_type == InputType.PDF:
        if detected != "pdf":
            raise ValueError(
                f"File content signature does not match PDF (detected: {detected or 'unknown'})."
            )
        return detected

    if input_type == InputType.IMAGE:
        if detected not in {"png", "jpeg", "webp"}:
            raise ValueError(
                f"File content signature does not match a supported image (detected: {detected or 'unknown'})."
            )
        return detected

    raise ValueError(f"Unsupported upload input_type: {input_type}")
