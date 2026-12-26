# TrustTrace — Blueprint Analysis & Refined Architecture Specification

> **Source reviewed:** *TrustTrace — Final System Architecture & Implementation Blueprint* (engine-first, Python/FastAPI, evidence-based digital opportunity verification platform)
> **Hardware constraint considered:** HP 240 G7 · Intel Core i3 (10th Gen) · 8 GB RAM · Windows
> **Review date:** 2026-12-26

---

## 1. Executive Summary

The TrustTrace blueprint is **architecturally sound, disciplined in scope, and unusually thoughtful about epistemic honesty** (distinguishing lack of evidence from proof of fraud, separating risk from confidence, deferring the frontend and local LLMs, and building security controls in early).

Before starting Milestone 1 (M1), there are **several concrete contradictions, schema gaps, Windows/8 GB RAM friction points, and missing technical contracts** that will slow down or break implementation if left unresolved. This document analyzes the entire blueprint, highlights every gap with a fix, and provides a clean, internally consistent reference specification to build from.

### Readiness Scorecard

| Dimension | Rating | Summary |
| :--- | :---: | :--- |
| **Product definition & scope** | 9 / 10 | Clear users, categories, boundaries, and non-goals. |
| **Verification philosophy** | 9 / 10 | Strong separation of truth vs. risk vs. confidence; small enum drift to fix. |
| **Modular architecture** | 8 / 10 | Clean module boundaries; needs explicit provider and job-runner interfaces. |
| **Database design** | 6 / 10 | Good auditability principles, but ERD and table specs diverge; SQLite/Postgres type trap. |
| **API contract** | 7 / 10 | Clean REST versioning; missing verdict enum, error envelope, `sources` router, list/history routes. |
| **Security design** | 8 / 10 | Covers the right threat classes; needs concrete implementation rules (DNS rebinding, redirect pinning, magic bytes). |
| **Hardware & setup fit** | 6 / 10 | Correctly avoids local LLMs, but installs heavy/unused packages too early and misses Windows Tesseract setup. |
| **Testing & evaluation** | 8 / 10 | Strong dataset categories and metrics; needs offline fake provider strategy + `pytest` import config. |

---

## 2. What the Blueprint Gets Right (Keep As-Is)

1. **Engine-first development** — Validating the core verification pipeline through FastAPI/Swagger and Pytest before investing in React prevents building UI over weak logic.
2. **Epistemic discipline** — Explicitly refusing to label an opportunity "fake" simply because search returned zero results, and stating it *cannot guarantee* safety.
3. **Claim-level granularity** — Extracting individual claims so one verified claim (e.g., "organization exists") never auto-validates an entire announcement (e.g., stipend or fee).
4. **Separate `risk_score` and `evidence_confidence`** — Prevents sparse evidence from masquerading as fraud.
5. **Rule-based scoring before ML** — Avoids premature model training before labelled data exists.
6. **Auditability & immutability** — Preserving evidence snapshots, retrieval timestamps, and versioned reports instead of overwriting prior conclusions.
7. **Clear scope deferrals** — Postponing React, WhatsApp bot, Chrome extension, multi-agent setups, local LLMs, and auth until the engine works.

---

## 3. Critical Review: Gaps, Contradictions & Fixes

### High Priority (Fix before coding M1–M2)

