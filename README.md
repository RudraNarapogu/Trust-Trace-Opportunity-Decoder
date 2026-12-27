# TrustTrace

**Evidence-based digital opportunity verification** — TrustTrace extracts individual claims from internship, scholarship, hackathon, and student-program announcements, discovers independent sources, checks domain and temporal consistency, and explains what is verified, contradicted, suspicious, or still unknown.

> TrustTrace is **not** a binary "real vs. fake" classifier. Missing evidence is never treated as proof of fraud, and a `risk_score` of `0` means no recognized risk indicators were triggered — **not** a guarantee of safety.

## Current Project Status

| Component | Status | Notes |
| :--- | :--- | :--- |
| **Verification Engine** | **`0.4.3-p0` (Frozen for M13.2)** | M1–M12 + M13.1 P0 remediation complete; `125` offline unit/integration tests + `1` live Tavily test passing. |
| **M13.2 Validation Workflow** | **Ready (Pilot awaiting human review)** | Schema `v2.0` CLI (`m13_2_workflow.py`) with blinded packets, hash-chained review locks, append-only amendments, and evaluation ledger. |
| **MVP Web Frontend** | **Phases 1–3 + QA Fixes Complete** | React + TypeScript + Vite + Tailwind (`SubmitPage`, `StageProgress`, `SubmissionPage`, claims/citations, mobile `390×844` verified). Phase 4 (history, re-verify, export) deferred until pilot review. |
| **Production Deployment** | **Not yet deployed** | Local development only; no auth or multi-tenant isolation yet. |

## Architecture

```mermaid
flowchart LR
    A["Input<br/>Text · URL · PDF · Image"] --> B["Ingestion & Extraction<br/>SafeURLFetcher · PyMuPDF · Tesseract"]
    B --> C["Claim Extraction<br/>& Normalization"]
    C --> D["Evidence Discovery<br/>Tavily / Unconfigured / Fixture"]
    D --> E["Claim Matching &<br/>Domain Intelligence"]
    E --> F["Risk, Confidence &<br/>Completeness Scoring"]
    F --> G["Citation-Backed Report<br/>& React UI"]
```

- **Three separated metrics (never collapsed):**
  1. `risk_score` (`0–100`): count and severity of recognized risk indicators.
  2. `evidence_confidence` (`0.0–1.0`): strength and authority of retrieved sources (not a calibrated statistical probability).
  3. `verification_completeness` (`0.0–1.0`): proportion of material claims resolved (`verified` or `contradicted`).
- **Explicit `verification_mode`:** Every report labels whether it ran with `live`, `partial`, `unavailable`, `fixture`, or `offline_simulation` discovery.

## Quick Start (Windows PowerShell)

### 1. Backend (`FastAPI` on `http://127.0.0.1:8000`)

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements\dev.txt -r requirements\ingestion.txt
Copy-Item .env.example .env
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- **Offline / No API Key (`SEARCH_PROVIDER=unconfigured`):** Runs extraction, domain checks, and rule-based risk indicators without external web calls; reports are stamped `verification_mode: "unavailable"`.
- **Live Web Discovery (`SEARCH_PROVIDER=tavily`):** Set `TAVILY_API_KEY` in `backend/.env` (never commit `.env`). Live discovery depends on external search availability, rate limits, and API quotas.

Open API docs: `http://127.0.0.1:8000/docs` · Health: `http://127.0.0.1:8000/api/v1/health`

### 2. MVP Frontend (`React + Vite` on `http://127.0.0.1:5173`)

```powershell
cd frontend
npm install
npm run dev
```

Vite proxies `/api` requests to `http://127.0.0.1:8000` (no backend CORS changes required during local development).

## Evaluation Results & Limitations

> **Synthetic benchmark metrics are NOT production accuracy.** Keep synthetic, pilot, and holdout results strictly separate.

