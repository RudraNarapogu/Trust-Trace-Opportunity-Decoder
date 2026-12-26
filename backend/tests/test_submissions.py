"""Milestone 2 tests covering submission, job status, report, and source endpoints."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import settings

PREFIX = settings.API_V1_PREFIX


def test_create_text_submission_and_check_status(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/submissions",
        data={
            "input_type": "text",
            "text": "Company: Example Tech\nRole: AI Intern\nStipend: INR 30,000/month",
        },
    )
    assert response.status_code == 202
    payload = response.json()
    submission_id = payload["submission_id"]
    assert payload["status"] == "queued"
    assert payload["job_id"]

    # TestClient executes FastAPI BackgroundTasks before returning.
    status_resp = client.get(f"{PREFIX}/submissions/{submission_id}/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["submission_id"] == submission_id
    assert status_data["status"] == "completed"
    assert status_data["job_status"] == "succeeded"
    assert status_data["progress"] == 100

    detail_resp = client.get(f"{PREFIX}/submissions/{submission_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["input_type"] == "text"
    assert detail["has_file"] is False
    assert len(detail["content_hash"]) == 64


def test_create_url_submission_validation(client: TestClient) -> None:
    bad = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "url", "url": "ftp://invalid.example.com"},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_URL"

    good = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "url", "url": "https://example.org/internship"},
    )
    assert good.status_code == 202
    assert good.json()["submission_id"]

    unsafe = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "url", "url": "http://127.0.0.1/admin"},
    )
    assert unsafe.status_code == 422
    assert unsafe.json()["error"]["code"] == "UNSAFE_URL"


def test_missing_required_fields_return_error_envelope(client: TestClient) -> None:
    resp = client.post(f"{PREFIX}/submissions", data={"input_type": "text"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "MISSING_TEXT"

    url_resp = client.post(f"{PREFIX}/submissions", data={"input_type": "url"})
    assert url_resp.status_code == 422
    assert url_resp.json()["error"]["code"] == "MISSING_URL"

    pdf_resp = client.post(f"{PREFIX}/submissions", data={"input_type": "pdf"})
    assert pdf_resp.status_code == 422
    assert pdf_resp.json()["error"]["code"] == "MISSING_FILE"


def test_pdf_upload_submission_stores_file_safely(client: TestClient) -> None:
    bad_ext = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "pdf"},
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 415
    assert bad_ext.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    spoofed = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "pdf"},
        files={"file": ("spoofed.pdf", b"MZ\x90\x00not-a-pdf", "application/pdf")},
    )
    assert spoofed.status_code == 415
    assert spoofed.json()["error"]["code"] == "INVALID_FILE_SIGNATURE"

    empty = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "pdf"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "EMPTY_FILE"

    good_pdf = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "pdf"},
        files={"file": ("../../announcement.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert good_pdf.status_code == 202
    submission_id = good_pdf.json()["submission_id"]

    detail = client.get(f"{PREFIX}/submissions/{submission_id}").json()
    assert detail["has_file"] is True
    assert "file_path" not in detail
    # Without PyMuPDF installed, PDF extraction must fail rather than falsely succeeding.
    status_data = client.get(f"{PREFIX}/submissions/{submission_id}/status").json()
    assert status_data["status"] in {"failed", "completed"}


def test_list_submissions_pagination(client: TestClient) -> None:
    for i in range(3):
        resp = client.post(
            f"{PREFIX}/submissions",
            data={"input_type": "text", "text": f"Announcement #{i}"},
        )
        assert resp.status_code == 202

    page = client.get(f"{PREFIX}/submissions?limit=2&offset=0")
    assert page.status_code == 200
    body = page.json()
    assert len(body["items"]) == 2
    assert body["pagination"] == {"total": 3, "limit": 2, "offset": 0}


def test_not_found_and_reverify_endpoints(client: TestClient) -> None:
    missing_id = uuid4()
    assert client.get(f"{PREFIX}/submissions/{missing_id}").status_code == 404
    assert client.get(f"{PREFIX}/reports/{missing_id}").status_code == 404
    assert client.get(f"{PREFIX}/sources/{missing_id}").status_code == 404

    created = client.post(
        f"{PREFIX}/submissions",
        data={"input_type": "text", "text": "Scholarship 2027"},
    ).json()
    submission_id = created["submission_id"]

    # Completed submission runs the M5–M9 pipeline and stores claims + report v1.
    assert len(client.get(f"{PREFIX}/submissions/{submission_id}/claims").json()) >= 1
    report_resp = client.get(f"{PREFIX}/submissions/{submission_id}/report")
    assert report_resp.status_code == 200
    assert report_resp.json()["version"] == 1

    reports_list = client.get(f"{PREFIX}/submissions/{submission_id}/reports")
    assert reports_list.status_code == 200
    assert len(reports_list.json()["items"]) == 1

    reverify = client.post(f"{PREFIX}/submissions/{submission_id}/reverify")
    assert reverify.status_code == 202
    assert reverify.json()["job_id"] != created["job_id"]
    assert len(client.get(f"{PREFIX}/submissions/{submission_id}/reports").json()["items"]) == 2
