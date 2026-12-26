r"""Live full-stack end-to-end API smoke check (reads config from backend/.env).

Run explicitly from `backend/` when a live search key is configured:
  .\.venv\Scripts\python.exe scripts\live_e2e_check.py
"""

from pathlib import Path
import subprocess
import sys
import time

import httpx

BACKEND = Path(__file__).resolve().parent.parent
FIXTURES = BACKEND / "tests" / "fixtures" / "m11"
BASE = "http://127.0.0.1:8000"
API = f"{BASE}/api/v1"


def wait_for_server(timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(f"{API}/health", timeout=1.0)
            if r.status_code == 200:
                return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("uvicorn server did not become ready in time")


def wait_for_terminal_status(client: httpx.Client, submission_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{API}/submissions/{submission_id}/status")
        assert r.status_code == 200, r.text
        data = r.json()
        if data["status"] in {"completed", "failed", "partial"}:
            return data
        time.sleep(0.5)
    raise TimeoutError(f"Submission {submission_id} did not finish within {timeout}s")


def main() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=str(BACKEND),
    )
    try:
        wait_for_server()
        with httpx.Client(timeout=30.0) as client:
            assert client.get(f"{BASE}/").status_code == 200
            assert client.get(f"{API}/health").status_code == 200

            r_text = client.post(
                f"{API}/submissions",
                data={
                    "input_type": "text",
                    "text": (
                        "Organization: Microsoft\n"
                        "Program: Software Engineering Internship\n"
                        "Application: https://careers.microsoft.com"
                    ),
                },
            )
            assert r_text.status_code == 202
            sid = r_text.json()["submission_id"]
            st = wait_for_terminal_status(client, sid)
            assert st["status"] == "completed", st

            rep = client.get(f"{API}/submissions/{sid}/report").json()
            rd = rep["report_data"]
            print(
                f"LIVE E2E OK: mode={rd['verification_mode']} verdict={rep['verdict']} "
                f"risk={rep['risk_score']} conf={rep['evidence_confidence']} "
                f"official_sources={rd['discovery']['official_sources_count']} "
                f"official_confirmations={rd['verification_summary']['official_confirmations']}"
            )
            assert "tvly-" not in str(rep)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
