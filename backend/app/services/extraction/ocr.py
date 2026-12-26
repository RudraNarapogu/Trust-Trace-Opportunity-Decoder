"""Safe image OCR extraction wrapper (Pillow + Tesseract) with pixel and timeout caps."""

from io import BytesIO
import os
from pathlib import Path
import shutil

from app.services.extraction.pdf import DocumentExtractionError, ExtractedDocument, PageText
from app.services.ingestion.signatures import detect_file_kind
from app.services.normalization.text import normalize_text

try:
    from PIL import Image, UnidentifiedImageError
except ImportError:  # pragma: no cover - optional M4 dependency
    Image = None  # type: ignore[assignment]
    UnidentifiedImageError = OSError  # type: ignore[assignment,misc]

try:
    import pytesseract
except ImportError:  # pragma: no cover - optional M4 dependency
    pytesseract = None  # type: ignore[assignment]

DEFAULT_MAX_IMAGE_PIXELS = 25_000_000  # ~5000x5000 decompression-bomb guard
DEFAULT_OCR_TIMEOUT_SECONDS = 20
_WINDOWS_TESSERACT_PATHS: tuple[str, ...] = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def resolve_tesseract_cmd(explicit_cmd: str | None = None) -> str | None:
    """Locate the native Tesseract binary across env, PATH, and standard Windows dirs."""
    candidates = [
        explicit_cmd,
        os.environ.get("TESSERACT_CMD"),
        shutil.which("tesseract"),
        *_WINDOWS_TESSERACT_PATHS,
    ]
    for candidate in candidates:
        if not candidate:
            continue
        if Path(candidate).is_file():
            return str(Path(candidate))
        found = shutil.which(candidate)
        if found:
            return found
    return None


def ocr_available(explicit_cmd: str | None = None) -> bool:
    """Return True when Pillow, pytesseract, and the native Tesseract binary are usable."""
    return (
        Image is not None
        and pytesseract is not None
        and resolve_tesseract_cmd(explicit_cmd) is not None
    )


def ocr_pil_image(
    img: object,
    *,
    max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
    timeout_seconds: int = DEFAULT_OCR_TIMEOUT_SECONDS,
    tesseract_cmd: str | None = None,
) -> str:
    """Run Tesseract OCR on an already-opened PIL Image with safety limits."""
    if Image is None or pytesseract is None:
        raise DocumentExtractionError(
            "OCR_BACKEND_UNAVAILABLE",
            "Pillow and pytesseract are required for OCR. Install them before processing images.",
        )

    binary = resolve_tesseract_cmd(tesseract_cmd)
    if binary is None:
        raise DocumentExtractionError(
            "TESSERACT_BINARY_MISSING",
            "Native Tesseract-OCR executable was not found. Install UB-Mannheim Tesseract for Windows.",
        )

    width, height = img.size  # type: ignore[attr-defined]
    if width <= 0 or height <= 0:
        raise DocumentExtractionError("CORRUPTED_IMAGE", "Image has invalid dimensions.")
    if width * height > max_pixels:
        raise DocumentExtractionError(
            "IMAGE_TOO_LARGE",
            f"Image dimensions ({width}x{height}) exceed safety limit of {max_pixels} pixels.",
        )

    pytesseract.pytesseract.tesseract_cmd = binary
    try:
        raw_text = pytesseract.image_to_string(img, timeout=timeout_seconds) or ""
    except RuntimeError as exc:
        if "timeout" in str(exc).lower():
            raise DocumentExtractionError(
                "OCR_TIMEOUT",
                f"Tesseract OCR timed out after {timeout_seconds}s.",
            ) from exc
        raise DocumentExtractionError("OCR_FAILED", f"Tesseract OCR failed: {exc}") from exc
    except pytesseract.TesseractError as exc:
        raise DocumentExtractionError("OCR_FAILED", f"Tesseract OCR error: {exc}") from exc

    return normalize_text(raw_text)


def ocr_image_bytes(
    data: bytes,
    *,
    max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
    timeout_seconds: int = DEFAULT_OCR_TIMEOUT_SECONDS,
    tesseract_cmd: str | None = None,
) -> str:
    """Decode raw image bytes safely and run Tesseract OCR."""
    if Image is None or pytesseract is None:
        raise DocumentExtractionError(
            "OCR_BACKEND_UNAVAILABLE",
            "Pillow and pytesseract are required for OCR. Install them before processing images.",
        )

    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(BytesIO(data)) as img:
            width, height = img.size
            if width * height > max_pixels:
                raise DocumentExtractionError(
                    "IMAGE_TOO_LARGE",
                    f"Image dimensions ({width}x{height}) exceed safety limit of {max_pixels} pixels.",
                )
            rgb = img.convert("RGB")
            return ocr_pil_image(
                rgb,
                max_pixels=max_pixels,
                timeout_seconds=timeout_seconds,
                tesseract_cmd=tesseract_cmd,
            )
    except DocumentExtractionError:
        raise
    except Image.DecompressionBombError as exc:
        raise DocumentExtractionError(
            "IMAGE_TOO_LARGE",
            f"Image exceeds decompression-bomb safety limit: {exc}",
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise DocumentExtractionError(
            "CORRUPTED_IMAGE",
            f"Image could not be decoded safely: {exc}",
        ) from exc


def extract_image_text(
    image_path: str | Path,
    *,
    max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
    timeout_seconds: int = DEFAULT_OCR_TIMEOUT_SECONDS,
    tesseract_cmd: str | None = None,
) -> ExtractedDocument:
    """Run OCR on an image file with signature, decompression-bomb, and timeout guards."""
    path = Path(image_path)
    if not path.exists():
        raise DocumentExtractionError("FILE_NOT_FOUND", f"Image file not found: {path.name}")

    raw_bytes = path.read_bytes()
    detected = detect_file_kind(raw_bytes[:16])
    if detected not in {"png", "jpeg", "webp"}:
        raise DocumentExtractionError(
            "INVALID_IMAGE_SIGNATURE",
            f"File is not a supported image (detected: {detected or 'unknown'}).",
        )

    cleaned = ocr_image_bytes(
        raw_bytes,
        max_pixels=max_pixels,
        timeout_seconds=timeout_seconds,
        tesseract_cmd=tesseract_cmd,
    )
    pages = (PageText(page_number=1, text=cleaned),) if cleaned else ()
    return ExtractedDocument(
        pages=pages,
        full_text=cleaned,
        truncated=False,
        method="tesseract",
    )