| # | Area | Issue in Original Blueprint | Why It Matters | Recommended Fix |
| :- | :--- | :--- | :--- | :--- |
| 1 | **Claim status model** | Section 1 uses `unknown`; Section 3.2 uses `unverified`. More importantly, `suspicious` is mixed into the same status field as truth states (`verified`, `contradicted`). | A claim like `registration_fee: ₹499` can be **both** `verified` (confirmed on an official page) **and** `suspicious` (risk flag). Mixing orthogonal concepts causes reporting contradictions. | Split into two fields: **`truth_status`** (`verified \| contradicted \| unverified`) and **`risk_flags`** (`list[RiskFlag]`). Derive display status in the report layer if desired. |
| 2 | **SQLite vs. PostgreSQL types** | Setup uses `sqlite:///./trusttrace.db`, while Section 4.2 specifies PostgreSQL-only `UUID` and `JSONB`. | Models using raw `sqlalchemy.dialects.postgresql.JSONB` / `UUID` will fail on SQLite when M2 begins. | Use SQLAlchemy 2.0 cross-dialect types: `Uuid` and `JSON().with_variant(JSONB(), "postgresql")`. Test migrations on both SQLite (dev) and Postgres (target) before production. |
| 3 | **Dangling `organization_id` FK** | `sources.organization_id` (UUID, nullable) appears in Table 4, but there is no `organizations` table in the ERD or table list. | Breaks referential integrity or forces an untyped column. | Add an `organizations` table (canonical name, aliases, known official domains, verification status) to power `source_registry` and impersonation detection. |
| 4 | **ERD vs. Table Spec drift** | Several columns exist in Section 4.2 tables but are missing from the ERD (`content_hash`, `canonical_url`, `extraction_method`, `extraction_confidence`, `page_number`, `assessment_method`, `assessed_at`, `first_seen_at`, `last_seen_at`, `generated_at`, `organization_id`). | Causes conflicting migrations and team confusion. | Maintain one canonical schema (see Section 5 below) and generate docs from SQLAlchemy models/Alembic. |
| 5 | **Shared evidence snapshots** | `evidence_items.assessment_id` is a single FK, binding each excerpt to one claim assessment. | Re-assessing a submission or using one official announcement page to evaluate multiple claims (stipend, deadline, duration, role) duplicates evidence rows or breaks immutability. | Separate immutable **`evidence_items`** (tied to `source_id`) from a many-to-many **`assessment_evidence`** join table (`assessment_id`, `evidence_id`, `relation`, `relevance_score`). |
| 6 | **Missing report versioning fields** | Section 4.3 requires "versioned verification reports," but `reports` has no `version` or `supersedes_report_id` column. | Hard to trace why a report changed between runs. | Add `version` (int), `previous_report_id` (nullable FK to `reports.id`), and `engine_version` (str) to `reports`. |
| 7 | **Undefined `verdict` enum & scales** | Example report uses `"verdict": "needs_verification"`, `risk_score: 65` (0–100), and `evidence_confidence: 0.78` (0–1), without formally defining allowed values or ranges. | Modules will drift on thresholds and scales (e.g., 0.65 vs. 65). | Formally lock enums and numeric ranges in Pydantic schemas (Section 4 below). |

### Medium Priority (Fix before M3–M6)

| # | Area | Issue in Original Blueprint | Recommended Fix |
| :- | :--- | :--- | :--- |
| 8 | **Background job runner missing** | `POST /submissions` returns `202 Accepted` and references `workers/tasks.py`, but no queue/runner library is selected. | Don't add Celery/Redis on 8 GB RAM. Define a `JobRunner` interface with an in-process FastAPI `BackgroundTasks` (or lightweight DB-polled worker) implementation for M2–M10; swap to ARQ/Celery only in production. |
| 9 | **Search provider abstraction omitted in tree** | Section 10 wisely requires a swappable search provider, but `services/discovery/` has no provider contract or offline fake. | Add `services/discovery/providers/` with a `SearchProvider` Protocol, real API provider(s) (e.g., Brave/Serper/Tavily — avoid scraping Google/Bing due to CAPTCHAs & ToS), and a deterministic `FixtureSearchProvider` for Pytest. |
| 10 | **Missing API routes & file** | Endpoint table defines `GET /api/v1/sources/{id}`, but `api/v1/` only lists `health.py`, `submissions.py`, `reports.py`. No list/history endpoints or unified error schema exist. | Add `api/v1/sources.py`, add `GET /submissions` (paginated) & `GET /submissions/{id}/reports` (version history), and add a global exception handler with a standard error envelope. |
| 11 | **Temporal validity vs. truth** | Deadlines can expire without the opportunity being fraudulent. | Add `temporal_status` (`current \| expired \| upcoming \| unknown`) derived from `deadline` vs. UTC check date (and record `checked_at`). Never downgrade an expired official post to `contradicted` or `suspicious` solely for age. |
| 12 | **Staged dependencies on Windows / 8 GB RAM** | Task 1 `requirements.txt` installs `spacy`, `pymupdf`, `pillow`, `pytesseract`, `beautifulsoup4`, `psycopg[binary]` before any of them are used; misses `python -m spacy download en_core_web_sm` and native Windows Tesseract binary requirement. | Split requirements by stage (`base.txt`, `ingestion.txt`, `nlp.txt`, `dev.txt`). Keep Playwright, OpenCV, Sentence Transformers, FAISS, and Docker strictly optional/deferred. |
| 13 | **Domain intelligence edge cases** | WHOIS/RDAP data is frequently missing or redacted (especially `.in` and GDPR-protected domains). | Treat missing domain age as `unknown`, never suspicious. Explicitly test punycode/IDN homoglyphs, edit-distance typosquatting, and subdomain spoofing (`org.com.fake.in`). |
| 14 | **Submission idempotency** | `submissions.content_hash` exists, but duplicate behavior isn't defined. | Document policy: return metadata warning or link duplicate submissions while still allowing explicit *re-verification* runs (which generate a new versioned `report` using fresh evidence). |
| 15 | **Pytest import path & Task 1 polish** | `tests/test_health.py` imports `from app.main import app`; without `pyproject.toml` (`pythonpath = ["."]`), bare `pytest -v` can raise `ModuleNotFoundError` depending on how pytest is invoked. Also `health.py` hardcodes app name/version instead of reading `settings`. | Add `backend/pyproject.toml` configuring `pytest` (`pythonpath = ["."]`, `testpaths = ["tests"]`). Read `APP_NAME` and `APP_VERSION` from `settings`. |
| 16 | **Workspace path mismatch** | Setup guide creates `C:\Users\user\Desktop\TrustTrace`, while the active workspace is `c:\Users\user\Desktop\project1`. | Decide on one root path before initializing Git and `.venv`. |

