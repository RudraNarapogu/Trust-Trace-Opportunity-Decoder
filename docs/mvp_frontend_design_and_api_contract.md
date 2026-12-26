# TrustTrace MVP Frontend — UX Architecture & API Contract

**Status:** Design draft (no frontend code or backend changes made)  
**Target engine:** `0.4.3-p0` (frozen during M13.2 pilot and 100-case holdout)  
**Positioning:** *An evidence-based opportunity verification system that investigates individual claims, discovers independent sources, identifies contradictions, and communicates uncertainty.* (Never marketed as a binary "fake-job detector".)

---

## 1. Core UX Guardrails (Non-Negotiable)

1. **Three separated scores — never collapsed into one number:**
   - **`risk_score` (`0–100`):** Severity/count of recognized risk indicators. Explicitly annotate `0` as *"No recognized risk indicators — NOT a guarantee of safety."*
   - **`evidence_confidence` (`0.0–1.0`):** Strength and authority of available evidence.
   - **`verification_completeness` (`0.0–1.0`):** Fraction of material claims resolved (`resolved_material_claims / total_material_claims`), with unresolved claims listed explicitly.
2. **Always surface `verification_mode` prominently:**
   - `live` → subtle neutral badge (`Live web discovery`)
   - `partial` → amber banner (`Partial discovery — some queries or page fetches failed`) + expandable `discovery.errors` / `discovery.fetch_failures`
   - `unavailable` → slate/blue banner (`Discovery unavailable — lack of evidence is NOT proof of fraud`)
   - `fixture` / `offline_simulation` → high-contrast dashed banner (`Simulation only — not independently verified real-world evidence`)
3. **Never let one verified claim validate the entire announcement.** Every claim (`organization`, `role`, `stipend`, `registration_fee`, `duration`, `deadline`, `eligibility`, `application_url`, `location`, `contact_email`, `opportunity_type`) displays its own `truth_status` (`verified`, `contradicted`, `unverified`) and `temporal_status` (`current`, `upcoming`, `expired`, `unknown`).
4. **Separate program legitimacy from current availability.** A genuine announcement whose deadline has passed renders `supported` + `expired` pill clearly, never "fake".
5. **Zero fabricated citations.** Every `verified` or `contradicted` claim must link directly to its retrieved citation (`url`, `final_url`, verbatim `excerpt`, `retrieved_at`, `published_at` or `"Unknown date"` — never assume unknown dates are fresh).
6. **Accessible status language:** Never use raw `"FAKE"` or `"SAFE"` labels. Use exact epistemic terms: `Supported`, `Mixed Evidence`, `Contradicted`, `Needs Verification`, `Insufficient Evidence`, `High Risk`.

---

## 2. Complete User Journey

```mermaid
flowchart LR
    A["Submit Opportunity<br/>(Text / URL / PDF / Image)"] --> B["HTTP 202 Accepted<br/>(submission_id + job_id)"]
    B --> C["Live Progress View<br/>(Poll /status every 1.5s)"]
    C -->|completed / partial| D["Verification Report<br/>(Mode Banner + 3 Scores + Verdict)"]
    C -->|failed| E["Safe Extraction Error<br/>(No fake report + Retry/Edit)"]
    D --> F["Claim-by-Claim Explorer<br/>(Verbatim excerpts + citations)"]
    D --> G["Domain & Redirect Panel<br/>(TLS/spoof/shortener signals)"]
    D --> H["Re-verify Submission<br/>(New Report Version)"]
    H --> I["Version History<br/>(Compare v1 vs v2)"]
```

---

## 3. MVP Routes & Screens (5 Pages)

