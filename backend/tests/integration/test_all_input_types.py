"""Integration tests covering all 8 TrustTrace acceptance criteria."""

from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database.session import get_db
from app.main import create_app
from app.models.claim import Claim
from app.models.domain_observation import DomainObservation
from app.models.evidence import EvidenceItem
from app.models.report import Report
from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.providers import EvidenceCandidate, FixtureSearchProvider
from app.services.extraction.pdf import DocumentExtractionError, ExtractedDocument, PageText
from app.services.ingestion.fetcher import SafeURLFetcher
from app.workers.runner import BackgroundTaskJobRunner, get_job_runner

PREFIX = settings.API_V1_PREFIX

SAMPLE_ANNOUNCEMENT = (
    "Company: Example Technologies\n"
    "Program: AI Internship 2027\n"
    "Stipend: ₹30,000/month\n"
    "Duration: 3 months\n"
    "Registration fee: ₹499\n"
    "Deadline: 31 January 2027\n"
    "Application: http://example-careers.in/apply"
)

OFFICIAL_HTML = (
    "<html><head><title>AI Internship 2027</title></head><body>"
    "<p>Organization: Example Technologies</p>"
    "<p>Program: AI Internship 2027</p>"
    "<p>Monthly stipend: INR 20,000</p>"
    "<p>Duration: 3 months</p>"
    "<p>Application fee: None (free to apply)</p>"
    "<p>Deadline: 31 January 2027</p>"
    "</body></html>"
).encode("utf-8")


def _make_evidence_provider(stipend_text: str = "INR 20,000") -> FixtureSearchProvider:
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
                            f"Organization: Example Technologies\n"
                            f"Program: AI Internship 2027\n"
                            f"Monthly stipend: {stipend_text}\n"
                            f"Duration: 3 months\n"
                            f"Application fee: None (free to apply)\n"
                            f"Deadline: 31 January 2027"
                        ),
                        source_type=SourceType.OFFICIAL,
                        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
                    )
                ],
            )
        ]
    )


def _build_client(
    test_db_factory: sessionmaker[Session],
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    search_provider: FixtureSearchProvider | None = None,
    fetcher: SafeURLFetcher | None = None,
    pdf_extractor=None,
    ocr_extractor=None,
) -> Generator[TestClient, None, None]:
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    app = create_app(initialize_database=False)

    def _override_db() -> Generator[Session, None, None]:
        db = test_db_factory()
        try:
            yield db
        finally:
            db.close()

    def _override_runner() -> BackgroundTaskJobRunner:
        return BackgroundTaskJobRunner(
            session_factory=test_db_factory,
            search_provider=search_provider,
            fetcher=fetcher,
            pdf_extractor=pdf_extractor,
            ocr_extractor=ocr_extractor,
            upload_dir=str(upload_dir),
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_job_runner] = _override_runner
    with TestClient(app) as client:
        yield client


def _make_mock_fetcher(handler) -> SafeURLFetcher:
    return SafeURLFetcher(
        resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(handler),
    )


def test_text_submission_generates_report(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _build_client(
        test_db_factory,
        tmp_path / "uploads",
        monkeypatch,
        search_provider=_make_evidence_provider(),
    )
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "text", "text": SAMPLE_ANNOUNCEMENT},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        status_data = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert status_data["status"] == "completed"
        assert status_data["job_status"] == "succeeded"

        report = client.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert report["version"] == 1
        assert report["verdict"] == "high_risk"
        assert report["report_data"]["extraction_method"] == "direct_text"
    finally:
        gen.close()


def test_url_submission_fetches_and_generates_report(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://example.org/ai":
            return httpx.Response(302, headers={"Location": "/careers/ai-2027"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=OFFICIAL_HTML,
        )

    gen = _build_client(
        test_db_factory,
        tmp_path / "uploads",
        monkeypatch,
        search_provider=_make_evidence_provider(),
        fetcher=_make_mock_fetcher(handler),
    )
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "url", "url": "https://example.org/ai"},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        status_data = client.get(f"{PREFIX}/submissions/{sid}/status").json()
        assert status_data["status"] == "completed"

        report = client.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert report["verdict"] == "supported"
        assert report["report_data"]["extraction_method"] == "safe_url_fetch_html"

        db = test_db_factory()
        try:
            obs = db.execute(select(DomainObservation)).scalars().all()
            assert len(obs) == 1
            assert obs[0].http_status == 200
            assert obs[0].redirect_chain == ["https://example.org/ai"]
        finally:
            db.close()
    finally:
        gen.close()


def test_pdf_submission_extracts_text_and_generates_report(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_pdf(_path: Path) -> ExtractedDocument:
        return ExtractedDocument(
            pages=(PageText(page_number=1, text=SAMPLE_ANNOUNCEMENT),),
            full_text=SAMPLE_ANNOUNCEMENT,
            truncated=False,
            method="pymupdf",
        )

    gen = _build_client(
        test_db_factory,
        tmp_path / "uploads",
        monkeypatch,
        search_provider=_make_evidence_provider(),
        pdf_extractor=fake_pdf,
    )
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "pdf"},
            files={"file": ("intern.pdf", b"%PDF-1.7 sample", "application/pdf")},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        report = client.get(f"{PREFIX}/submissions/{sid}/report")
        assert report.status_code == 200
        assert report.json()["verdict"] == "high_risk"
        assert report.json()["report_data"]["extraction_method"] == "pymupdf"
    finally:
        gen.close()


def test_image_submission_performs_ocr_and_generates_report(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_ocr(_path: Path) -> ExtractedDocument:
        return ExtractedDocument(
            pages=(PageText(page_number=1, text=SAMPLE_ANNOUNCEMENT),),
            full_text=SAMPLE_ANNOUNCEMENT,
            truncated=False,
            method="tesseract",
        )

    gen = _build_client(
        test_db_factory,
        tmp_path / "uploads",
        monkeypatch,
        search_provider=_make_evidence_provider(),
        ocr_extractor=fake_ocr,
    )
    client = next(gen)
    try:
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "image"},
            files={"file": ("poster.png", b"\x89PNG\r\n\x1a\nfake-png-body", "image/png")},
        )
        assert resp.status_code == 202
        sid = resp.json()["submission_id"]

        report = client.get(f"{PREFIX}/submissions/{sid}/report")
        assert report.status_code == 200
        assert report.json()["verdict"] == "high_risk"
        assert report.json()["report_data"]["extraction_method"] == "tesseract"
    finally:
        gen.close()