### Low Priority (Housekeeping)

- **Remove raw web-paste artifacts** from documentation (external ChatGPT image URLs, inline CSS/SVG Mermaid wrappers). Keep clean GitHub-Flavored Markdown and standard Mermaid diagrams.
- **Submission input format:** `multipart/form-data` works for files; optionally add a JSON endpoint or clarify that `text`/`url` clients can send form-data or JSON cleanly via separate routes (`POST /submissions/text`, `POST /submissions/url`, `POST /submissions/file`) or a unified handler.
- **PII / retention policy:** Student submissions can include screenshots of emails, names, phone numbers, or referral codes. Add a retention/redaction note early.
- **Gitignore checklist:** Exclude `.env`, `.venv/`, `*.db`, `uploads/`, `__pycache__/`, `.pytest_cache/`, `.coverage`.

---

## 4. Refined Core Design Contracts

### 4.1 Canonical Enums

| Enum | Allowed Values | Notes |
| :--- | :--- | :--- |
| `InputType` | `text`, `url`, `image`, `pdf` | Matches submission channels. |
| `SubmissionStatus` | `queued`, `processing`, `completed`, `failed`, `partial` | `partial` handles cases where extraction succeeded but discovery timed out. |
| `JobStage` | `ingestion`, `extraction`, `normalization`, `claim_extraction`, `evidence_discovery`, `domain_intel`, `matching`, `verification`, `risk_scoring`, `reporting` | Drives progress estimate. |
| `JobStatus` | `pending`, `running`, `succeeded`, `failed`, `retrying` | Stored on `processing_jobs`. |
| `ClaimType` | `organization`, `opportunity_type`, `role`, `stipend`, `duration`, `registration_fee`, `deadline`, `eligibility`, `application_url`, `location`, `contact_email` | Extensible lookup/enum. |
| `TruthStatus` | `verified`, `contradicted`, `unverified` | Strictly epistemic. No `suspicious` mixed in. |
| `TemporalStatus` | `current`, `upcoming`, `expired`, `unknown` | Evaluated relative to report generation UTC timestamp. |
| `EvidenceRelation` | `supporting`, `contradicting`, `contextual`, `neutral` | Edge label between assessment and evidence snapshot. |
| `SourceType` | `official`, `government`, `academic`, `news`, `community`, `unknown` | Used for authority weighting. |
| `AuthorityLevel` | `tier_1_official`, `tier_2_authoritative`, `tier_3_reputable`, `tier_4_community`, `tier_5_unknown` | Maps deterministically to matching weights. |
| `Verdict` | `supported`, `mixed_evidence`, `contradicted`, `needs_verification`, `insufficient_evidence`, `high_risk` | Closed set for `reports.verdict`. |

