"""Real M11.1 integration tests using genuine PDF binaries and Tesseract OCR."""

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.config import settings
from app.database.session import get_db
from app.main import create_app
from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.providers import EvidenceCandidate, FixtureSearchProvider
from app.services.extraction.ocr import extract_image_text, ocr_available
from app.services.extraction.pdf import DocumentExtractionError, extract_pdf_text
from app.workers.runner import BackgroundTaskJobRunner, get_job_runner

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "m11"
PREFIX = settings.API_V1_PREFIX

requires_tesseract = pytest.mark.skipif(
    not ocr_available(),
    reason="Tesseract OCR executable not installed on this machine.",
)


def _official_provider() -> FixtureSearchProvider:
    return FixtureSearchProvider(
        [
            (
                "Example Technologies",
                [
                    EvidenceCandidate(
                        url="https://example.org/careers/ai-internship-2027",
                        title="AI Internship 2027 — Example Technologies",
                        snippet="Official announcement.",
                        content_text=(
                            "Organization: Example Technologies\n"
                            "Program: AI Internship 2027\n"
                            "Monthly stipend: INR 20,000\n"
                            "Duration: 3 months\n"
                            "Application fee: None (free to apply)\n"
                            "Deadline: 31 January 2027"
                        ),
                        source_type=SourceType.OFFICIAL,
                        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
                    )
                ],
            )
        ]
    )


def _make_real_client(
    test_db_factory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    app = create_app(initialize_database=False)

    def _override_db():
        db = test_db_factory()
        try:
            yield db
        finally:
            db.close()

    def _override_runner():
        # Real PDF and real OCR extractors (NO mocks!)
        return BackgroundTaskJobRunner(
            session_factory=test_db_factory,
            search_provider=_official_provider(),
            upload_dir=str(upload_dir),
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_job_runner] = _override_runner
    with TestClient(app) as client:
        yield client


def _claims_map(report: dict) -> dict[str, dict]:
    return {c["type"]: c for c in report["report_data"]["claims"]}


def test_real_text_pdf_end_to_end(
    test_db_factory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_bytes = (FIXTURE_DIR / "sample_opportunity.pdf").read_bytes()
    gen = _make_real_client(test_db_factory, tmp_path / "uploads", monkeypatch)
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "pdf"},
            files={"file": ("sample_opportunity.pdf", pdf_bytes, "application/pdf")},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        st = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert st["status"] == "completed"

        report = client.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert report["report_data"]["extraction_method"] == "pymupdf"
        assert report["verdict"] == "high_risk"

        cmap = _claims_map(report)
        assert cmap["organization"]["submitted_value"] == "Example Technologies"
        assert cmap["stipend"]["structured_value"]["amount"] == 30000
        assert cmap["stipend"]["truth_status"] == "contradicted"
        assert cmap["deadline"]["submitted_value"] == "2027-01-31"
    finally:
        gen.close()


@requires_tesseract
def test_real_png_ocr_end_to_end(
    test_db_factory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    png_bytes = (FIXTURE_DIR / "sample_opportunity.png").read_bytes()
    gen = _make_real_client(test_db_factory, tmp_path / "uploads", monkeypatch)
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "image"},
            files={"file": ("sample_opportunity.png", png_bytes, "image/png")},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        st = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert st["status"] == "completed"

        report = client.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert report["report_data"]["extraction_method"] == "tesseract"
        assert report["verdict"] == "high_risk"

        cmap = _claims_map(report)
        assert cmap["organization"]["submitted_value"] == "Example Technologies"
        assert cmap["stipend"]["structured_value"]["amount"] == 30000
        assert cmap["stipend"]["truth_status"] == "contradicted"
        assert cmap["deadline"]["submitted_value"] == "2027-01-31"
    finally:
        gen.close()


@requires_tesseract
def test_scanned_pdf_invokes_ocr_fallback_end_to_end(
    test_db_factory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_bytes = (FIXTURE_DIR / "scanned_opportunity.pdf").read_bytes()
    gen = _make_real_client(test_db_factory, tmp_path / "uploads", monkeypatch)
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "pdf"},
            files={"file": ("scanned_opportunity.pdf", pdf_bytes, "application/pdf")},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        st = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert st["status"] == "completed"

        report = client.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert report["report_data"]["extraction_method"] == "pymupdf+tesseract"
        assert report["verdict"] == "high_risk"

        cmap = _claims_map(report)
        assert cmap["organization"]["submitted_value"] == "Example Technologies"
        assert cmap["stipend"]["structured_value"]["amount"] == 30000
        assert cmap["deadline"]["submitted_value"] == "2027-01-31"
    finally:
        gen.close()


def test_corrupted_pdf_and_unsupported_png_fail_safely(
    test_db_factory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corrupted_bytes = (FIXTURE_DIR / "corrupted.pdf").read_bytes()
    unsupported_bytes = (FIXTURE_DIR / "unsupported.png").read_bytes()

    gen = _make_real_client(test_db_factory, tmp_path / "uploads", monkeypatch)
    client = next(gen)
    try:
        # Unsupported PNG rejected at upload signature check
        bad_png = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "image"},
            files={"file": ("unsupported.png", unsupported_bytes, "image/png")},
        )
        assert bad_png.status_code == 415
        assert bad_png.json()["error"]["code"] == "INVALID_FILE_SIGNATURE"

        # Corrupted PDF passes %PDF- header, fails safely in PyMuPDF parser
        pdf_resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "pdf"},
            files={"file": ("corrupted.pdf", corrupted_bytes, "application/pdf")},
        )
        assert pdf_resp.status_code == 202
        sid = pdf_resp.json()["submission_id"]

        st = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert st["status"] == "failed"
        assert st["job_status"] == "failed"
        assert "CORRUPTED_PDF" in (st["error_message"] or "")
        assert client.get(f"{PREFIX}/submissions/{sid}/report").status_code == 404
    finally:
        gen.close()


@requires_tesseract
def test_ocr_image_size_limit_and_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sample_png = FIXTURE_DIR / "sample_opportunity.png"

    # Pixel cap triggers IMAGE_TOO_LARGE
    with pytest.raises(DocumentExtractionError) as size_exc:
        extract_image_text(sample_png, max_pixels=1000)
    assert size_exc.value.code == "IMAGE_TOO_LARGE"

    # Timeout triggers OCR_TIMEOUT
    import pytesseract

    def _simulate_timeout(*_args, **_kwargs):
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(pytesseract, "image_to_string", _simulate_timeout)
    with pytest.raises(DocumentExtractionError) as timeout_exc:
        extract_image_text(sample_png, timeout_seconds=1)
    assert timeout_exc.value.code == "OCR_TIMEOUT"

    # Real corrupt PNG binary triggers CORRUPTED_IMAGE
    bad_real_png = tmp_path / "corrupt_body.png"
    bad_real_png.write_bytes(b"\x89PNG\r\n\x1a\nCORRUPT")
    with pytest.raises(DocumentExtractionError) as corrupt_exc:
        extract_image_text(bad_real_png)
    assert corrupt_exc.value.code == "CORRUPTED_IMAGE"