| Dataset | Scope & Purpose | Observed Results (`0.4.3-p0`) | Limitation |
| :--- | :--- | :--- | :--- |
| **18-case benchmark** (`tests/fixtures/eval_dataset.json`) | Deterministic regression fixture | `18/18` PASS · `strict_fpr: 0.0` · `strict_fnr: 0.0` · `avg_completeness: 0.538` · `citation_violations: 0` | Synthetic fixture; validates regressions, not real-world accuracy. |
| **100-case practice** (`tests/fixtures/m13_2_practice_100.json`) | Synthetic diagnostic stress test | `76/100` verdict match · `strict_fpr: 0.0` (`0/53`) · `strict_fnr: 0.0` (`0/47`) · `missed_detection_fnr: 0.617` (`29/47`) · `avg_completeness: 0.526` | Synthetic PDF-derived scenarios; exposes detection gaps in fraud (`4/20`) and impersonation (`9/15`). |
| **6-case real-world pilot** (`data/m13_2_pilot/`) | Real-world workflow feasibility | `0/6` evaluated — archived snapshots & blinded packets ready; **awaiting independent human dual review** | Mixes 4 announcement-level and 2 advisory-based cases; workflow check only. |
| **100-case independent holdout** (`data/m13_2_holdout/`) | Unbiased real-world validation | `0/100` collected — schema `v2.0` ready | Next milestone after pilot review; engine `0.4.3-p0` stays frozen. |

**Known engine issues observed during live QA (logged for M14, not patched while `0.4.3-p0` is frozen):**
- Social posts (`linkedin.com/posts/...`) and GitHub blobs can receive `Tier 3` authority and trigger false contradictions against official claims.
- Embedded page JSON (`pcsxConfig`) and icon-font characters can leak into HTML extraction and cause false duration mismatches.
- Some legitimate domains (e.g., `outreachy.org`, `actionfraud.police.uk`) are not yet in `SourceRegistry` (`Tier 5`).

## Security & Operational Boundaries

- **SSRF & Redirect Protection:** Blocks loopback, private IPs, cloud metadata, non-canonical IPv4 literals, and validates every redirect hop via `SafeURLFetcher` (tracking HTTPS→HTTP downgrades).
- **Upload Safety:** Enforces `10 MB` cap, magic-byte signature verification, MIME checks, PDF page caps, and OCR pixel/timeout caps. Never executes uploaded files or renders user-submitted HTML as trusted markup.
- **No Bypass:** Does not bypass logins, CAPTCHAs, or WAF `403` responses.
- **Privacy Notice:** Local MVP endpoints are currently unauthenticated; avoid submitting unredacted private phone numbers, bank details, or personal IDs.
- **Evidence Freshness:** Unknown publication dates remain `null` / `"Unknown date"` and are never assumed fresh.

## Tests & Verification Commands

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q                                            # 125 offline tests (skips @pytest.mark.live)
.\.venv\Scripts\python.exe -m pytest -m live -v                                    # live Tavily integration test
.\.venv\Scripts\python.exe scripts\evaluate.py                                     # 18-case synthetic regression benchmark
.\.venv\Scripts\python.exe scripts\evaluate.py --dataset tests\fixtures\m13_2_practice_100.json
.\.venv\Scripts\python.exe scripts\package_clean_zip.py                            # clean source-only archive (excludes .env/.venv)

cd ..\frontend
npm run build                                                                      # TypeScript check + production Vite bundle
```

## Documentation

- [TRUSTTRACE_ANALYSIS_AND_BLUEPRINT.md](TRUSTTRACE_ANALYSIS_AND_BLUEPRINT.md) — system blueprint and module design
- [docs/m13_2_validation_guide.md](docs/m13_2_validation_guide.md) — M13.2 schema `v2.0` collection, blind review, and freeze protocol
- [docs/mvp_frontend_design_and_api_contract.md](docs/mvp_frontend_design_and_api_contract.md) — MVP frontend architecture and OpenAPI contract