### 4.2 Standardized Numeric Scales

- `risk_score`: **integer `0` to `100`** (`0` = no risk indicators observed; `100` = severe multiple risk indicators). Never means "probability of fraud."
- `evidence_confidence`: **float `0.0` to `1.0`** (`0.0` = no independent evidence; `1.0` = multiple corroborated tier-1 sources).
- `extraction_confidence`: **float `0.0` to `1.0`**.

### 4.3 Starter Rule-Based Risk & Verdict Model (M8)

Keep weights in a configurable module/YAML file so every score is explainable and reproducible.

**Example Risk Flags & Initial Weights (capped at 100):**

| Code | Indicator | Default Weight | Severity |
| :--- | :--- | :---: | :--- |
| `CONTRA_STIPEND` | Official source contradicts stipend/compensation | +25 | High |
| `CONTRA_DEADLINE` | Official source contradicts deadline | +10 | Low–Med |
| `CONTRA_ORG` | Official source denies running the program | +40 | Critical |
| `DOMAIN_IMPERSONATION` | Lookalike/punycode/subdomain spoofing of known official domain | +35 | Critical |
| `UNOFFICIAL_APP_DOMAIN` | Application URL does not match known official domain | +20 | Medium |
| `FEE_REQUIRED_UNVERIFIED` | Upfront registration/security/training fee without tier-1 confirmation | +25 | High |
| `FEE_REQUIRED_OFFICIAL` | Upfront fee present even on official source (informational caution) | +5 | Info |
| `REDIRECT_MISMATCH` | Redirect chain leaves initial domain to unrelated/shortener/form domain | +15 | Medium |
| `FREE_EMAIL_RECRUITER` | Claims major org but uses free personal email (`gmail`, etc.) | +15 | Medium |
| `URGENCY_LANGUAGE` | High-pressure phrasing ("pay today", "limited seats") | +10 | Low |
| `DOMAIN_VERY_NEW` | Domain registered recently (only when RDAP data actually exists) | +15 | Medium |
| `EXPIRED_OPPORTUNITY` | Deadline passed (temporal notice, not fraud) | +0 | Info |

**Hard Guardrails (Decision Table):**

1. **Never** assign `supported` if any critical claim (`organization`, `application_url`, `stipend`) is `contradicted`.
2. **Never** assign `high_risk` solely because claims are `unverified` (absence of evidence ≠ fraud).
3. If `risk_score >= 60` **or** `CONTRA_ORG` / `DOMAIN_IMPERSONATION` triggered → `high_risk` (or `contradicted` when direct tier-1 denial exists).
4. Else if any claim is `contradicted` → `contradicted` (if core claim) or `mixed_evidence`.
5. Else if `evidence_confidence < 0.35` and no major risk flags → `insufficient_evidence`.
6. Else if `risk_score >= 25` → `needs_verification`.
7. Else if core claims (`organization`, `opportunity_type`/`role`, `application_url`) are `verified` → `supported`.
8. Otherwise → `needs_verification`.

---

## 5. Corrected Database Architecture (SQLite + PostgreSQL Portable)

Use SQLAlchemy 2.0 cross-dialect `Uuid` and `JSON().with_variant(JSONB(), "postgresql")`. All timestamps are timezone-aware UTC (`DateTime(timezone=True)`).

