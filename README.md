# TrustTrace

An evidence-based digital opportunity verification platform. Starting with student opportunities (internships, hackathons, scholarships, ambassador programs, certifications), TrustTrace extracts individual claims, discovers independent evidence, identifies inconsistencies, evaluates risk indicators, and generates explainable, citation-backed verification reports.

> Design specification & review: [TRUSTTRACE_ANALYSIS_AND_BLUEPRINT.md](TRUSTTRACE_ANALYSIS_AND_BLUEPRINT.md)

## Implemented Milestones (M1–M12 Verified)

- **M1 — API Foundation:** FastAPI app factory, Pydantic settings, `/api/v1` versioning, `X-Request-ID` propagation, unified JSON error envelope, canonical enums, logging.
- **M2 — Database Layer & APIs:** Portable SQLAlchemy 2.0 schema (SQLite + PostgreSQL via `Uuid` & `JSONB` variant), 11 tables matching refined ERD, Alembic migrations, `BackgroundTaskJobRunner`, `/submissions`, `/reports`, `/sources`, `/reverify`.
- **M3 — Hardened Ingestion, HTML & Normalization:** SSRF guard (blocks private/loopback/metadata/IPv4-mapped IPv6, shorthand/decimal/hex IPv4, CRLF/tabs, mixed DNS rebinding), per-hop redirect validation with downgrade tracking, byte cap, Content-Type enforcement, charset-aware HTML extraction, NFKC/punycode normalization, `msockid`/tracking-param stripping, IP- and shared-host-aware eTLD+1 helper.
- **M4 / M11.1 — Real PDF & OCR Integration:** Magic-byte validation (`PDF`, `PNG`, `JPEG`, `WEBP`), real PyMuPDF parsing, Windows Tesseract 5.4.0 OCR, scanned-PDF OCR fallback (`pymupdf+tesseract`), page/pixel/timeout limits, safe failure on corrupted files.
- **M5 — Claim Extraction:** Rule-based extractor for `organization`, `role`, `opportunity_type`, `stipend`, `registration_fee`, `duration`, `deadline`, `application_url`, `contact_email`, `location`, and `eligibility`.
- **M6 / M12 — Live Evidence Discovery (Tavily Primary):**
  - Swappable `SearchProvider` abstraction with **`TavilySearchProvider`** as the primary live provider (`Authorization: Bearer` header, `SecretStr` masking), plus `FixtureSearchProvider`, `UnconfiguredSearchProvider`, and optional `BraveSearchProvider`.
  - Targeted 5-category query builder, official-source prioritization (`registry` + `claimed_org` passed from worker + reserved fetch slots while preserving independent sources), safe page fetching via `SafeURLFetcher`, syndication deduplication, claim-specific authority weighting, and explicit `verification_mode` (`live | fixture | offline_simulation | partial | unavailable`).
- **M7–M9 — Verification, Risk & Reporting:** Separate `truth_status`, `temporal_status`, `risk_score` (`0–100` with `score_breakdown`), and `evidence_confidence` (`0.0–1.0`) with zero-hallucination and false-accusation guardrails.
- **M10 / Audit — Evaluation & Clean Packaging:** 18-case synthetic benchmark (`backend/tests/fixtures/eval_dataset.json`, `backend/scripts/evaluate.py`) with exact field-value accuracy, `strict_fpr`/`inconclusive_legit_rate`/`strict_fnr`/`missed_detection_fnr`, confusion matrix, per-category metrics, and clean source-only ZIP packager (`backend/scripts/package_clean_zip.py`).

## Quick Start (Windows PowerShell)

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements\dev.txt -r requirements\ingestion.txt
Copy-Item .env.example .env
# Edit .env locally to set SEARCH_PROVIDER=tavily and your rotated TAVILY_API_KEY
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open:
- API Root: http://127.0.0.1:8000/
- Health Check: http://127.0.0.1:8000/api/v1/health
- Swagger UI: http://127.0.0.1:8000/docs

## Run Tests, Evaluation & Clean Archive

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v              # offline suite (skips @pytest.mark.live)
.\.venv\Scripts\python.exe -m pytest -m live -v      # live Tavily integration test
.\.venv\Scripts\python.exe scripts\evaluate.py       # 18-case synthetic benchmark
.\.venv\Scripts\python.exe scripts\live_e2e_check.py # live full-stack API check
.\.venv\Scripts\python.exe scripts\package_clean_zip.py # clean source-only ZIP (no .env/.venv)
```
