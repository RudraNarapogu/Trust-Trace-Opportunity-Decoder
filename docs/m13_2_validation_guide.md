# M13.2 — Independent Validation Guide (Schema v2.0)

TrustTrace engine **`0.4.3-p0`** is frozen for M13.2 real-world validation. Do **not** modify engine rules, scoring weights, or matching logic during pilot or holdout collection.

## Separate Workspaces (Pilot vs. Official 100-Case Holdout)

```text
data/
├── m13_2_pilot/          # counts_toward_real_holdout_quota: false (6-case workflow pilot)
│   ├── m13_2_pilot.json
│   ├── case_starter.json
│   ├── README_LOCAL.md
│   ├── snapshots/
│   └── reports/
└── m13_2_holdout/        # counts_toward_real_holdout_quota: true (official 100-case holdout)
    ├── m13_2_holdout.json
    ├── case_starter.json
    ├── README_LOCAL.md
    ├── snapshots/
    └── reports/
```

Both directories are excluded from Git via targeted rules in `.gitignore`:
```gitignore
/data/m13_2_holdout/
/data/m13_2_pilot/
```

Pilot cases (`split: "pilot_only"`) are rejected from `m13_2_holdout` (`split: "holdout_test"`) and vice versa.

## Target Quotas

| Category | Official Holdout (100) | Workflow Pilot (6) |
| :--- | :---: | :---: |
| `genuine_opportunities` | 25 | 2 |
| `fraudulent_opportunities` | 20 | 1 |
| `impersonation` | 15 | 1 |
| `expired_opportunities` | 10 | 1 |
| `contradictory_claims` | 10 | 0 |
| `insufficient_public_evidence` | 10 | 1 |
| `copied_syndicated_announcements` | 10 | 0 |
| **Total** | **100** | **6** |

## Required Schema v2.0 Metadata

### Source Provenance (`ground_truth_sources[]`)
Each source records:
- `url` (original URL) and `final_url` (post-redirect URL or `null`)
- `retrieved_date` (`YYYY-MM-DD`) and `retrieved_at` (ISO 8601 timestamp **with timezone**, e.g. `2026-12-26T10:30:00Z`)
- `http_status` (`100..599` or `null`) and `redirect_chain` (list of `http(s)` URLs)
- `source_organization` (non-empty) and `published_date` (`YYYY-MM-DD` or `null`)
- `supports_or_contradicts`, `source_type`, `authority_level`
- `evidence_excerpt` (required non-empty exact quote for `supporting` / `contradicting` sources)
- `snapshot_file` and `snapshot_sha256`

### Temporal Separation
Distinct case-level fields (never interchangeable):
- `original_publication_date` (`YYYY-MM-DD` or `null`)
- `collection_date` (`YYYY-MM-DD`)
- `opportunity_deadline` (`YYYY-MM-DD` or `null`)
- `evaluation_reference_date` (`YYYY-MM-DD`, must match dataset `reference_date`)

### Blinded Dual-Reviewer Labelling & Adjudication
- `reviewer_1`, `reviewer_2`, and `adjudicator` (when assigned) must be **three pairwise distinct identities**.
- `reviewer_1_labels`, `reviewer_2_labels` (each must set `predictions_hidden: true` and must not contain TrustTrace prediction keys).
- `review_disagreement` (boolean — cross-checked against actual differences between reviewer label bundles).
- `adjudication_status`: `"unanimous"` (no disagreement), `"pending_adjudication"` (disagreement awaiting an independent third reviewer — blocked from `lock-reviews`, `freeze`, and `evaluate`), or `"adjudicated"` (resolved by distinct `adjudicator` with `adjudication_notes`).
- `adjudicated_labels` (must match `ground_truth_verdict`, `expected_temporal_status`, and `expected_claim_statuses` once resolved).
- `amendments` (append-only audit log written by `amend` when locked labels need pre-evaluation correction; silent overwrites are rejected).

## Workflow Commands

```powershell
cd C:\Users\user\Desktop\project1\backend

# Pilot workspace (already initialized; counts_toward_real_holdout_quota: false)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py status --dir ..\data\m13_2_pilot

# Archive an immutable source snapshot (prints retrieved_date, retrieved_at, and SHA-256)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py snapshot --dir ..\data\m13_2_pilot --file path\to\source.txt

# Export a blinded reviewer-only packet (submission + archived source metadata, zero predictions/labels/excerpts)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py export-review-packet --dir ..\data\m13_2_pilot --case-file path\to\pilot_001.json

# Validate and add a dual-reviewed case (refused if locked, frozen, or if eval reports already exist)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py add --dir ..\data\m13_2_pilot --case-file path\to\pilot_001.json

# Validate all cases, provenance, timestamps, dual reviews, locks, and snapshot hashes
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py validate --dir ..\data\m13_2_pilot

# Lock reviewer submissions before freeze/evaluation (blocks pending_adjudication)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py lock-reviews --dir ..\data\m13_2_pilot

# Optional pre-evaluation correction (records immutable amendment; refused post-eval or post-freeze)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py amend --dir ..\data\m13_2_pilot --case-id pilot_001 --field reviewer_1_labels --value-file path\to\new_labels.json --reason "<why>" --by "<INITIALS>"

# Freeze before running TrustTrace (NEVER use --allow-partial for the official 100-case holdout)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py freeze --dir ..\data\m13_2_pilot

# Evaluate frozen engine (requires review_locks.json; zero label leakage; do not merge modes)
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py evaluate --dir ..\data\m13_2_pilot --mode snapshot
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py evaluate --dir ..\data\m13_2_pilot --mode offline
.\.venv\Scripts\python.exe scripts\m13_2_workflow.py evaluate --dir ..\data\m13_2_pilot --mode live
```

> **Note:** `--mode snapshot` isolates extraction, matching, attribution, and risk scoring against archived local snapshots — it does **not** measure live search discovery recall. Use `--mode live` separately for end-to-end discovery recall.