```mermaid
erDiagram
    USERS ||--o{ SUBMISSIONS : creates
    SUBMISSIONS ||--o{ PROCESSING_JOBS : executes
    SUBMISSIONS ||--o{ CLAIMS : contains
    SUBMISSIONS ||--o{ REPORTS : summarizes
    REPORTS o|--o| REPORTS : supersedes

    ORGANIZATIONS ||--o{ SOURCES : owns
    SOURCES ||--o{ EVIDENCE_ITEMS : provides
    SOURCES ||--o{ DOMAIN_OBSERVATIONS : observed_by

    CLAIMS ||--o{ CLAIM_ASSESSMENTS : evaluated_by
    CLAIM_ASSESSMENTS ||--o{ ASSESSMENT_EVIDENCE : cites
    EVIDENCE_ITEMS ||--o{ ASSESSMENT_EVIDENCE : referenced_in

    USERS {
        uuid id PK
        string email UK
        string password_hash
        datetime created_at
    }

    SUBMISSIONS {
        uuid id PK
        uuid user_id FK "nullable initially"
        string input_type
        text original_text
        text original_url
        string file_path
        string content_hash
        string status
        datetime created_at
        datetime updated_at
    }

    PROCESSING_JOBS {
        uuid id PK
        uuid submission_id FK
        string job_status
        string current_stage
        int progress
        int attempt_count
        text error_message
        datetime started_at
        datetime completed_at
        datetime created_at
        datetime updated_at
    }

    CLAIMS {
        uuid id PK
        uuid submission_id FK
        string claim_type
        text claim_value
        json structured_value
        string extraction_method
        float extraction_confidence
        datetime created_at
    }

    ORGANIZATIONS {
        uuid id PK
        string canonical_name
        json aliases
        json official_domains
        string verification_status
        datetime created_at
        datetime updated_at
    }

    SOURCES {
        uuid id PK
        uuid organization_id FK "nullable"
        text url
        text canonical_url
        string domain
        string source_type
        string authority_level
        datetime first_seen_at
        datetime last_seen_at
    }

    EVIDENCE_ITEMS {
        uuid id PK
        uuid source_id FK
        text excerpt
        string content_hash
        int page_number "nullable"
        text raw_snapshot_ref "nullable"
        datetime retrieved_at
    }

    CLAIM_ASSESSMENTS {
        uuid id PK
        uuid claim_id FK
        uuid report_id FK "nullable until finalized"
        string truth_status
        string temporal_status
        float confidence
        json risk_flags
        text explanation
        string assessment_method
        datetime assessed_at
    }

    ASSESSMENT_EVIDENCE {
        uuid id PK
        uuid assessment_id FK
        uuid evidence_id FK
        string relation "supporting|contradicting|contextual|neutral"
        float relevance_score
    }

    DOMAIN_OBSERVATIONS {
        uuid id PK
        uuid source_id FK
        string domain
        string final_url
        int http_status
        json redirect_chain
        json observation_data
        datetime checked_at
    }

    REPORTS {
        uuid id PK
        uuid submission_id FK
        uuid previous_report_id FK "nullable"
        int version
        string engine_version
        int risk_score
        float evidence_confidence
        string verdict
        json report_data
        datetime generated_at
    }
```

### Key Indexing & Integrity Rules

- Indexes: `submissions(content_hash)`, `submissions(status, created_at)`, `claims(submission_id, claim_type)`, `sources(domain)`, `sources(canonical_url)`, `evidence_items(source_id, content_hash)`, `domain_observations(domain, checked_at)`, `reports(submission_id, version)` unique constraint.
- Foreign keys enforced (`PRAGMA foreign_keys=ON` in SQLite connections during tests/dev).
- Evidence snapshots and finalized reports are **append-only** (never mutate or delete prior evidence when a re-check produces a different conclusion).

---

## 6. Refined REST API Contract (`/api/v1`)

### Endpoints

| Method | Endpoint | Purpose | Status Codes |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Service banner & `/docs` pointer | `200` |
| `GET` | `/api/v1/health` | Liveness check (name, env, version, timestamp) | `200` |
| `POST` | `/api/v1/submissions` | Create submission (`multipart/form-data`: `input_type`, `text`/`url`/`file`) | `202`, `400`, `413`, `415`, `422` |
| `GET` | `/api/v1/submissions` | Paginated submission history (`limit`, `offset`, `status`) | `200` |
| `GET` | `/api/v1/submissions/{id}` | Submission metadata + normalized text summary | `200`, `404` |
| `GET` | `/api/v1/submissions/{id}/status` | Latest job status, stage, progress estimate | `200`, `404` |
| `GET` | `/api/v1/submissions/{id}/claims` | Extracted claims + latest assessments | `200`, `404` |
| `GET` | `/api/v1/submissions/{id}/report` | Latest finalized verification report | `200`, `404`, `409` (still processing) |
| `GET` | `/api/v1/submissions/{id}/reports` | All report versions for audit/diff | `200`, `404` |
| `POST` | `/api/v1/submissions/{id}/reverify` | Trigger a new verification run & report version | `202`, `404`, `409` |
| `GET` | `/api/v1/reports/{id}` | Retrieve specific report version | `200`, `404` |
| `GET` | `/api/v1/sources/{id}` | Source metadata, authority level, recent domain observations | `200`, `404` |