| Route | Screen | Primary Actions |
| :--- | :--- | :--- |
| `/` | **New Investigation** | 4-tab input form (`Text`, `URL`, `PDF`, `Image`), client-side file type/size check (`<= 10 MB`), short positioning intro + "What TrustTrace cannot establish" callout, quick links to recent investigations. |
| `/history` | **Submissions Dashboard** | Paginated table (`limit=20`), status filter (`queued`, `processing`, `completed`, `partial`, `failed`), input-type icon, created timestamp, latest verdict badge (when completed), click to open. |
| `/submissions/:id` | **Investigation & Report View** | Auto-switches from **Stage Progress Stepper** (`ingestion` → `reporting`) to full **Verification Report** once `completed`/`partial`. Includes `Re-verify` button, version selector dropdown, and printable/export JSON summary. |
| `/submissions/:id/claims` | **Focused Claim Inspector** | Filterable claim matrix (`All`, `Verified`, `Contradicted`, `Unverified`) showing `submitted_value` vs `verified_value`, authority tier chips (`Tier 1`–`Tier 5`), syndication dedupe tags, staleness badges, and clickable source links. |
| `/reports/:reportId` | **Permalinked Report Version** | Immutable view of a specific report snapshot (`version`, `engine_version`, `generated_at`, `previous_report_id` link) for sharing with placement cells or student groups. |

---

## 4. Verification Report Layout

1. **Top Operational Banner** *(conditional on `verification_mode` != `live`)*
   - Renders `simulation_notice` verbatim + collapsible `discovery` diagnostics (`queries_executed`, `queries_succeeded`, `total_candidates_unique`, `official_sources_count`, `independent_sources_count`, `syndicated_duplicates_count`, `fetch_failures`).
2. **Header Row**
   - Verdict badge (`supported` | `mixed_evidence` | `contradicted` | `needs_verification` | `insufficient_evidence` | `high_risk`)
   - Temporal status pill (`current` | `upcoming` | `expired` | `unknown`)
   - Metadata strip: `engine_version`, `version`, `generated_at`, `Re-verify` button
3. **Three Separated Score Cards** *(equal visual weight, distinct axes)*
   - **Risk Indicators:** `{risk_score} / 100` (helper text: *"0 means no recognized risk indicators — not guaranteed safe"*)
   - **Evidence Confidence:** `{round(evidence_confidence * 100)}%` (helper text: *"Strength & authority of retrieved sources"*)
   - **Verification Completeness:** `{resolved_material_claims} / {total_material_claims}` material claims (`{round(verification_completeness * 100)}%`) + chips for `unresolved_material_claims`
4. **Recommendation Callout** — displays `recommendation` string verbatim.
5. **Evidence Summary Strip** — counts for `official_confirmations`, `independent_corroborations`, `contradictions`, `insufficient_evidence_claims`, `independent_group_count`, `syndicated_duplicate_count`, `stale_evidence_count`.
6. **Claim-by-Claim Accordion** *(primary body)*
   - Collapsed row: claim type label, `submitted_value`, `verified_value` (highlighted if different), `truth_status` chip, citation count.
   - Expanded body: `explanation`, structured value JSON toggle, ordered citation cards showing:
     - `source_title` + clickable `final_url || url` (`target="_blank" rel="noopener noreferrer"`)
     - `source_type` + `authority_level` badge
     - `relation` chip (`supporting`, `contradicting`, `contextual`, `neutral`)
     - Verbatim `excerpt` blockquote
     - Redirect chain pill if `redirect_chain.length > 0`
     - Badges for `is_stale`, `is_fresh === null` (`Pub date unknown`), `is_syndicated_duplicate` (`Syndicated copy`), `fetched_via_safe_layer`
     - `retrieved_at` (UTC) & `content_hash` prefix (auditability)
7. **Two-Column Side Panels**
   - **Domain Intelligence (`domain_observation`):** hostname, registrable domain, `matches_official_domain`, spoof/typosquat/lookalike/punycode/shortener/plain-HTTP/HTTPS-downgrade flags, `domain_age_days`, `notes`.
   - **Risk Breakdown (`score_breakdown`):** table of `code`, `severity`, `+weight`, and `reason`.
8. **Footer — Scope & Limitations**
   - Concise reminder: TrustTrace cannot guarantee an announcement is completely safe, cannot bypass login walls/CAPTCHAs/WAF `403` blocks, and never treats missing search results as proof of fraud.

---

## 5. Exact Backend API Contract (Verified Against Active FastAPI Backend)

