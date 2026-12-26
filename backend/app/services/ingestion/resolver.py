"""Unified content resolution for text, URL, PDF, and image submissions.

Ensures extraction failures and empty extracted content always raise
`ExtractionFailedError` so workers can never mark a failed extraction as
a completed verification.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.security import SSRFValidationError
from app.schemas.enums import InputType
from app.services.extraction.html import ExtractedHTML, extract_html_content
from app.services.extraction.ocr import extract_image_text
from app.services.extraction.pdf import (
    DocumentExtractionError,
    ExtractedDocument,
    extract_pdf_text,
)
from app.services.ingestion.fetcher import FetchedPage, SafeURLFetcher
from app.services.normalization.text import normalize_text

PDFExtractor = Callable[[Path], ExtractedDocument]
OCRExtractor = Callable[[Path], ExtractedDocument]


class ExtractionFailedError(RuntimeError):
    """Raised when submission content cannot be safely fetched or extracted."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ResolvedSubmissionContent:
    """Normalized text plus provenance produced from a submission."""

    text: str
    method: str
    source_url: str | None = None
    fetched_page: FetchedPage | None = None
    extracted_html: ExtractedHTML | None = None
    extracted_document: ExtractedDocument | None = None


def _resolve_safe_upload_path(file_path: str | None, upload_dir: str | None) -> Path:
    if not file_path:
        raise ExtractionFailedError("MISSING_FILE_PATH", "Submission has no stored file path.")
    base_dir = Path(upload_dir or "uploads").resolve()
    target = (base_dir / file_path).resolve()
    if base_dir not in target.parents:
        raise ExtractionFailedError("INVALID_FILE_PATH", "Rejected unsafe stored file path.")
    if not target.exists():
        raise ExtractionFailedError("FILE_NOT_FOUND", f"Stored upload '{file_path}' was not found.")
    return target


def resolve_submission_content(
    *,
    input_type: InputType,
    original_text: str | None = None,
    original_url: str | None = None,
    file_path: str | None = None,
    upload_dir: str | None = None,
    fetcher: SafeURLFetcher | None = None,
    pdf_extractor: PDFExtractor | None = None,
    ocr_extractor: OCRExtractor | None = None,
) -> ResolvedSubmissionContent:
    """Resolve raw submission input into non-empty normalized text or raise."""
    if input_type == InputType.TEXT:
        cleaned = normalize_text(original_text or "")
        if not cleaned:
            raise ExtractionFailedError("EMPTY_EXTRACTED_TEXT", "Submitted text is empty.")
        return ResolvedSubmissionContent(text=cleaned, method="direct_text")

    if input_type == InputType.URL:
        if not original_url or not original_url.strip():
            raise ExtractionFailedError("MISSING_URL", "URL submission is missing original_url.")
        active_fetcher = fetcher or SafeURLFetcher()
        try:
            page = active_fetcher.fetch(original_url)
        except SSRFValidationError as exc:
            raise ExtractionFailedError(exc.code, exc.message) from exc
        except Exception as exc:
            raise ExtractionFailedError(
                "URL_FETCH_FAILED",
                f"Failed to fetch URL '{original_url}': {exc}",
            ) from exc

        if not page.is_success:
            raise ExtractionFailedError(
                "FETCH_HTTP_ERROR",
                f"Target URL returned non-success HTTP status {page.http_status}.",
            )

        extracted_html = extract_html_content(
            page.body_bytes,
            base_url=page.final_url,
            charset=page.charset,
        )
        parts = [p for p in [extracted_html.title, extracted_html.text] if p]
        cleaned = normalize_text("\n".join(parts))
        if not cleaned:
            raise ExtractionFailedError(
                "EMPTY_EXTRACTED_TEXT",
                "Fetched webpage contained no readable text.",
            )
        return ResolvedSubmissionContent(
            text=cleaned,
            method="safe_url_fetch_html",
            source_url=page.final_url,
            fetched_page=page,
            extracted_html=extracted_html,
        )

    if input_type == InputType.PDF:
        target = _resolve_safe_upload_path(file_path, upload_dir)
        extractor = pdf_extractor or extract_pdf_text
        try:
            doc = extractor(target)
        except DocumentExtractionError as exc:
            raise ExtractionFailedError(exc.code, exc.message) from exc
        cleaned = normalize_text(doc.full_text)
        if not cleaned:
            raise ExtractionFailedError(
                "EMPTY_EXTRACTED_TEXT",
                "PDF extraction produced no readable text.",
            )
        return ResolvedSubmissionContent(
            text=cleaned,
            method=doc.method,
            extracted_document=doc,
        )

    if input_type == InputType.IMAGE:
        target = _resolve_safe_upload_path(file_path, upload_dir)
        extractor = ocr_extractor or extract_image_text
        try:
            doc = extractor(target)
        except DocumentExtractionError as exc:
            raise ExtractionFailedError(exc.code, exc.message) from exc
        cleaned = normalize_text(doc.full_text)
        if not cleaned:
            raise ExtractionFailedError(
                "EMPTY_EXTRACTED_TEXT",
                "OCR extraction produced no readable text.",
            )
        return ResolvedSubmissionContent(
            text=cleaned,
            method=doc.method,
            extracted_document=doc,
        )

    raise ExtractionFailedError(
        "UNSUPPORTED_INPUT_TYPE",
        f"Unsupported input_type: {input_type}",
    )