### Standard Error Envelope

Every `4xx`/`5xx` response uses a single predictable structure:

```json
{
  "error": {
    "code": "SUBMISSION_NOT_FOUND",
    "message": "No submission exists with the given ID.",
    "details": {},
    "request_id": "req_01J..."
  }
}
```

### Target Report Response Shape (Aligned with Refined Schema)

```json
{
  "report_id": "uuid",
  "submission_id": "uuid",
  "version": 1,
  "engine_version": "0.1.0",
  "verdict": "needs_verification",
  "risk_score": 60,
  "evidence_confidence": 0.72,
  "temporal_status": "current",
  "claims": [
    {
      "id": "uuid",
      "type": "stipend",
      "submitted_value": "30000 INR/month",
      "verified_value": "20000 INR/month",
      "truth_status": "contradicted",
      "confidence": 0.85,
      "risk_flags": [
        {
          "code": "CONTRA_STIPEND",
          "severity": "high",
          "weight": 25,
          "explanation": "Official announcement lists INR 20,000/month instead of INR 30,000/month."
        }
      ],
      "evidence": [
        {
          "evidence_id": "uuid",
          "source_id": "uuid",
          "source_title": "Official announcement",
          "source_type": "official",
          "authority_level": "tier_1_official",
          "url": "https://official.example.org/ai-intern-2027",
          "excerpt": "Monthly stipend of INR 20,000",
          "relation": "contradicting",
          "retrieved_at": "2026-12-26T08:30:00Z"
        }
      ]
    }
  ],
  "risk_indicators": [
    "Stipend inconsistency (CONTRA_STIPEND)",
    "Unverified application domain (UNOFFICIAL_APP_DOMAIN)"
  ],
  "recommendation": "Confirm the application URL directly from the organization's official website before submitting personal information or paying any fee.",
  "generated_at": "2026-12-26T08:30:05Z"
}
```

---

## 7. Repository Structure & Hardware-Aware Staged Dependencies

### Cleaned Repository Layout

```text
TrustTrace/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── api/
│   │   │   ├── router.py
│   │   │   └── v1/
│   │   │       ├── health.py
│   │   │       ├── submissions.py
│   │   │       ├── reports.py
│   │   │       └── sources.py          # Added (was missing)
│   │   ├── core/
│   │   │   ├── security.py             # URL/SSRF & file validation helpers
│   │   │   ├── exceptions.py           # Typed errors + envelope handlers
│   │   │   └── logging.py
│   │   ├── models/
│   │   │   ├── user.py
│   │   │   ├── submission.py
│   │   │   ├── job.py                  # Added processing_jobs
│   │   │   ├── claim.py
│   │   │   ├── organization.py         # Added organizations
│   │   │   ├── source.py
│   │   │   ├── evidence.py
│   │   │   ├── domain_observation.py
│   │   │   └── report.py
│   │   ├── schemas/
│   │   │   ├── enums.py                # Shared canonical enums
│   │   │   ├── common.py               # Error envelope, pagination
│   │   │   ├── submission.py
│   │   │   ├── claim.py
│   │   │   ├── source.py
│   │   │   └── report.py
│   │   ├── services/
│   │   │   ├── ingestion/
│   │   │   ├── extraction/
│   │   │   ├── normalization/
│   │   │   ├── discovery/
│   │   │   │   └── providers/          # SearchProvider protocol + Fake + API adapters
│   │   │   ├── source_registry/
│   │   │   ├── domain_intel/
│   │   │   ├── matching/
│   │   │   ├── verification/
│   │   │   ├── risk/
│   │   │   ├── reporting/
│   │   │   └── pipeline.py             # Orchestrates stages cleanly (callable without HTTP)
│   │   ├── database/
│   │   │   ├── base.py
│   │   │   ├── session.py
│   │   │   └── migrations/
│   │   └── workers/
│   │       └── runner.py               # JobRunner interface + BackgroundTasks impl
│   ├── tests/
│   │   ├── unit/
│   │   ├── integration/
│   │   └── fixtures/                   # Labelled dataset & fake search payloads
│   ├── requirements/
│   │   ├── base.txt                    # M1–M2 (lightweight)
│   │   ├── ingestion.txt               # M3–M4
│   │   ├── nlp.txt                     # M5+
│   │   └── dev.txt                     # pytest, pytest-cov, ruff
│   ├── pyproject.toml                  # pytest pythonpath, tool config
│   ├── uploads/                        # gitignored
│   └── .env.example
├── frontend/                           # Phase 4 (deferred)
├── docs/
├── scripts/
├── .gitignore
├── README.md
└── docker-compose.yml                  # Optional (not required on 8 GB RAM)
```

