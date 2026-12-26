"""End-to-end offline tests covering M4 signatures and M5–M10 verification engine."""

from datetime import date
import json
from pathlib import Path

import pytest

from app.schemas.enums import InputType
from app.services.extraction.pdf import DocumentExtractionError, extract_pdf_text
from app.services.ingestion.signatures import detect_file_kind, validate_file_signature
from app.services.pipeline import verify_announcement


def test_magic_byte_signature_validation() -> None:
    assert validate_file_signature(b"%PDF-1.7\n...", InputType.PDF) == "pdf"
    assert validate_file_signature(b"\x89PNG\r\n\x1a\nrest", InputType.IMAGE) == "png"
    assert validate_file_signature(b"\xff\xd8\xff\xe0rest", InputType.IMAGE) == "jpeg"
    assert validate_file_signature(b"RIFF\x00\x00\x00\x00WEBP", InputType.IMAGE) == "webp"
    assert detect_file_kind(b"MZ\x90\x00") is None

    with pytest.raises(ValueError):
        validate_file_signature(b"MZ\x90\x00fake-exe", InputType.PDF)

    with pytest.raises(ValueError):
        validate_file_signature(b"%PDF-1.7", InputType.IMAGE)


def test_pdf_rejects_spoofed_signature(tmp_path: Path) -> None:
    bad = tmp_path / "fake.pdf"
    bad.write_bytes(b"not a real pdf")
    with pytest.raises(DocumentExtractionError) as exc_info:
        extract_pdf_text(bad)
    assert exc_info.value.code == "INVALID_PDF_SIGNATURE"


def test_sparse_announcement_never_marked_high_risk() -> None:
    report = verify_announcement(
        "Company: Unknown Local Club\nRole: Student Volunteer\nDuration: 2 months",
        reference_date=date(2026, 12, 26),
    )
    assert report["verdict"] == "insufficient_evidence"
    assert report["risk_score"] == 0
    assert report["evidence_confidence"] == 0.0


def test_eval_dataset_all_cases_pass() -> None:
    from scripts.evaluate import run_evaluation

    metrics = run_evaluation()
    assert metrics["total_cases"] >= 18
    assert metrics["citation_violations"] == 0
    assert metrics["strict_fpr"] == 0.0
    assert metrics["strict_fnr"] == 0.0
    assert metrics["missed_detection_fnr"] == 0.0
    assert metrics["exact_field_value_accuracy"] == 1.0
    assert "confusion_matrix" in metrics
    assert "per_category_accuracy" in metrics
    assert "inconclusive_legit_rate" in metrics
    assert all(row["ok"] for row in metrics["cases"])