**Base URL:** `http://localhost:8000/api/v1`  
**Swagger / OpenAPI:** `http://localhost:8000/docs` · `http://localhost:8000/openapi.json`  
**Tracing Header:** Every response includes `X-Request-ID`.

### 5.1 Endpoints

| Method | Path | Request | Success | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | — | `200` | `{ status, application, environment, version, timestamp }` |
| `POST` | `/submissions` | `multipart/form-data` | `202` | Fields: `input_type` (`text`\|`url`\|`pdf`\|`image`), plus `text` OR `url` OR `file`. Returns `{ submission_id, job_id, status, message }`. |
| `GET` | `/submissions` | `?limit=20&offset=0&status=<SubmissionStatus>` | `200` | Paginated `SubmissionListResponse` (`limit` `1..100`). |
| `GET` | `/submissions/{submission_id}` | — | `200` | `SubmissionRead` (`id`, `input_type`, `original_text`, `original_url`, `has_file`, `content_hash`, `status`, `created_at`, `updated_at`). |
| `GET` | `/submissions/{submission_id}/status` | — | `200` | `SubmissionStatusResponse` — poll every `1500 ms` until `status` in `["completed", "partial", "failed"]`. |
| `GET` | `/submissions/{submission_id}/claims` | — | `200` | `ClaimRead[]` with `latest_assessment` and `evidence[]`. |
| `GET` | `/submissions/{submission_id}/report` | — | `200` | Latest `ReportRead` (contains full `report_data`). |
| `GET` | `/submissions/{submission_id}/reports` | — | `200` | `ReportListResponse` (`items: ReportVersionSummary[]`). |
| `POST` | `/submissions/{submission_id}/reverify` | — | `202` | Queues new job & new report version; returns `SubmissionCreateResponse`. |
| `GET` | `/reports/{report_id}` | — | `200` | Specific immutable `ReportRead` version. |
| `GET` | `/sources/{source_id}` | — | `200` | `SourceRead` including `domain_observations[]`. |

### 5.2 Standardized Error Envelope (`app/core/exceptions.py`)

```json
{
  "error": {
    "code": "MISSING_TEXT | MISSING_URL | MISSING_FILE | UNSUPPORTED_INPUT_TYPE | NOT_FOUND | PAYLOAD_TOO_LARGE | UNSUPPORTED_MEDIA_TYPE | VALIDATION_ERROR | INTERNAL_SERVER_ERROR",
    "message": "Human-readable explanation",
    "details": {},
    "request_id": "req_..."
  }
}
```
Always show `error.message` directly to the user and expose `error.request_id` in a small collapsible support/debug line.

### 5.3 Stage Progress Mapping (`JobStage`)

Ordered stages returned by `GET /submissions/{id}/status`:
1. `ingestion`
2. `extraction`
3. `normalization`
4. `claim_extraction`
5. `evidence_discovery`
6. `domain_intel`
7. `matching`
8. `verification`
9. `risk_scoring`
10. `reporting`

UI should describe `progress` (`0–100`) as an *estimate based on completed stages*, never an ETA.

### 5.4 TypeScript Contract (Matches `generator.py` `0.4.3-p0` & `schemas/*.py`)