### Staged Dependency Plan (HP 240 G7 · 8 GB RAM Friendly)

| Stage | Packages | Notes |
| :--- | :--- | :--- |
| **M1 (Now)** | `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `python-multipart`, `pytest`, `httpx` | Installs in seconds; zero C-extension friction. |
| **M2 (DB)** | `sqlalchemy>=2.0`, `alembic` (add `psycopg[binary]` when connecting to Postgres) | Keeps dev light on SQLite while staying Postgres-compatible. |
| **M3 (Web/URL)** | `beautifulsoup4`, `tldextract` (or stdlib `urllib` + public suffix list), `dnspython` | Careful SSRF guards required here. |
| **M4 (PDF/OCR)** | `pymupdf`, `pillow`, `pytesseract` | **Windows note:** `pytesseract` also requires installing the native Tesseract-OCR executable and setting `TESSERACT_CMD` or `PATH`. |
| **M5 (NLP)** | `spacy` + `python -m spacy download en_core_web_sm` | Never load `en_core_web_trf` on 8 GB RAM / i3 CPU. Combine regex + gazetteers + `en_core_web_sm` for speed and precision. |
| **Later (Optional)** | `sentence-transformers`, `faiss-cpu`, `playwright`, `networkx`, `opencv-python-headless` | Only add after rule-based + lexical baseline metrics prove a clear bottleneck. Skip Docker Desktop locally on 8 GB RAM. |

---

## 8. Hardened Security Checklist

Beyond the risks already identified in Section 10 of the blueprint, enforce these concrete implementation controls:

| Threat | Concrete Control |
| :--- | :--- |
| **SSRF & DNS rebinding** | Parse URL → require `http`/`https` only → allow only ports `80`/`443` → resolve DNS → block loopback, RFC1918 private, link-local (`169.254.0.0/16`), multicast, reserved, unspecified, IPv4-mapped IPv6 (`::ffff:127.0.0.1`), and cloud metadata IPs → avoid TOCTOU by connecting via validated IP or strict resolver hook. |
| **Redirect abuse** | Set `follow_redirects=False`; manually validate every hop against the same SSRF rules; cap hops (e.g., max 5); record the entire chain in `domain_observations`. |
| **Response/resource DoS** | Set connect/read timeouts (e.g., 5s / 10s), stream responses with a hard byte cap (e.g., 2–5 MB for HTML), reject unexpected content types. |
| **Malicious uploads** | Validate extension **and** declared MIME **and** magic bytes (file signature); enforce `MAX_UPLOAD_SIZE_MB` while streaming; store using generated UUID filenames outside any served static path; never execute files. |
| **PDF / OCR bombs** | Enforce max PDF page count (e.g., 25 pages), max image pixel dimensions (protect against decompression bombs), and subprocess timeout for OCR. |
| **Domain spoofing** | Normalize Unicode / Punycode (IDN) before comparisons; check edit distance against `organizations.official_domains`; verify registrable domain (eTLD+1), not substring match (`company.com.evil.in`). |
| **Prompt injection / untrusted web content** | Treat all fetched HTML/PDF/OCR text strictly as untrusted data. Never interpolate raw retrieved text into executable instructions or future LLM system prompts without isolation/delimiting. |
| **Credential/legal hygiene** | Never submit credentials, never solve CAPTCHAs, respect access restrictions, set honest `User-Agent`, never auto-submit forms. |
| **Hallucination prevention** | Enforce at schema/service level: a claim cannot have `truth_status` `verified` or `contradicted` with zero linked `evidence_items`. |

---

## 9. Refined Implementation Roadmap (M1–M10)

| Milestone | Scope | Exit Criteria (Definition of Done) |
| :--- | :--- | :--- |
| **M1 — API Foundation** | `config.py`, `health.py`, `router.py`, `exceptions.py`, `main.py`, `pyproject.toml`, `.gitignore`, `.env.example` | Server starts; `/`, `/api/v1/health`, `/docs` return 200; health response reads from `settings`; error envelope active; `pytest -v` passes. |
| **M2 — Database & Submissions** | Cross-dialect SQLAlchemy models, Alembic migration #1, `JobRunner` interface, `POST/GET /submissions`, status endpoint | Can submit text, persist to SQLite (Postgres-ready types), track job status, retrieve paginated list; tests cover happy path + 404/422. |
| **M3 — Text & URL Ingestion + SSRF Guard** | Normalization, URL safety validator (unit-tested against private/metadata/redirect traps), HTTPX fetcher, HTML cleaner | Fetches safe test fixture URLs; blocks localhost/private IPs/bad redirects/oversized bodies; records redirects. |
| **M4 — PDF & Image Extraction** | Magic-byte validator, PyMuPDF text extractor, Tesseract OCR wrapper (graceful degradation if binary missing), page/pixel caps | Extracts text from fixture PDF & PNG; rejects spoofed extensions and oversized files; preserves `page_number`. |
| **M5 — Claim Extraction** | Regex + date/currency parsers + spaCy `en_core_web_sm` hybrid extractor, normalizers for INR/USD stipends, deadlines, fees, URLs | Extracts structured claims from 10+ fixture announcements; reports extraction precision & recall. |
| **M6 — Source Registry & Evidence Discovery** | `organizations` seed registry, `SearchProvider` protocol, `FixtureSearchProvider`, first real API adapter, `domain_intel` (DNS/TLS/RDAP/eTLD+1/similarity) | Retrieves candidate evidence deterministically in tests; flags lookalike domains and redirect mismatches; handles missing RDAP as `unknown`. |
| **M7 — Evidence Matching & Claim Verification** | Lexical + entity + numeric + date comparators, authority weighting, `truth_status` & `temporal_status` assignment, `assessment_evidence` linking | Correctly classifies supporting, contradicting, expired, and insufficient-evidence test cases; zero unsupported `verified`/`contradicted` states. |
| **M8 — Risk Scoring Engine** | Configurable weighted rules, `risk_flags`, decision table with hard guardrails, separate `risk_score` (0–100) & `evidence_confidence` (0–1) | Produces identical explainable scores on re-run; never marks legitimate unverified opportunity `high_risk` solely due to no results. |
| **M9 — Report Generator & Versioning** | Full report assembly, `reports` versioning, `/report`, `/reports`, `/reverify`, `/sources/{id}` endpoints, citations check | End-to-end API returns valid target JSON schema; re-running creates `version=2` without deleting `version=1` or old evidence. |
| **M10 — Evaluation Harness & Postgres Migration** | Labelled dataset (genuine, altered stipend, expired, impersonated, fake fee/link, incomplete, sparse evidence), Postgres test run | Automated evaluation reports: claim extraction P/R, retrieval precision, contradiction accuracy, **false-positive rate**, **false-negative rate**, and citation correctness. |

### Evaluation Priority

As noted in the blueprint, **minimize false positives first** (never falsely accuse a legitimate organization). Track confusion matrix separately for:
- `contradicted` vs `verified`
- `high_risk` vs legitimate (false-accusation rate)
- `insufficient_evidence` (should be preferred over guessing)

---

## 10. Immediate Next Steps

1. **Choose the single repository location** — Currently the workspace is `c:\Users\user\Desktop\project1`, while the blueprint text referenced `C:\Users\user\Desktop\TrustTrace`. Pick one and stick with it.
2. **Bootstrap M1 cleanly** with staged `requirements/base.txt`, `pyproject.toml`, `.gitignore`, `.env.example`, `app/config.py`, `app/core/exceptions.py`, `app/api/router.py`, `app/api/v1/health.py`, `app/main.py`, and `tests/test_health.py`.
3. **Verify M1** (`uvicorn app.main:app --reload` and `pytest -v`), commit Milestone 1 to Git, and proceed directly to M2 (portable SQLAlchemy models + submission endpoint).
