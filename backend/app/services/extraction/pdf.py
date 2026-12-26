"""Safe PDF text extraction wrapper (PyMuPDF) with page caps and scanned-PDF OCR fallback."""

from dataclasses import dataclass
import math
from pathlib import Path

from app.services.normalization.text import normalize_text

try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:  # pragma: no cover - optional M4 dependency
    fitz = None  # type: ignore[assignment]

DEFAULT_MAX_PDF_PAGES = 25
DEFAULT_OCR_DPI = 200
DEFAULT_MAX_OCR_PIXELS = 25_000_000
DEFAULT_OCR_TIMEOUT_SECONDS = 20


class DocumentExtractionError(RuntimeError):
    """Raised when a document cannot be extracted or exceeds safety limits."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class PageText:
    page_number: int
    text: str
    used_ocr: bool = False


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    pages: tuple[PageText, ...]
    full_text: str
    truncated: bool
    method: str


def _render_page_png_bytes(page: object, *, dpi: int, max_pixels: int) -> bytes:
    rect = page.rect  # type: ignore[attr-defined]
    scale = dpi / 72.0
    est_pixels = (rect.width * scale) * (rect.height * scale)
    if est_pixels > max_pixels and est_pixels > 0:
        scale *= math.sqrt(max_pixels / est_pixels) * 0.95
    matrix = fitz.Matrix(scale, scale)
    pixmap = page.get_pixmap(matrix=matrix, alpha=False)  # type: ignore[attr-defined]
    if pixmap.width * pixmap.height > max_pixels:
        raise DocumentExtractionError(
            "IMAGE_TOO_LARGE",
            f"Rendered PDF page ({pixmap.width}x{pixmap.height}) exceeds OCR pixel limit.",
        )
    return pixmap.tobytes("png")


def extract_pdf_text(
    pdf_path: str | Path,
    *,
    max_pages: int = DEFAULT_MAX_PDF_PAGES,
    enable_ocr_fallback: bool = True,
    ocr_dpi: int = DEFAULT_OCR_DPI,
    max_pixels: int = DEFAULT_MAX_OCR_PIXELS,
    ocr_timeout_seconds: int = DEFAULT_OCR_TIMEOUT_SECONDS,
    tesseract_cmd: str | None = None,
) -> ExtractedDocument:
    """Extract normalized per-page text from a PDF, falling back to OCR for scanned pages."""
    path = Path(pdf_path)
    if not path.exists():
        raise DocumentExtractionError("FILE_NOT_FOUND", f"PDF file not found: {path.name}")

    header = path.read_bytes()[:12]
    if not header.startswith(b"%PDF-"):
        raise DocumentExtractionError("INVALID_PDF_SIGNATURE", "File is not a valid PDF document.")

    if fitz is None:
        raise DocumentExtractionError(
            "PDF_BACKEND_UNAVAILABLE",
            "PyMuPDF (fitz) is not installed. Install backend/requirements/ingestion.txt.",
        )

    pages: list[PageText] = []
    truncated = False
    used_ocr_fallback = False

    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise DocumentExtractionError(
            "CORRUPTED_PDF",
            f"PDF could not be opened or is corrupted: {exc}",
        ) from exc

    with doc:
        try:
            total_pages = len(doc)
        except Exception as exc:
            raise DocumentExtractionError(
                "CORRUPTED_PDF",
                f"PDF structure is invalid: {exc}",
            ) from exc

        if total_pages == 0:
            raise DocumentExtractionError("CORRUPTED_PDF", "PDF contains zero pages.")

        if total_pages > max_pages:
            truncated = True

        for index in range(min(total_pages, max_pages)):
            page = doc[index]
            try:
                raw_text = page.get_text("text") or ""
            except Exception as exc:
                raise DocumentExtractionError(
                    "CORRUPTED_PDF",
                    f"Failed reading text from PDF page {index + 1}: {exc}",
                ) from exc

            cleaned = normalize_text(raw_text)
            page_used_ocr = False

            if not cleaned and enable_ocr_fallback:
                from app.services.extraction.ocr import ocr_image_bytes

                png_bytes = _render_page_png_bytes(page, dpi=ocr_dpi, max_pixels=max_pixels)
                cleaned = ocr_image_bytes(
                    png_bytes,
                    max_pixels=max_pixels,
                    timeout_seconds=ocr_timeout_seconds,
                    tesseract_cmd=tesseract_cmd,
                )
                page_used_ocr = True
                used_ocr_fallback = True

            if cleaned:
                pages.append(
                    PageText(
                        page_number=index + 1,
                        text=cleaned,
                        used_ocr=page_used_ocr,
                    )
                )

    full_text = "\n\n".join(p.text for p in pages)
    method = "pymupdf+tesseract" if used_ocr_fallback else "pymupdf"
    return ExtractedDocument(
        pages=tuple(pages),
        full_text=full_text,
        truncated=truncated,
        method=method,
    )