```ts
export type InputType = "text" | "url" | "pdf" | "image";
export type SubmissionStatus = "queued" | "processing" | "completed" | "failed" | "partial";
export type TruthStatus = "verified" | "contradicted" | "unverified";
export type TemporalStatus = "current" | "upcoming" | "expired" | "unknown";
export type EvidenceRelation = "supporting" | "contradicting" | "contextual" | "neutral";
export type AuthorityLevel =
  | "tier_1_official"
  | "tier_2_authoritative"
  | "tier_3_reputable"
  | "tier_4_community"
  | "tier_5_unknown";
export type Verdict =
  | "supported"
  | "mixed_evidence"
  | "contradicted"
  | "needs_verification"
  | "insufficient_evidence"
  | "high_risk";
export type VerificationMode =
  | "live"
  | "fixture"
  | "offline_simulation"
  | "partial"
  | "unavailable";

export interface ReportCitation {
  source_title: string;
  source_type: string;
  authority_level: AuthorityLevel;
  url: string;
  final_url: string | null;
  http_status: number | null;
  redirect_chain: string[];
  excerpt: string;
  content_hash: string | null;
  source_content_hash: string | null;
  relation: EvidenceRelation;
  relevance_score: number;
  rank_score: number;
  is_stale: boolean;
  is_fresh: boolean | null;
  syndication_group: string | null;
  is_syndicated_duplicate: boolean;
  provider_name: string;
  query_category: string | null;
  fetched_via_safe_layer: boolean;
  published_at: string | null;
  retrieved_at: string;
}

export interface ReportClaim {
  type: string;
  submitted_value: string;
  structured_value: Record<string, unknown>;
  verified_value: string | null;
  truth_status: TruthStatus;
  temporal_status: TemporalStatus;
  confidence: number;
  explanation: string;
  evidence: ReportCitation[];
}

export interface ScoreBreakdownItem {
  code: string;
  weight: number;
  severity: string;
  reason: string;
}

export interface ReportDataPayload {
  submission_id: string | null;
  version: number;
  engine_version: string;
  verification_mode: VerificationMode;
  is_simulated: boolean;
  simulation_notice: string | null;
  verdict: Verdict;
  risk_score: number;
  score_breakdown: ScoreBreakdownItem[];
  evidence_confidence: number;
  verification_completeness: number;
  completeness_breakdown: {
    resolved_material_claims: number;
    total_material_claims: number;
    unresolved_material_claims: string[];
  };
  temporal_status: TemporalStatus;
  verification_summary: {
    official_confirmations: string[];
    independent_corroborations: string[];
    contradictions: string[];
    suspicious_signals: string[];
    insufficient_evidence_claims: string[];
    verification_completeness: number;
    independent_group_count: number;
    syndicated_duplicate_count: number;
    stale_evidence_count: number;
  };
  discovery: Record<string, unknown> | null;
  claims: ReportClaim[];
  domain_observation: Record<string, unknown> | null;
  risk_flags: Array<{ code: string; severity: string; weight: number; explanation: string }>;
  risk_indicators: string[];
  recommendation: string;
  generated_at: string;
}

export interface ReportRead {
  id: string;
  submission_id: string;
  previous_report_id: string | null;
  version: number;
  engine_version: string;
  risk_score: number;
  evidence_confidence: number;
  verdict: Verdict;
  report_data: ReportDataPayload;
  generated_at: string;
}
```

---

## 6. Integration Note & Lightweight Stack

- **Stack:** React + TypeScript + Vite + Tailwind CSS + React Router (lightweight enough for 8 GB RAM / i3 laptops).
- **CORS / Proxy:** `backend/app/main.py` does **not** currently mount `CORSMiddleware`. During local dev, use Vite's dev proxy (`/api` → `http://127.0.0.1:8000`) to avoid touching the frozen backend. For production deployment (Milestone 6), add `CORSMiddleware` restricted to the deployed frontend origin (outside `app/services/` so verification logic stays untouched).
- **Proposed `frontend/` structure:**
  ```text
  frontend/
  ├── index.html
  ├── vite.config.ts          # /api proxy -> http://127.0.0.1:8000
  ├── src/
  │   ├── api/                # Typed fetch wrapper + ErrorResponse parser + types.ts
  │   ├── components/         # ModeBanner, ScoreTriple, ClaimAccordion, CitationCard,
  │   │                       # StageStepper, DomainPanel, RiskBreakdownTable
  │   ├── pages/              # SubmitPage, HistoryPage, SubmissionPage, ClaimsPage, ReportPage
  │   ├── hooks/              # useSubmissionPolling
  │   └── App.tsx
  ```

---

## 7. User-Testing Metrics to Capture (Milestone 5)

- Median time from opening `/` to reading a finished report.
- Evidence comprehension: can students correctly distinguish *"unverified / insufficient evidence"* from *"fraudulent"*?
- Decision impact: percentage of users who verify directly on the official domain or pause before paying a fee.
- Reported false accusations and missed warnings (fed into a separate calibration queue — never directly tuned against the frozen M13.2 holdout).