def test_empty_and_unsupported_submissions_fail_correctly(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _build_client(test_db_factory, tmp_path / "uploads", monkeypatch)
    client = next(gen)
    try:
        assert client.post(f"{PREFIX}/submissions", data={"input_type": "text", "text": "   "}).status_code == 422
        assert client.post(f"{PREFIX}/submissions", data={"input_type": "video"}).status_code == 422
        assert client.post(f"{PREFIX}/submissions", data={"input_type": "url", "url": "http://127.0.0.1/"}).status_code == 422
        assert client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "pdf"},
            files={"file": ("empty.pdf", b"", "application/pdf")},
        ).status_code == 422
        assert client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "image"},
            files={"file": ("bad.png", b"MZ\x90\x00not-png", "image/png")},
        ).status_code == 415
    finally:
        gen.close()


def test_failed_extraction_never_marks_completed_or_succeeded(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_pdf(_path: Path) -> ExtractedDocument:
        raise DocumentExtractionError("PDF_BACKEND_UNAVAILABLE", "PyMuPDF missing")

    def empty_ocr(_path: Path) -> ExtractedDocument:
        return ExtractedDocument(pages=(), full_text="   ", truncated=False, method="tesseract")

    gen = _build_client(
        test_db_factory,
        tmp_path / "uploads",
        monkeypatch,
        fetcher=_make_mock_fetcher(lambda _r: httpx.Response(404, headers={"content-type": "text/html"}, content=b"<p>nope</p>")),
        pdf_extractor=failing_pdf,
        ocr_extractor=empty_ocr,
    )
    client = next(gen)
    try:
        url_id = client.post(f"{PREFIX}/submissions", data={"input_type": "url", "url": "https://example.org/missing"}).json()["submission_id"]
        pdf_id = client.post(f"{PREFIX}/submissions", data={"input_type": "pdf"}, files={"file": ("a.pdf", b"%PDF-1.7", "application/pdf")}).json()["submission_id"]
        img_id = client.post(f"{PREFIX}/submissions", data={"input_type": "image"}, files={"file": ("a.png", b"\x89PNG\r\n\x1a\nbody", "image/png")}).json()["submission_id"]

        for sid, expected_code in [
            (url_id, "FETCH_HTTP_ERROR"),
            (pdf_id, "PDF_BACKEND_UNAVAILABLE"),
            (img_id, "EMPTY_EXTRACTED_TEXT"),
        ]:
            st = client.get(f"{PREFIX}/submissions/{sid}/status").json()
            assert st["status"] == "failed"
            assert st["job_status"] == "failed"
            assert expected_code in (st["error_message"] or "")
            assert client.get(f"{PREFIX}/submissions/{sid}/report").status_code == 404
    finally:
        gen.close()


def test_evidence_and_report_versions_persist_across_reverify(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_v1 = _make_evidence_provider("INR 20,000")
    gen1 = _build_client(test_db_factory, tmp_path / "uploads", monkeypatch, search_provider=provider_v1)
    client1 = next(gen1)
    try:
        sid = client1.post(
            f"{PREFIX}/submissions",
            data={"input_type": "text", "text": SAMPLE_ANNOUNCEMENT},
        ).json()["submission_id"]
        r1 = client1.get(f"{PREFIX}/submissions/{sid}/report").json()
        assert r1["version"] == 1
        assert r1["previous_report_id"] is None
    finally:
        gen1.close()

    # Re-verify with changed official evidence (stipend updated to INR 30,000)
    provider_v2 = _make_evidence_provider("INR 30,000")
    gen2 = _build_client(test_db_factory, tmp_path / "uploads", monkeypatch, search_provider=provider_v2)
    client2 = next(gen2)
    try:
        reverify = client2.post(f"{PREFIX}/submissions/{sid}/reverify")
        assert reverify.status_code == 202

        versions = client2.get(f"{PREFIX}/submissions/{sid}/reports").json()["items"]
        assert [v["version"] for v in versions] == [2, 1]
        assert versions[0]["previous_report_id"] == versions[1]["id"]

        db = test_db_factory()
        try:
            reports = db.execute(select(Report).order_by(Report.version.asc())).scalars().all()
            assert len(reports) == 2
            claims = db.execute(select(Claim)).scalars().all()
            # Claims were reused instead of duplicated on v2
            assert len(claims) == len({(c.claim_type, c.claim_value) for c in claims})
            evidence_rows = db.execute(select(EvidenceItem)).scalars().all()
            assert len(evidence_rows) >= 2
        finally:
            db.close()
    finally:
        gen2.close()
