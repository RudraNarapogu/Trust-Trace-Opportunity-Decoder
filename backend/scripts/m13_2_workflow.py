"""Reproducible M13.2 real-world holdout & pilot collection, labelling, freeze, and evaluation CLI.

Schema v2.0 enforces:
  - Full source provenance (`url`, `final_url`, `retrieved_at` ISO 8601 with TZ,
    `http_status`, `redirect_chain`, `source_organization`, `published_date`,
    `evidence_excerpt`, `snapshot_file`, `snapshot_sha256`).
  - Distinct temporal fields (`original_publication_date`, `collection_date`,
    `opportunity_deadline`, `evaluation_reference_date`) with consistency checks.
  - Blinded dual-reviewer labelling & adjudication (`reviewer_1`, `reviewer_2`,
    `reviewer_1_labels`, `reviewer_2_labels`, `review_disagreement`, `adjudicator`,
    `adjudicated_labels`, `adjudication_notes`).
  - Strict separation between `pilot` (`counts_toward_real_holdout_quota: false`)
    and `holdout` (`counts_toward_real_holdout_quota: true`).

Runs the frozen TrustTrace engine (`app.services.pipeline.verify_announcement`)
read-only with zero label leakage — without modifying any engine rules, scoring
weights, or frozen M13.1 baselines.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.enums import (
    AuthorityLevel,
    ClaimType,
    SourceType,
    TemporalStatus,
    TruthStatus,
    Verdict,
    VerificationMode,
)
from app.services.discovery.providers import EvidenceCandidate, UnconfiguredSearchProvider
from app.services.pipeline import verify_announcement
from app.services.reporting.generator import ENGINE_VERSION

SCHEMA_VERSION = "2.0"
TEMPLATE_PATH = BACKEND_ROOT / "tests" / "fixtures" / "m13_2_independent_template.json"
DEFAULT_HOLDOUT_DIR = REPO_ROOT / "data" / "m13_2_holdout"
DEFAULT_PILOT_DIR = REPO_ROOT / "data" / "m13_2_pilot"
HOLDOUT_FILENAME = "m13_2_holdout.json"
PILOT_FILENAME = "m13_2_pilot.json"
MANIFEST_FILENAME = "freeze_manifest.json"
REVIEW_LOCKS_FILENAME = "review_locks.json"
EVAL_LEDGER_FILENAME = "evaluation_ledger.jsonl"
EVAL_ANCHOR_FILENAME = ".evaluation_ledger_anchor.json"
STARTER_FILENAME = "case_starter.json"

ALLOWED_ADJUDICATION_STATUSES = {"unanimous", "pending_adjudication", "adjudicated"}
ALLOWED_AMENDMENT_FIELDS = {"reviewer_1_labels", "reviewer_2_labels", "adjudicated_labels", "adjudication"}
ALLOWED_SOURCE_KEYS = {
    "url",
    "final_url",
    "title",
    "source_organization",
    "published_date",
    "retrieved_date",
    "retrieved_at",
    "http_status",
    "redirect_chain",
    "supports_or_contradicts",
    "source_type",
    "authority_level",
    "evidence_excerpt",
    "snapshot_file",
    "snapshot_sha256",
}

PILOT_TARGET_QUOTAS = {
    "genuine_opportunities": 2,
    "fraudulent_opportunities": 1,
    "impersonation": 1,
    "expired_opportunities": 1,
    "insufficient_public_evidence": 1,
    "contradictory_claims": 0,
    "copied_syndicated_announcements": 0,
}

ALLOWED_COLLECTION_SOURCES = {
    "whatsapp",
    "telegram",
    "email",
    "linkedin",
    "college_group",
    "web",
    "poster",
    "pdf",
    "other",
}
ALLOWED_SUPPORT_LABELS = {"supporting", "contradicting", "contextual", "neutral"}
ALLOWED_SOURCE_TYPES = {e.value for e in SourceType}
ALLOWED_AUTHORITY_LEVELS = {e.value for e in AuthorityLevel}
ALLOWED_CLAIM_TYPES = {e.value for e in ClaimType}
ALLOWED_TRUTH_STATUSES = {e.value for e in TruthStatus}
ALLOWED_VERDICTS = {e.value for e in Verdict}
ALLOWED_TEMPORAL_STATUSES = {e.value for e in TemporalStatus}
ALLOWED_SNAPSHOT_EXTS = {".txt", ".html", ".htm", ".md"}

_FORBIDDEN_REVIEWER_KEYS = {
    "trusttrace_verdict",
    "predicted_verdict",
    "engine_verdict",
    "actual_verdict",
    "risk_score",
    "evidence_confidence",
    "verification_completeness",
    "trusttrace_output",
}
_PREDICTION_MARKER_RE = re.compile(
    r"(?:"
    r"\b(?:trusttrace_verdict|predicted_verdict|engine_verdict|trusttrace_output)\s*[:=]"
    r"|\brisk_score\s*[:=]\s*\d+"
    r"|\bevidence_confidence\s*[:=]\s*\d+(?:\.\d+)?"
    r"|\bverification_completeness\s*[:=]\s*\d+(?:\.\d+)?"
    r")",
    re.IGNORECASE,
)
_PILOT_ID_RE = re.compile(r"^pilot[_-]", re.IGNORECASE)

_SYNTHETIC_ID_RE = re.compile(r"^(?:TT-SYN-\d+|TT-00[1-6])$", re.IGNORECASE)
_SYNTHETIC_MARKER_RE = re.compile(
    r"\b(?:practice_only|synthetic_practice|illustrative\s+synthetic)\b", re.IGNORECASE
)
_EXAMPLE_DOMAIN_RE = re.compile(
    r"https?://(?:[^/\s]+\.)?(?:example\.(?:com|org|net)|example)(?:[/:]|$)", re.IGNORECASE
)

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PUBLIC_MAILBOX_PREFIXES = {
    "info",
    "careers",
    "career",
    "jobs",
    "hr",
    "support",
    "help",
    "contact",
    "admissions",
    "admission",
    "scholarships",
    "scholarship",
    "press",
    "media",
    "security",
    "legal",
    "noreply",
    "no-reply",
    "team",
    "hello",
    "events",
    "hackathon",
    "admin",
}
_PERSONAL_EMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "yahoo.co.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "proton.me",
    "protonmail.com",
    "rediffmail.com",
}
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,5}\)?[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"
)
_UPI_RE = re.compile(
    r"\b[A-Za-z0-9._-]{2,}@(?:okaxis|okicici|oksbi|okhdfcbank|ybl|ibl|axl|paytm|upi|apl|fbl)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME_TZ_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_json_bytes(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _norm_text(value: object) -> str:
    return " ".join(str(value or "").lower().split()).strip()


def _dataset_hash(data: dict[str, Any]) -> str:
    payload = {
        "schema_version": data.get("schema_version"),
        "dataset_type": data.get("dataset_type"),
        "counts_toward_real_holdout_quota": data.get("counts_toward_real_holdout_quota"),
        "reference_date": data.get("reference_date"),
        "target_quotas": data.get("target_quotas"),
        "cases": data.get("cases", []),
    }
    return _sha256_bytes(_canonical_json_bytes(payload))


def _resolve_dataset_path(workspace_dir: Path) -> Path:
    holdout_path = workspace_dir / HOLDOUT_FILENAME
    pilot_path = workspace_dir / PILOT_FILENAME
    if holdout_path.exists() and pilot_path.exists():
        raise SystemExit(
            f"Ambiguous workspace {workspace_dir}: contains both {HOLDOUT_FILENAME} and {PILOT_FILENAME}. "
            "Keep pilot and holdout in separate directories."
        )
    if pilot_path.exists():
        return pilot_path
    if holdout_path.exists():
        return holdout_path
    raise SystemExit(
        f"No dataset found in {workspace_dir} (expected {HOLDOUT_FILENAME} or {PILOT_FILENAME}). Run 'init' first."
    )


def _load_dataset(workspace_dir: Path) -> tuple[Path, dict[str, Any]]:
    ds_path = _resolve_dataset_path(workspace_dir)
    return ds_path, json.loads(ds_path.read_text(encoding="utf-8"))


def _save_dataset(ds_path: Path, data: dict[str, Any]) -> None:
    ds_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _expected_split(data: dict[str, Any]) -> str:
    return "pilot_only" if not data.get("counts_toward_real_holdout_quota", True) else "holdout_test"


def _is_valid_iso_date(value: object) -> bool:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _parse_iso_datetime_tz(value: object) -> datetime | None:
    if not isinstance(value, str) or not _ISO_DATETIME_TZ_RE.match(value):
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _detect_pii(text: str) -> list[str]:
    findings: list[str] = []
    if not text:
        return findings

    for match in _EMAIL_RE.finditer(text):
        local, domain = match.group(1).lower(), match.group(2).lower()
        if domain in _PERSONAL_EMAIL_DOMAINS or local not in _PUBLIC_MAILBOX_PREFIXES:
            if domain not in {"example.com", "example.org", "example.net"}:
                findings.append(f"email:{domain}")

    if _PHONE_RE.search(text):
        findings.append("phone_number")

    if _UPI_RE.search(text):
        findings.append("upi_handle")

    return sorted(set(findings))


def _store_snapshot(workspace_dir: Path, source_file: Path) -> tuple[str, str, int]:
    if not source_file.exists():
        raise SystemExit(f"Snapshot file not found: {source_file}")
    ext = source_file.suffix.lower() or ".txt"
    if ext not in ALLOWED_SNAPSHOT_EXTS:
        raise SystemExit(
            f"Unsupported snapshot extension '{ext}'. Allowed: {sorted(ALLOWED_SNAPSHOT_EXTS)}"
        )
    raw = source_file.read_bytes()
    digest = _sha256_bytes(raw)
    snap_dir = workspace_dir / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    rel_path = f"snapshots/{digest}{ext}"
    dest = workspace_dir / rel_path
    if dest.exists():
        existing_hash = _sha256_file(dest)
        if existing_hash != digest:
            raise SystemExit(f"Snapshot integrity collision at {dest}")
    else:
        dest.write_bytes(raw)
    return rel_path, digest, len(raw)


def _find_forbidden_keys_recursive(obj: object, prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            path = f"{prefix}.{key_str}" if prefix else key_str
            if key_str in _FORBIDDEN_REVIEWER_KEYS:
                hits.append(path)
            hits.extend(_find_forbidden_keys_recursive(v, path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_find_forbidden_keys_recursive(item, f"{prefix}[{idx}]"))
    return hits


def _validate_label_bundle(
    cid: str,
    bundle_name: str,
    bundle: object,
    *,
    require_blind_flag: bool,
) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if not isinstance(bundle, dict):
        return None, [f"{cid}: '{bundle_name}' must be an object"]

    forbidden = sorted(_find_forbidden_keys_recursive(bundle))
    if forbidden:
        errors.append(
            f"{cid}: '{bundle_name}' contains forbidden TrustTrace prediction keys: {forbidden}"
        )

    if require_blind_flag and bundle.get("predictions_hidden") is not True:
        errors.append(
            f"{cid}: '{bundle_name}.predictions_hidden' must be true to confirm blind labelling"
        )

    verdict = bundle.get("verdict")
    if verdict not in ALLOWED_VERDICTS:
        errors.append(f"{cid}: '{bundle_name}.verdict' invalid ('{verdict}')")

    temp_status = bundle.get("temporal_status")
    if temp_status not in ALLOWED_TEMPORAL_STATUSES:
        errors.append(f"{cid}: '{bundle_name}.temporal_status' invalid ('{temp_status}')")

    claim_statuses = bundle.get("claim_statuses")
    if not isinstance(claim_statuses, dict):
        errors.append(f"{cid}: '{bundle_name}.claim_statuses' must be an object")
    else:
        for ct, st in claim_statuses.items():
            if ct not in ALLOWED_CLAIM_TYPES:
                errors.append(f"{cid}: '{bundle_name}.claim_statuses' invalid claim type '{ct}'")
            if st not in ALLOWED_TRUTH_STATUSES:
                errors.append(
                    f"{cid}: '{bundle_name}.claim_statuses[{ct}]' invalid status '{st}'"
                )

    return bundle, errors


def _labels_disagree(b1: dict[str, Any], b2: dict[str, Any]) -> list[str]:
    diffs: list[str] = []
    if b1.get("verdict") != b2.get("verdict"):
        diffs.append(f"verdict({b1.get('verdict')} vs {b2.get('verdict')})")
    if b1.get("temporal_status") != b2.get("temporal_status"):
        diffs.append(f"temporal_status({b1.get('temporal_status')} vs {b2.get('temporal_status')})")
    cs1 = b1.get("claim_statuses") if isinstance(b1.get("claim_statuses"), dict) else {}
    cs2 = b2.get("claim_statuses") if isinstance(b2.get("claim_statuses"), dict) else {}
    for key in sorted(set(cs1) | set(cs2)):
        if cs1.get(key) != cs2.get(key):
            diffs.append(f"claim.{key}({cs1.get(key)} vs {cs2.get(key)})")
    return diffs


def _review_record_hash(case: dict[str, Any]) -> str:
    """Hash reviewer records, amendments, temporal fields, and source provenance."""
    payload = {
        "submitted_text": case.get("submitted_text"),
        "original_publication_date": case.get("original_publication_date"),
        "collection_date": case.get("collection_date"),
        "opportunity_deadline": case.get("opportunity_deadline"),
        "evaluation_reference_date": case.get("evaluation_reference_date"),
        "ground_truth_sources": case.get("ground_truth_sources"),
        "reviewer_1": case.get("reviewer_1"),
        "reviewer_2": case.get("reviewer_2"),
        "reviewer_1_labels": case.get("reviewer_1_labels"),
        "reviewer_2_labels": case.get("reviewer_2_labels"),
        "review_disagreement": case.get("review_disagreement"),
        "adjudication_status": case.get("adjudication_status"),
        "adjudicator": case.get("adjudicator"),
        "adjudicated_labels": case.get("adjudicated_labels"),
        "adjudication_notes": case.get("adjudication_notes"),
        "amendments": case.get("amendments", []),
    }
    return _sha256_bytes(_canonical_json_bytes(payload))


def _lock_state_sha256(state: dict[str, Any]) -> str:
    payload = {
        "locked_at": state.get("locked_at"),
        "dataset_sha256_at_lock": state.get("dataset_sha256_at_lock"),
        "previous_lock_sha256": state.get("previous_lock_sha256"),
        "case_review_hashes": state.get("case_review_hashes"),
    }
    return _sha256_bytes(_canonical_json_bytes(payload))


def _verify_lock_chain(locks: dict[str, Any]) -> None:
    history = locks.get("lock_history")
    if not isinstance(history, list):
        raise SystemExit("REVIEW LOCK VIOLATION: 'lock_history' missing or invalid")
    prev_hash: str | None = None
    for idx, entry in enumerate(history):
        if not isinstance(entry, dict):
            raise SystemExit(f"REVIEW LOCK VIOLATION: lock_history[{idx}] is not an object")
        if entry.get("previous_lock_sha256") != prev_hash:
            raise SystemExit(
                f"REVIEW LOCK VIOLATION: lock_history[{idx}] chain break "
                f"(expected previous={prev_hash}, got {entry.get('previous_lock_sha256')})"
            )
        computed = _lock_state_sha256(entry)
        if entry.get("lock_sha256") != computed:
            raise SystemExit(
                f"REVIEW LOCK VIOLATION: lock_history[{idx}] hash mismatch "
                f"(expected {entry.get('lock_sha256')}, got {computed})"
            )
        prev_hash = computed

    if locks.get("previous_lock_sha256") != prev_hash:
        raise SystemExit(
            f"REVIEW LOCK VIOLATION: current lock previous_lock_sha256 ({locks.get('previous_lock_sha256')}) "
            f"does not link to lock_history tail ({prev_hash})"
        )
    cur_computed = _lock_state_sha256(locks)
    if locks.get("current_lock_sha256") != cur_computed:
        raise SystemExit(
            f"REVIEW LOCK VIOLATION: current_lock_sha256 mismatch "
            f"(expected {locks.get('current_lock_sha256')}, got {cur_computed})"
        )


def _verify_review_locks(workspace_dir: Path, data: dict[str, Any], *, required: bool) -> dict[str, Any] | None:
    lock_path = workspace_dir / REVIEW_LOCKS_FILENAME
    if not lock_path.exists():
        if required:
            raise SystemExit(
                f"Missing {REVIEW_LOCKS_FILENAME}. Lock reviewer submissions with 'lock-reviews' "
                "before running evaluation."
            )
        return None
    locks = json.loads(lock_path.read_text(encoding="utf-8"))
    _verify_lock_chain(locks)
    expected_hashes: dict[str, str] = locks.get("case_review_hashes", {})
    cases_by_id = {str(c.get("id")): c for c in data.get("cases", [])}
    for cid, exp_hash in expected_hashes.items():
        if cid not in cases_by_id:
            raise SystemExit(f"REVIEW LOCK VIOLATION: locked case '{cid}' was removed")
        actual_hash = _review_record_hash(cases_by_id[cid])
        if actual_hash != exp_hash:
            raise SystemExit(
                f"REVIEW LOCK VIOLATION: case '{cid}' reviewer/source/amendment records were modified outside 'amend' "
                f"(expected {exp_hash}, got {actual_hash})"
            )
    extra = sorted(set(cases_by_id) - set(expected_hashes))
    if extra:
        raise SystemExit(
            f"REVIEW LOCK VIOLATION: unlocked case(s) present after review lock: {extra}"
        )
    return locks


def _eval_ledger_paths(workspace_dir: Path) -> tuple[Path, Path]:
    reports_dir = workspace_dir / "reports"
    return reports_dir / EVAL_LEDGER_FILENAME, reports_dir / EVAL_ANCHOR_FILENAME


def _ledger_entry_hash(entry: dict[str, Any]) -> str:
    payload = {
        "index": entry.get("index"),
        "evaluated_at": entry.get("evaluated_at"),
        "dataset_sha256": entry.get("dataset_sha256"),
        "engine_version": entry.get("engine_version"),
        "evaluation_mode": entry.get("evaluation_mode"),
        "report_path": entry.get("report_path"),
        "report_sha256": entry.get("report_sha256"),
        "previous_entry_sha256": entry.get("previous_entry_sha256"),
    }
    return _sha256_bytes(_canonical_json_bytes(payload))


def _verify_evaluation_ledger(workspace_dir: Path) -> list[dict[str, Any]]:
    ledger_path, anchor_path = _eval_ledger_paths(workspace_dir)
    if not ledger_path.exists():
        if anchor_path.exists():
            raise SystemExit(
                f"EVALUATION LEDGER VIOLATION: {EVAL_LEDGER_FILENAME} was deleted while anchor exists"
            )
        return []

    raw_lines = [ln for ln in ledger_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    entries: list[dict[str, Any]] = []
    prev_hash: str | None = None
    for idx, line in enumerate(raw_lines):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"EVALUATION LEDGER VIOLATION: invalid JSON on line {idx + 1}: {exc}") from exc
        if entry.get("index") != idx:
            raise SystemExit(
                f"EVALUATION LEDGER VIOLATION: index mismatch on line {idx + 1} (got {entry.get('index')})"
            )
        if entry.get("previous_entry_sha256") != prev_hash:
            raise SystemExit(f"EVALUATION LEDGER VIOLATION: chain break on entry {idx}")
        computed = _ledger_entry_hash(entry)
        if entry.get("entry_sha256") != computed:
            raise SystemExit(f"EVALUATION LEDGER VIOLATION: entry_sha256 mismatch on entry {idx}")
        rep_path = Path(str(entry.get("report_path", "")))
        if rep_path.exists() and _sha256_file(rep_path) != entry.get("report_sha256"):
            raise SystemExit(
                f"EVALUATION LEDGER VIOLATION: report hash mismatch for '{rep_path}'"
            )
        entries.append(entry)
        prev_hash = computed

    if anchor_path.exists():
        anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        if anchor.get("entry_count") != len(entries) or anchor.get("head_sha256") != prev_hash:
            raise SystemExit(
                "EVALUATION LEDGER VIOLATION: ledger count/head hash does not match anchor "
                f"(expected count={anchor.get('entry_count')} head={anchor.get('head_sha256')}, "
                f"got count={len(entries)} head={prev_hash})"
            )
    return entries


def _append_evaluation_ledger(
    workspace_dir: Path,
    *,
    evaluated_at: str,
    dataset_sha256: str,
    engine_version: str,
    evaluation_mode: str,
    report_path: Path,
    report_sha256: str,
) -> dict[str, Any]:
    entries = _verify_evaluation_ledger(workspace_dir)
    ledger_path, anchor_path = _eval_ledger_paths(workspace_dir)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = entries[-1]["entry_sha256"] if entries else None
    entry: dict[str, Any] = {
        "index": len(entries),
        "evaluated_at": evaluated_at,
        "dataset_sha256": dataset_sha256,
        "engine_version": engine_version,
        "evaluation_mode": evaluation_mode,
        "report_path": str(report_path.resolve()),
        "report_sha256": report_sha256,
        "previous_entry_sha256": prev_hash,
    }
    entry["entry_sha256"] = _ledger_entry_hash(entry)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
    anchor_path.write_text(
        json.dumps(
            {
                "entry_count": len(entries) + 1,
                "head_sha256": entry["entry_sha256"],
                "updated_at": evaluated_at,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return entry


def _ensure_no_prior_evaluation(workspace_dir: Path, action: str) -> None:
    entries = _verify_evaluation_ledger(workspace_dir)
    if entries:
        raise SystemExit(
            f"Blind-review guardrail: {len(entries)} evaluation(s) already recorded in "
            f"{EVAL_LEDGER_FILENAME}. Refusing '{action}' after TrustTrace evaluation."
        )
    existing_evals = list((workspace_dir / "reports").glob("m13_2_eval_*.json"))
    if existing_evals:
        raise SystemExit(
            f"Blind-review guardrail: {len(existing_evals)} evaluation report(s) already exist in "
            f"{workspace_dir / 'reports'}. Refusing '{action}' after evaluation."
        )


def _load_pilot_hashes(workspace_dir: Path, pilot_dir_override: Path | None = None) -> dict[str, str]:
    """Return {normalized_text_sha256: pilot_case_id} from the sibling/configured pilot dataset."""
    candidates: list[Path] = []
    if pilot_dir_override is not None:
        candidates.append(pilot_dir_override.resolve() / PILOT_FILENAME)
    else:
        candidates.append(workspace_dir.parent / "m13_2_pilot" / PILOT_FILENAME)
        candidates.append(DEFAULT_PILOT_DIR / PILOT_FILENAME)

    mapping: dict[str, str] = {}
    for p in candidates:
        if not p.exists():
            continue
        try:
            pdata = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for c in pdata.get("cases", []):
            txt = c.get("submitted_text")
            if isinstance(txt, str) and txt.strip():
                h = _sha256_bytes(_norm_text(txt).encode("utf-8"))
                mapping[h] = str(c.get("id") or "pilot_case")
    return mapping


def _validate_case(
    case: dict[str, Any],
    *,
    dataset: dict[str, Any],
    workspace_dir: Path,
    seen_ids: set[str] | None = None,
    seen_text_hashes: set[str] | None = None,
    pilot_text_hashes: dict[str, str] | None = None,
    check_pii: bool = True,
) -> tuple[list[str], list[str]]:
    """Validate one v2.0 holdout/pilot case. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    target_quotas = dataset["target_quotas"]
    expected_split = _expected_split(dataset)
    is_real_holdout = bool(dataset.get("counts_toward_real_holdout_quota", True))
    dataset_ref_date = dataset.get("reference_date")

    cid = case.get("id")
    if not isinstance(cid, str) or not cid.strip():
        errors.append("missing or empty 'id'")
        cid = "<unknown>"
    else:
        if _SYNTHETIC_ID_RE.match(cid.strip()):
            errors.append(f"{cid}: synthetic/practice ID rejected")
        if is_real_holdout and _PILOT_ID_RE.match(cid.strip()):
            errors.append(
                f"{cid}: pilot-prefixed case ID is prohibited in the official holdout"
            )
        if seen_ids is not None:
            if cid in seen_ids:
                errors.append(f"{cid}: duplicate case id")
            seen_ids.add(cid)

    cat = case.get("category")
    if cat not in target_quotas:
        errors.append(f"{cid}: invalid category '{cat}' (allowed: {sorted(target_quotas)})")
    elif not dataset.get("counts_toward_real_holdout_quota", True) and target_quotas[cat] == 0:
        warnings.append(f"{cid}: category '{cat}' has quota 0 in this pilot dataset")

    if case.get("split") != expected_split:
        errors.append(
            f"{cid}: 'split' must be '{expected_split}' for this workspace "
            f"(got '{case.get('split')}'). Never transfer pilot cases into holdout automatically."
        )

    if not isinstance(case.get("is_legitimate"), bool):
        errors.append(f"{cid}: 'is_legitimate' must be a JSON boolean (true/false)")

    submitted_text = case.get("submitted_text")
    if not isinstance(submitted_text, str) or not submitted_text.strip():
        errors.append(f"{cid}: 'submitted_text' must be non-empty text")
    else:
        text_hash = _sha256_bytes(_norm_text(submitted_text).encode("utf-8"))
        if seen_text_hashes is not None:
            if text_hash in seen_text_hashes:
                errors.append(f"{cid}: duplicate normalized submitted_text")
            seen_text_hashes.add(text_hash)
        if is_real_holdout and pilot_text_hashes and text_hash in pilot_text_hashes:
            errors.append(
                f"{cid}: submitted_text matches pilot case '{pilot_text_hashes[text_hash]}' "
                "(pilot-to-holdout transfer rejected)"
            )

    collected_from = case.get("source_collected_from")
    if collected_from not in ALLOWED_COLLECTION_SOURCES:
        errors.append(
            f"{cid}: invalid 'source_collected_from' '{collected_from}' "
            f"(allowed: {sorted(ALLOWED_COLLECTION_SOURCES)})"
        )

    orig_url = case.get("original_announcement_url")
    if orig_url is not None and (
        not isinstance(orig_url, str) or not orig_url.startswith(("http://", "https://"))
    ):
        errors.append(f"{cid}: 'original_announcement_url' must be null or http(s) URL")

    # ---- Temporal separation & consistency ----
    orig_pub_date = case.get("original_publication_date")
    if orig_pub_date is not None and not _is_valid_iso_date(orig_pub_date):
        errors.append(f"{cid}: 'original_publication_date' must be null or ISO YYYY-MM-DD")

    collection_date = case.get("collection_date")
    if not _is_valid_iso_date(collection_date):
        errors.append(f"{cid}: 'collection_date' must be ISO YYYY-MM-DD")

    opp_deadline = case.get("opportunity_deadline")
    if opp_deadline is not None and not _is_valid_iso_date(opp_deadline):
        errors.append(f"{cid}: 'opportunity_deadline' must be null or ISO YYYY-MM-DD")

    eval_ref_date = case.get("evaluation_reference_date")
    if not _is_valid_iso_date(eval_ref_date):
        errors.append(f"{cid}: 'evaluation_reference_date' must be ISO YYYY-MM-DD")
    elif dataset_ref_date and eval_ref_date != dataset_ref_date:
        errors.append(
            f"{cid}: 'evaluation_reference_date' ({eval_ref_date}) != dataset 'reference_date' ({dataset_ref_date})"
        )

    if _is_valid_iso_date(orig_pub_date) and _is_valid_iso_date(collection_date):
        if date.fromisoformat(orig_pub_date) > date.fromisoformat(collection_date):
            errors.append(
                f"{cid}: 'original_publication_date' ({orig_pub_date}) is after 'collection_date' ({collection_date})"
            )
    if _is_valid_iso_date(orig_pub_date) and _is_valid_iso_date(opp_deadline):
        if date.fromisoformat(opp_deadline) < date.fromisoformat(orig_pub_date):
            errors.append(
                f"{cid}: 'opportunity_deadline' ({opp_deadline}) is before 'original_publication_date' ({orig_pub_date})"
            )

    # ---- Expected verdict / temporal / claims ----
    gt_verdict = case.get("ground_truth_verdict")
    exp_verdict = case.get("expected_verdict")
    if gt_verdict not in ALLOWED_VERDICTS:
        errors.append(f"{cid}: invalid 'ground_truth_verdict' '{gt_verdict}'")
    if exp_verdict not in ALLOWED_VERDICTS:
        errors.append(f"{cid}: invalid 'expected_verdict' '{exp_verdict}'")
    if gt_verdict != exp_verdict:
        errors.append(
            f"{cid}: 'ground_truth_verdict' ({gt_verdict}) != 'expected_verdict' ({exp_verdict})"
        )

    temp_status = case.get("expected_temporal_status")
    if temp_status not in ALLOWED_TEMPORAL_STATUSES:
        errors.append(f"{cid}: invalid 'expected_temporal_status' '{temp_status}'")
    elif _is_valid_iso_date(opp_deadline) and _is_valid_iso_date(eval_ref_date):
        dl = date.fromisoformat(opp_deadline)
        ref = date.fromisoformat(eval_ref_date)
        if temp_status == "expired" and dl >= ref:
            errors.append(
                f"{cid}: 'expected_temporal_status' is 'expired' but opportunity_deadline ({dl}) >= evaluation_reference_date ({ref})"
            )
        if temp_status in {"current", "upcoming"} and dl < ref:
            errors.append(
                f"{cid}: 'expected_temporal_status' is '{temp_status}' but opportunity_deadline ({dl}) < evaluation_reference_date ({ref})"
            )

    notes = case.get("notes", "")
    if not isinstance(notes, str):
        errors.append(f"{cid}: 'notes' must be a string")
    elif _SYNTHETIC_MARKER_RE.search(notes) or _SYNTHETIC_MARKER_RE.search(str(collected_from)):
        errors.append(f"{cid}: synthetic/practice marker detected in case")

    claim_types = case.get("expected_claim_types")
    if not isinstance(claim_types, list) or not claim_types:
        errors.append(f"{cid}: 'expected_claim_types' must be a non-empty list")
    else:
        for ct in claim_types:
            if ct not in ALLOWED_CLAIM_TYPES:
                errors.append(f"{cid}: invalid claim type '{ct}' in expected_claim_types")

    field_values = case.get("expected_field_values")
    if not isinstance(field_values, dict):
        errors.append(f"{cid}: 'expected_field_values' must be an object")
    else:
        for ft in field_values:
            if ft not in ALLOWED_CLAIM_TYPES:
                errors.append(f"{cid}: invalid claim type '{ft}' in expected_field_values")
        dl_val = field_values.get("deadline")
        if dl_val and _is_valid_iso_date(dl_val) and _is_valid_iso_date(opp_deadline):
            if dl_val != opp_deadline:
                errors.append(
                    f"{cid}: expected_field_values.deadline ({dl_val}) != opportunity_deadline ({opp_deadline})"
                )

    claim_statuses = case.get("expected_claim_statuses")
    if not isinstance(claim_statuses, dict):
        errors.append(f"{cid}: 'expected_claim_statuses' must be an object")
    else:
        for ct, st in claim_statuses.items():
            if ct not in ALLOWED_CLAIM_TYPES:
                errors.append(f"{cid}: invalid claim type '{ct}' in expected_claim_statuses")
            if st not in ALLOWED_TRUTH_STATUSES:
                errors.append(f"{cid}: invalid truth status '{st}' for claim '{ct}'")

    # ---- Independent dual-reviewer & adjudication ----
    r1 = case.get("reviewer_1")
    r2 = case.get("reviewer_2")
    if not isinstance(r1, str) or not r1.strip():
        errors.append(f"{cid}: 'reviewer_1' must be a non-empty string")
    if not isinstance(r2, str) or not r2.strip():
        errors.append(f"{cid}: 'reviewer_2' must be a non-empty string")
    if (
        isinstance(r1, str)
        and isinstance(r2, str)
        and r1.strip()
        and r2.strip()
        and r1.strip().lower() == r2.strip().lower()
    ):
        errors.append(f"{cid}: 'reviewer_1' and 'reviewer_2' must be distinct reviewers")

    b1, b1_errs = _validate_label_bundle(
        cid, "reviewer_1_labels", case.get("reviewer_1_labels"), require_blind_flag=True
    )
    b2, b2_errs = _validate_label_bundle(
        cid, "reviewer_2_labels", case.get("reviewer_2_labels"), require_blind_flag=True
    )
    errors.extend(b1_errs)
    errors.extend(b2_errs)

    disagree_flag = case.get("review_disagreement")
    if not isinstance(disagree_flag, bool):
        errors.append(f"{cid}: 'review_disagreement' must be a JSON boolean (true/false)")

    adj_status = case.get("adjudication_status")
    if adj_status is None:
        # Infer default only for unanimous cases lacking explicit field
        adj_status = "unanimous" if disagree_flag is False else None
    if adj_status not in ALLOWED_ADJUDICATION_STATUSES:
        errors.append(
            f"{cid}: 'adjudication_status' must be one of {sorted(ALLOWED_ADJUDICATION_STATUSES)} "
            f"(got '{adj_status}')"
        )

    adjudicator = case.get("adjudicator")
    adj_notes = case.get("adjudication_notes")
    if adj_notes is not None and not isinstance(adj_notes, str):
        errors.append(f"{cid}: 'adjudication_notes' must be a string or null")

    adj_raw = case.get("adjudicated_labels")
    adj_b: dict[str, Any] | None = None
    if adj_status == "pending_adjudication":
        if adj_raw is not None:
            adj_b, adj_errs = _validate_label_bundle(
                cid, "adjudicated_labels", adj_raw, require_blind_flag=False
            )
            errors.extend(adj_errs)
    else:
        adj_b, adj_errs = _validate_label_bundle(
            cid, "adjudicated_labels", adj_raw, require_blind_flag=False
        )
        errors.extend(adj_errs)

    # Pairwise 3-way reviewer identity check when adjudicator is assigned
    if isinstance(adjudicator, str) and adjudicator.strip():
        adj_norm = adjudicator.strip().lower()
        if isinstance(r1, str) and r1.strip() and adj_norm == r1.strip().lower():
            errors.append(
                f"{cid}: 'adjudicator' ({adjudicator}) must be distinct from 'reviewer_1' ({r1})"
            )
        if isinstance(r2, str) and r2.strip() and adj_norm == r2.strip().lower():
            errors.append(
                f"{cid}: 'adjudicator' ({adjudicator}) must be distinct from 'reviewer_2' ({r2})"
            )

    if b1 is not None and b2 is not None and isinstance(disagree_flag, bool):
        actual_diffs = _labels_disagree(b1, b2)
        if actual_diffs and not disagree_flag:
            errors.append(
                f"{cid}: 'review_disagreement' is false but reviewers disagree on: {', '.join(actual_diffs)}"
            )
        if not actual_diffs and disagree_flag:
            errors.append(
                f"{cid}: 'review_disagreement' is true but reviewer_1_labels and reviewer_2_labels match"
            )
        if disagree_flag:
            if adj_status == "unanimous":
                errors.append(
                    f"{cid}: 'adjudication_status' cannot be 'unanimous' when review_disagreement is true"
                )
            elif adj_status == "pending_adjudication":
                if isinstance(adjudicator, str) and adjudicator.strip():
                    errors.append(
                        f"{cid}: 'adjudicator' must be null while adjudication_status is 'pending_adjudication'"
                    )
                warnings.append(
                    f"{cid}: awaiting independent third-reviewer adjudication (blocked from lock/freeze/evaluate)"
                )
            elif adj_status == "adjudicated":
                if not isinstance(adjudicator, str) or not adjudicator.strip():
                    errors.append(
                        f"{cid}: independent third-reviewer 'adjudicator' is required when adjudication_status is 'adjudicated'"
                    )
                if not isinstance(adj_notes, str) or not adj_notes.strip():
                    errors.append(
                        f"{cid}: 'adjudication_notes' is required when adjudication_status is 'adjudicated'"
                    )
        else:
            if adj_status in {"pending_adjudication", "adjudicated"}:
                errors.append(
                    f"{cid}: 'adjudication_status' should be 'unanimous' when reviewers agree (got '{adj_status}')"
                )
            if adj_b is not None:
                unanimous_diffs = _labels_disagree(b1, adj_b)
                if unanimous_diffs:
                    errors.append(
                        f"{cid}: unanimous reviewer labels do not match adjudicated_labels: {', '.join(unanimous_diffs)}"
                    )

    if adj_b is not None and adj_status != "pending_adjudication":
        if adj_b.get("verdict") != gt_verdict:
            errors.append(
                f"{cid}: adjudicated_labels.verdict ({adj_b.get('verdict')}) != ground_truth_verdict ({gt_verdict})"
            )
        if adj_b.get("temporal_status") != temp_status:
            errors.append(
                f"{cid}: adjudicated_labels.temporal_status ({adj_b.get('temporal_status')}) != expected_temporal_status ({temp_status})"
            )
        if isinstance(claim_statuses, dict) and adj_b.get("claim_statuses") != claim_statuses:
            errors.append(
                f"{cid}: adjudicated_labels.claim_statuses must match expected_claim_statuses"
            )

    amendments = case.get("amendments")
    if amendments is not None and not isinstance(amendments, list):
        errors.append(f"{cid}: 'amendments' must be a list when present")

    # ---- Source provenance & snapshots ----
    sources = case.get("ground_truth_sources")
    support_labels: set[str] = set()
    if not isinstance(sources, list):
        errors.append(f"{cid}: 'ground_truth_sources' must be a list")
        sources = []
    else:
        if cat != "insufficient_public_evidence" and len(sources) == 0:
            errors.append(f"{cid}: non-insufficient case must have at least one ground_truth_sources entry")
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                errors.append(f"{cid}: ground_truth_sources[{idx}] must be an object")
                continue

            extra_keys = sorted(set(src.keys()) - ALLOWED_SOURCE_KEYS)
            if extra_keys:
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}] contains unexpected key(s): {extra_keys}"
                )

            title_val = src.get("title")
            if isinstance(title_val, str) and _PREDICTION_MARKER_RE.search(title_val):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].title contains TrustTrace prediction marker"
                )

            url = src.get("url")
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                errors.append(f"{cid}: ground_truth_sources[{idx}] missing valid http(s) url")
            elif _EXAMPLE_DOMAIN_RE.search(url):
                warnings.append(f"{cid}: ground_truth_sources[{idx}] uses an example.* domain ({url})")

            final_url = src.get("final_url")
            if final_url is not None and (
                not isinstance(final_url, str) or not final_url.startswith(("http://", "https://"))
            ):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].final_url must be null or valid http(s) URL"
                )

            ret_dt = _parse_iso_datetime_tz(src.get("retrieved_at"))
            if ret_dt is None:
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].retrieved_at must be ISO 8601 timestamp with timezone (e.g. 2026-12-26T10:30:00Z)"
                )

            ret_date = src.get("retrieved_date")
            if not _is_valid_iso_date(ret_date):
                errors.append(f"{cid}: ground_truth_sources[{idx}] missing ISO retrieved_date")
            elif ret_dt is not None and ret_dt.date().isoformat() != ret_date:
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].retrieved_date ({ret_date}) != retrieved_at date ({ret_dt.date().isoformat()})"
                )

            http_status = src.get("http_status")
            if http_status is not None and (
                isinstance(http_status, bool)
                or not isinstance(http_status, int)
                or not (100 <= http_status <= 599)
            ):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].http_status must be null or integer 100..599"
                )

            redirect_chain = src.get("redirect_chain")
            if not isinstance(redirect_chain, list) or not all(
                isinstance(u, str) and u.startswith(("http://", "https://")) for u in redirect_chain
            ):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].redirect_chain must be a list of http(s) URLs"
                )

            src_org = src.get("source_organization")
            if not isinstance(src_org, str) or not src_org.strip():
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].source_organization must be non-empty"
                )

            pub_date = src.get("published_date")
            if pub_date is not None:
                if not _is_valid_iso_date(pub_date):
                    errors.append(
                        f"{cid}: ground_truth_sources[{idx}].published_date must be null or ISO YYYY-MM-DD"
                    )
                elif ret_dt is not None and date.fromisoformat(pub_date) > ret_dt.date():
                    errors.append(
                        f"{cid}: ground_truth_sources[{idx}].published_date ({pub_date}) is after retrieved_at date ({ret_dt.date().isoformat()})"
                    )

            rel = src.get("supports_or_contradicts")
            if rel not in ALLOWED_SUPPORT_LABELS:
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}] invalid supports_or_contradicts '{rel}'"
                )
            else:
                support_labels.add(rel)

            excerpt = src.get("evidence_excerpt")
            if rel in {"supporting", "contradicting"}:
                if not isinstance(excerpt, str) or not excerpt.strip():
                    errors.append(
                        f"{cid}: ground_truth_sources[{idx}].evidence_excerpt is required for '{rel}' source"
                    )
            elif excerpt is not None and not isinstance(excerpt, str):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].evidence_excerpt must be a string or null"
                )
            if isinstance(excerpt, str) and _PREDICTION_MARKER_RE.search(excerpt):
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}].evidence_excerpt contains TrustTrace prediction marker"
                )

            stype = src.get("source_type")
            if stype not in ALLOWED_SOURCE_TYPES:
                errors.append(f"{cid}: ground_truth_sources[{idx}] invalid source_type '{stype}'")

            alevel = src.get("authority_level")
            if alevel not in ALLOWED_AUTHORITY_LEVELS:
                errors.append(
                    f"{cid}: ground_truth_sources[{idx}] invalid authority_level '{alevel}'"
                )

            snap_rel = src.get("snapshot_file")
            snap_hash = src.get("snapshot_sha256")
            if snap_rel:
                snap_path = workspace_dir / str(snap_rel)
                if not snap_path.exists():
                    errors.append(f"{cid}: missing snapshot_file '{snap_rel}'")
                elif snap_hash and _sha256_file(snap_path) != str(snap_hash).upper():
                    errors.append(f"{cid}: snapshot_sha256 mismatch for '{snap_rel}'")
            elif snap_hash:
                errors.append(f"{cid}: snapshot_sha256 provided without snapshot_file")

    # ---- Claim-to-source consistency ----
    if isinstance(claim_statuses, dict):
        for ct, st in claim_statuses.items():
            if st == "verified" and "supporting" not in support_labels:
                errors.append(
                    f"{cid}: claim '{ct}' is labelled 'verified' without any 'supporting' source"
                )
            if st == "contradicted" and "contradicting" not in support_labels:
                errors.append(
                    f"{cid}: claim '{ct}' is labelled 'contradicted' without any 'contradicting' source"
                )

    if cat == "insufficient_public_evidence" and "supporting" in support_labels:
        warnings.append(
            f"{cid}: 'insufficient_public_evidence' case has a 'supporting' source — double-check category"
        )
    if gt_verdict == "contradicted" and "contradicting" not in support_labels:
        warnings.append(
            f"{cid}: verdict 'contradicted' has no 'contradicting' source recorded"
        )

    # ---- PII check ----
    if check_pii and not case.get("pii_check_acknowledged", False):
        pii_hits = _detect_pii(f"{submitted_text or ''}\n{notes or ''}\n{adj_notes or ''}")
        if pii_hits:
            errors.append(
                f"{cid}: possible unredacted PII detected ({', '.join(pii_hits)}). "
                "Redact with [REDACTED_EMAIL]/[REDACTED_PHONE]/[REDACTED_UPI] or pass --acknowledge-redaction."
            )

    return errors, warnings


class _ArchivedSnapshotProvider:
    """Offline deterministic SearchProvider serving ONLY archived source content (zero label leakage)."""

    provider_name: str = "archived_snapshot"

    def __init__(self, candidates: list[EvidenceCandidate]) -> None:
        self._candidates = list(candidates)

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]:
        seen: set[str] = set()
        out: list[EvidenceCandidate] = []
        for cand in self._candidates:
            canon = cand.canonical_url
            if canon in seen:
                continue
            seen.add(canon)
            out.append(cand)
            if len(out) >= max_results:
                break
        return out


def _build_snapshot_candidates(
    workspace_dir: Path, case: dict[str, Any]
) -> tuple[list[EvidenceCandidate], int]:
    """Build EvidenceCandidates strictly from archived files — never passes labels, excerpts, or notes."""
    candidates: list[EvidenceCandidate] = []
    missing_snapshots = 0
    for src in case.get("ground_truth_sources", []):
        snap_rel = src.get("snapshot_file")
        if not snap_rel:
            missing_snapshots += 1
            continue
        snap_path = workspace_dir / str(snap_rel)
        if not snap_path.exists():
            missing_snapshots += 1
            continue
        content = snap_path.read_text(encoding="utf-8", errors="replace")
        ret_dt = _parse_iso_datetime_tz(src.get("retrieved_at"))
        if ret_dt is None:
            retrieved_raw = src.get("retrieved_date")
            ret_dt = (
                datetime.fromisoformat(f"{retrieved_raw}T00:00:00+00:00")
                if _is_valid_iso_date(retrieved_raw)
                else datetime.now(timezone.utc)
            )
        pub_raw = src.get("published_date")
        pub_dt = (
            datetime.fromisoformat(f"{pub_raw}T00:00:00+00:00")
            if _is_valid_iso_date(pub_raw)
            else None
        )
        candidates.append(
            EvidenceCandidate(
                url=src["url"],
                final_url=src.get("final_url"),
                title=str(src.get("title") or src["url"]),
                snippet=content[:280],
                content_text=content,
                source_type=SourceType(src["source_type"]),
                authority_level=AuthorityLevel(src["authority_level"]),
                retrieved_at=ret_dt,
                published_at=pub_dt,
                http_status=src.get("http_status"),
                redirect_chain=tuple(src.get("redirect_chain") or ()),
                content_hash=src.get("snapshot_sha256") or _sha256_file(snap_path),
                provider_name="archived_snapshot",
                fetched_via_safe_layer=False,
            )
        )
    return candidates, missing_snapshots


def _compute_prf1(tp: int, fp: int, fn: int) -> dict[str, float | int]:
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
    }


def _verify_manifest(workspace_dir: Path, data: dict[str, Any]) -> dict[str, Any]:
    manifest_path = workspace_dir / MANIFEST_FILENAME
    if not manifest_path.exists():
        raise SystemExit(
            f"Missing {MANIFEST_FILENAME}. Freeze the dataset first with 'freeze', "
            "or pass --unfrozen-pilot for a dry-run pilot."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_hash = _dataset_hash(data)
    if manifest.get("dataset_sha256") != actual_hash:
        raise SystemExit(
            f"TAMPER CHECK FAILED: dataset SHA-256 ({actual_hash}) != "
            f"manifest ({manifest.get('dataset_sha256')})"
        )
    for rel, expected_h in manifest.get("snapshot_hashes", {}).items():
        snap = workspace_dir / rel
        if not snap.exists() or _sha256_file(snap) != expected_h:
            raise SystemExit(f"TAMPER CHECK FAILED: snapshot '{rel}' missing or hash changed")
    return manifest


def _build_starter_case(kind: str, ref_date: str) -> dict[str, Any]:
    split = "pilot_only" if kind == "pilot" else "holdout_test"
    cid = "pilot_001" if kind == "pilot" else "holdout_001"
    return {
        "id": cid,
        "category": "genuine_opportunities",
        "split": split,
        "is_legitimate": True,
        "submitted_text": "<paste redacted announcement text or OCR output>",
        "source_collected_from": "web",
        "original_announcement_url": "https://official.domain/opportunity",
        "original_publication_date": None,
        "collection_date": ref_date,
        "opportunity_deadline": "YYYY-MM-DD",
        "evaluation_reference_date": ref_date,
        "ground_truth_verdict": "supported",
        "expected_verdict": "supported",
        "expected_temporal_status": "current",
        "ground_truth_sources": [
            {
                "url": "https://official.domain/opportunity",
                "final_url": "https://official.domain/opportunity",
                "title": "<page title>",
                "source_organization": "<publishing organization>",
                "published_date": None,
                "retrieved_date": ref_date,
                "retrieved_at": f"{ref_date}T00:00:00Z",
                "http_status": 200,
                "redirect_chain": [],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "<exact quote from archived source supporting or contradicting the claim>",
                "snapshot_file": None,
                "snapshot_sha256": None,
            }
        ],
        "expected_claim_types": ["organization", "role", "opportunity_type", "deadline", "application_url"],
        "expected_field_values": {
            "organization": "<exact org name>",
            "deadline": "YYYY-MM-DD",
        },
        "expected_claim_statuses": {
            "organization": "verified",
            "application_url": "verified",
        },
        "reviewer_1": "<REVIEWER_1_INITIALS>",
        "reviewer_2": "<REVIEWER_2_INITIALS>",
        "reviewer_1_labels": {
            "predictions_hidden": True,
            "verdict": "supported",
            "temporal_status": "current",
            "claim_statuses": {
                "organization": "verified",
                "application_url": "verified",
            },
        },
        "reviewer_2_labels": {
            "predictions_hidden": True,
            "verdict": "supported",
            "temporal_status": "current",
            "claim_statuses": {
                "organization": "verified",
                "application_url": "verified",
            },
        },
        "review_disagreement": False,
        "adjudication_status": "unanimous",
        "adjudicator": None,
        "adjudicated_labels": {
            "verdict": "supported",
            "temporal_status": "current",
            "claim_statuses": {
                "organization": "verified",
                "application_url": "verified",
            },
        },
        "adjudication_notes": "",
        "amendments": [],
        "notes": "<independent verification rationale; zero TrustTrace predictions>",
    }


def _build_local_readme(kind: str) -> str:
    label = "Pilot" if kind == "pilot" else "Official 100-Case Holdout"
    counts_note = (
        "`counts_toward_real_holdout_quota: false` — workflow pilot only. Do NOT transfer pilot cases into `data/m13_2_holdout/` automatically."
        if kind == "pilot"
        else "`counts_toward_real_holdout_quota: true` — official 100-case holdout. Do NOT use `--allow-partial` to freeze the official benchmark."
    )
    return (
        f"# Local M13.2 {label} Workspace (Schema v{SCHEMA_VERSION})\n\n"
        f"- {counts_note}\n"
        "- Excluded from Git via targeted `.gitignore` rules (`/data/m13_2_holdout/` and `/data/m13_2_pilot/`).\n"
        "- Do **not** view TrustTrace predictions during independent dual-reviewer labelling.\n"
        "- All three reviewer identities (`reviewer_1`, `reviewer_2`, `adjudicator`) must be pairwise distinct on disagreements.\n"
        "- Keep personal emails, phone numbers, and UPI handles redacted.\n"
        "- Workflow: `snapshot` -> `export-review-packet` -> `add` -> `status` -> `validate` -> `lock-reviews` -> (`amend` if needed pre-eval) -> `freeze` -> `evaluate`.\n"
    )


def cmd_init(args: argparse.Namespace) -> None:
    kind: str = args.kind
    default_dir = DEFAULT_PILOT_DIR if kind == "pilot" else DEFAULT_HOLDOUT_DIR
    workspace_dir = Path(args.dir).resolve() if args.dir else default_dir.resolve()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "snapshots").mkdir(exist_ok=True)
    (workspace_dir / "reports").mkdir(exist_ok=True)

    ds_filename = PILOT_FILENAME if kind == "pilot" else HOLDOUT_FILENAME
    ds_path = workspace_dir / ds_filename
    if ds_path.exists():
        raise SystemExit(f"Workspace already initialized at {ds_path}")
    other = workspace_dir / (HOLDOUT_FILENAME if kind == "pilot" else PILOT_FILENAME)
    if other.exists():
        raise SystemExit(f"Cannot mix pilot and holdout datasets in {workspace_dir}")

    ref_date = args.reference_date or date.today().isoformat()
    if not _is_valid_iso_date(ref_date):
        raise SystemExit(f"Invalid --reference-date '{ref_date}' (expected ISO YYYY-MM-DD)")

    if kind == "pilot":
        dataset = {
            "schema_version": SCHEMA_VERSION,
            "dataset_type": "m13_2_workflow_pilot",
            "counts_toward_real_holdout_quota": False,
            "status": "collecting",
            "frozen_at": None,
            "engine_version_target": ENGINE_VERSION,
            "reference_date": ref_date,
            "disclaimer": (
                "6-case M13.2 workflow pilot ONLY. Does NOT count toward the 100-case "
                "real-world holdout quota and must NOT be transferred into m13_2_holdout automatically."
            ),
            "target_quotas": dict(PILOT_TARGET_QUOTAS),
            "total_target": 6,
            "cases": [],
        }
    else:
        template = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
        dataset = {
            "schema_version": SCHEMA_VERSION,
            "dataset_type": "m13_2_independent_holdout",
            "counts_toward_real_holdout_quota": True,
            "status": "collecting",
            "frozen_at": None,
            "engine_version_target": ENGINE_VERSION,
            "reference_date": ref_date,
            "disclaimer": (
                "Independent real-world M13.2 holdout dataset. Label every claim independently "
                "with dual reviewers and archive snapshots BEFORE freezing and running TrustTrace. "
                "Do NOT tune engine rules against this holdout."
            ),
            "target_quotas": template["target_quotas"],
            "total_target": template["total_target"],
            "cases": [],
        }

    _save_dataset(ds_path, dataset)
    starter = _build_starter_case(kind, ref_date)
    (workspace_dir / STARTER_FILENAME).write_text(
        json.dumps(starter, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (workspace_dir / "README_LOCAL.md").write_text(_build_local_readme(kind), encoding="utf-8")

    print(f"Initialized M13.2 {kind} workspace (schema v{SCHEMA_VERSION}): {workspace_dir}")
    print(f"  Dataset : {ds_path}")
    print(f"  Starter : {workspace_dir / STARTER_FILENAME}")
    print(f"  Counts toward real holdout quota: {dataset['counts_toward_real_holdout_quota']}")
    print(f"  Engine  : {ENGINE_VERSION}")


def cmd_refresh_starter(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    _, data = _load_dataset(workspace_dir)
    kind = "pilot" if not data.get("counts_toward_real_holdout_quota", True) else "holdout"
    ref_date = data["reference_date"]
    (workspace_dir / STARTER_FILENAME).write_text(
        json.dumps(_build_starter_case(kind, ref_date), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (workspace_dir / "README_LOCAL.md").write_text(_build_local_readme(kind), encoding="utf-8")
    print(f"Refreshed {STARTER_FILENAME} and README_LOCAL.md (schema v{SCHEMA_VERSION}) in {workspace_dir}")


def cmd_snapshot(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    _load_dataset(workspace_dir)
    rel_path, digest, size = _store_snapshot(workspace_dir, Path(args.file))
    now_utc = datetime.now(timezone.utc)
    print(
        json.dumps(
            {
                "snapshot_file": rel_path,
                "snapshot_sha256": digest,
                "size_bytes": size,
                "retrieved_date": now_utc.date().isoformat(),
                "retrieved_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            indent=2,
        )
    )


def cmd_add(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    ds_path, data = _load_dataset(workspace_dir)
    if data.get("status") == "frozen":
        raise SystemExit("Dataset is FROZEN. Cannot add cases after freeze.")

    if (workspace_dir / REVIEW_LOCKS_FILENAME).exists():
        raise SystemExit(
            f"Reviews are LOCKED ({REVIEW_LOCKS_FILENAME}). Cannot add new cases after locking reviews."
        )

    _ensure_no_prior_evaluation(workspace_dir, "add")

    case = json.loads(Path(args.case_file).read_text(encoding="utf-8"))
    if args.acknowledge_redaction:
        case["pii_check_acknowledged"] = True

    for src in case.get("ground_truth_sources", []):
        if not isinstance(src, dict):
            continue
        snap_ref = src.get("snapshot_file")
        if snap_ref and not str(snap_ref).replace("\\", "/").startswith("snapshots/"):
            p = Path(snap_ref)
            if not p.is_absolute():
                p = Path(args.case_file).resolve().parent / p
            rel_path, digest, _ = _store_snapshot(workspace_dir, p)
            src["snapshot_file"] = rel_path
            src["snapshot_sha256"] = digest
        elif snap_ref:
            snap_path = workspace_dir / str(snap_ref)
            if snap_path.exists() and not src.get("snapshot_sha256"):
                src["snapshot_sha256"] = _sha256_file(snap_path)

    seen_ids = {str(c.get("id")) for c in data["cases"]}
    seen_hashes = {
        _sha256_bytes(_norm_text(c.get("submitted_text", "")).encode("utf-8"))
        for c in data["cases"]
    }
    pilot_hashes = (
        _load_pilot_hashes(workspace_dir, Path(args.pilot_dir) if args.pilot_dir else None)
        if data.get("counts_toward_real_holdout_quota", True)
        else {}
    )
    errors, warnings = _validate_case(
        case,
        dataset=data,
        workspace_dir=workspace_dir,
        seen_ids=seen_ids,
        seen_text_hashes=seen_hashes,
        pilot_text_hashes=pilot_hashes,
        check_pii=True,
    )
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)

    data["cases"].append(case)
    _save_dataset(ds_path, data)
    print(f"Added case '{case['id']}' ({case['category']}). Total cases: {len(data['cases'])}/{data['total_target']}")


def cmd_migrate_schema(args: argparse.Namespace) -> None:
    """Metadata-only migration of an existing dataset header to schema v2.0."""
    workspace_dir = Path(args.dir).resolve()
    ds_path, data = _load_dataset(workspace_dir)
    if data.get("status") == "frozen":
        raise SystemExit("Cannot migrate a frozen dataset.")
    if data.get("cases"):
        raise SystemExit(
            "Metadata-only migration requires an empty dataset (cases: []). "
            "Do not migrate populated datasets without explicit case-level review."
        )

    before_sha = _sha256_file(ds_path)
    preserved = {
        "dataset_type": data.get("dataset_type"),
        "counts_toward_real_holdout_quota": data.get("counts_toward_real_holdout_quota"),
        "reference_date": data.get("reference_date"),
        "target_quotas": data.get("target_quotas"),
        "total_target": data.get("total_target"),
        "cases": data.get("cases"),
    }

    old_version = data.get("schema_version", "1.0")
    if old_version == SCHEMA_VERSION:
        print(f"Dataset already at schema v{SCHEMA_VERSION}: {ds_path} (SHA256={before_sha})")
        return

    updated: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    updated.update(data)
    updated["schema_version"] = SCHEMA_VERSION
    _save_dataset(ds_path, updated)

    after_data = json.loads(ds_path.read_text(encoding="utf-8"))
    for key, val in preserved.items():
        if after_data.get(key) != val:
            raise SystemExit(f"Migration invariant violated for '{key}'!")

    after_sha = _sha256_file(ds_path)
    print(f"Migrated metadata {old_version} -> {SCHEMA_VERSION}: {ds_path}")
    print(f"  BEFORE_SHA256 : {before_sha}")
    print(f"  AFTER_SHA256  : {after_sha}")
    print("  Preserved     : cases, target_quotas, total_target, reference_date, counts_toward_real_holdout_quota")


def cmd_export_review_packet(args: argparse.Namespace) -> None:
    """Export a blinded reviewer-only packet (submission + archived source metadata, zero predictions/labels)."""
    workspace_dir = Path(args.dir).resolve()
    _load_dataset(workspace_dir)

    _ensure_no_prior_evaluation(workspace_dir, "export-review-packet")

    raw_case = json.loads(Path(args.case_file).read_text(encoding="utf-8"))
    cid = str(raw_case.get("id") or "case").strip()
    blind_sources = []
    for src in raw_case.get("ground_truth_sources", []):
        if not isinstance(src, dict):
            continue
        # Strip supports_or_contradicts and evidence_excerpt so reviewers inspect primary snapshots directly.
        blind_sources.append(
            {
                "url": src.get("url"),
                "final_url": src.get("final_url"),
                "title": src.get("title"),
                "source_organization": src.get("source_organization"),
                "published_date": src.get("published_date"),
                "retrieved_date": src.get("retrieved_date"),
                "retrieved_at": src.get("retrieved_at"),
                "http_status": src.get("http_status"),
                "redirect_chain": src.get("redirect_chain", []),
                "source_type": src.get("source_type"),
                "authority_level": src.get("authority_level"),
                "snapshot_file": src.get("snapshot_file"),
                "snapshot_sha256": src.get("snapshot_sha256"),
            }
        )

    packet = {
        "packet_type": "blind_review_packet",
        "schema_version": SCHEMA_VERSION,
        "predictions_accessible": False,
        "case_id": cid,
        "submitted_text": raw_case.get("submitted_text"),
        "source_collected_from": raw_case.get("source_collected_from"),
        "original_announcement_url": raw_case.get("original_announcement_url"),
        "original_publication_date": raw_case.get("original_publication_date"),
        "collection_date": raw_case.get("collection_date"),
        "opportunity_deadline": raw_case.get("opportunity_deadline"),
        "evaluation_reference_date": raw_case.get("evaluation_reference_date"),
        "archived_sources": blind_sources,
        "blank_label_form": {
            "predictions_hidden": True,
            "verdict": None,
            "temporal_status": None,
            "claim_statuses": {},
            "notes": "",
        },
    }

    pkt_dir = workspace_dir / "review_packets"
    pkt_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out).resolve() if args.out else (pkt_dir / f"{cid}_packet.json")
    out_path.write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Exported blind review packet: {out_path}")


def cmd_lock_reviews(args: argparse.Namespace) -> None:
    """Lock all reviewer labels before freeze/evaluation (blocks pending_adjudication)."""
    workspace_dir = Path(args.dir).resolve()
    _, data = _load_dataset(workspace_dir)
    if (workspace_dir / REVIEW_LOCKS_FILENAME).exists():
        raise SystemExit(f"Reviews are already locked ({REVIEW_LOCKS_FILENAME}). Use 'amend' for pre-eval corrections.")

    _ensure_no_prior_evaluation(workspace_dir, "lock-reviews")

    cases = data.get("cases", [])
    if not cases:
        raise SystemExit("Cannot lock reviews on an empty dataset.")

    pending = [c.get("id") for c in cases if c.get("adjudication_status") == "pending_adjudication"]
    if pending:
        raise SystemExit(
            f"Cannot lock reviews while case(s) remain pending third-reviewer adjudication: {pending}"
        )

    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    for c in cases:
        errs, _ = _validate_case(
            c, dataset=data, workspace_dir=workspace_dir, seen_ids=seen_ids, seen_text_hashes=seen_hashes
        )
        errors.extend(errs)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit("Lock aborted due to validation errors.")

    lock_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "locked_at": datetime.now(timezone.utc).isoformat(),
        "dataset_type": data.get("dataset_type"),
        "dataset_sha256_at_lock": _dataset_hash(data),
        "previous_lock_sha256": None,
        "total_cases": len(cases),
        "case_review_hashes": {str(c["id"]): _review_record_hash(c) for c in cases},
        "lock_history": [],
    }
    lock_payload["current_lock_sha256"] = _lock_state_sha256(lock_payload)
    lock_path = workspace_dir / REVIEW_LOCKS_FILENAME
    lock_path.write_text(json.dumps(lock_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"LOCKED reviews for {len(cases)} case(s): {lock_path}")


def cmd_amend(args: argparse.Namespace) -> None:
    """Append an audited pre-evaluation amendment without silently overwriting locked labels."""
    workspace_dir = Path(args.dir).resolve()
    ds_path, data = _load_dataset(workspace_dir)
    if data.get("status") == "frozen":
        raise SystemExit("Dataset is FROZEN. Cannot amend labels after freeze.")

    _ensure_no_prior_evaluation(workspace_dir, "amend")

    lock_path = workspace_dir / REVIEW_LOCKS_FILENAME
    if not lock_path.exists():
        raise SystemExit(f"Missing {REVIEW_LOCKS_FILENAME}. Only locked review records require 'amend'.")
    locks = _verify_review_locks(workspace_dir, data, required=True)
    assert locks is not None

    if not args.reason.strip():
        raise SystemExit("--reason must be non-empty.")
    if not args.by.strip():
        raise SystemExit("--by must be non-empty.")

    target = None
    for c in data.get("cases", []):
        if str(c.get("id")) == args.case_id:
            target = c
            break
    if target is None:
        raise SystemExit(f"Case '{args.case_id}' not found.")

    new_val = json.loads(Path(args.value_file).read_text(encoding="utf-8"))
    prev_hash = _review_record_hash(target)
    prev_lock_sha = locks["current_lock_sha256"]
    candidate = json.loads(json.dumps(target))
    field = args.field
    if field == "adjudication":
        prev_val = {
            "adjudication_status": target.get("adjudication_status"),
            "adjudicator": target.get("adjudicator"),
            "adjudicated_labels": target.get("adjudicated_labels"),
            "adjudication_notes": target.get("adjudication_notes"),
            "ground_truth_verdict": target.get("ground_truth_verdict"),
            "expected_verdict": target.get("expected_verdict"),
            "expected_temporal_status": target.get("expected_temporal_status"),
            "expected_claim_statuses": target.get("expected_claim_statuses"),
        }
        for k in prev_val:
            if k in new_val:
                candidate[k] = new_val[k]
    else:
        prev_val = target.get(field)
        candidate[field] = new_val

    errs, _ = _validate_case(candidate, dataset=data, workspace_dir=workspace_dir, check_pii=True)
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit("Amendment rejected due to validation errors.")

    amend_time = datetime.now(timezone.utc).isoformat()
    amendment = {
        "amended_at": amend_time,
        "amended_by": args.by.strip(),
        "field": field,
        "reason": args.reason.strip(),
        "previous_sha256": prev_hash,
        "previous_lock_sha256": prev_lock_sha,
        "previous_value": prev_val,
        "new_value": new_val,
    }
    candidate.setdefault("amendments", []).append(amendment)
    new_hash = _review_record_hash(candidate)

    for idx, c in enumerate(data["cases"]):
        if str(c.get("id")) == args.case_id:
            data["cases"][idx] = candidate
            break
    _save_dataset(ds_path, data)

    # Preserve full superseded lock state in append-only lock_history chain.
    superseded_entry = {
        "locked_at": locks["locked_at"],
        "dataset_sha256_at_lock": locks["dataset_sha256_at_lock"],
        "previous_lock_sha256": locks["previous_lock_sha256"],
        "case_review_hashes": json.loads(json.dumps(locks["case_review_hashes"])),
        "lock_sha256": prev_lock_sha,
    }
    locks["lock_history"].append(superseded_entry)
    locks["locked_at"] = amend_time
    locks["previous_lock_sha256"] = prev_lock_sha
    locks["case_review_hashes"][args.case_id] = new_hash
    locks["dataset_sha256_at_lock"] = _dataset_hash(data)
    locks["last_amended_at"] = amend_time
    locks["current_lock_sha256"] = _lock_state_sha256(locks)
    lock_path.write_text(json.dumps(locks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Amended '{args.case_id}' field '{field}' "
        f"(prev_lock={prev_lock_sha[:12]} -> new_lock={locks['current_lock_sha256'][:12]})."
    )


def cmd_status(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    _, data = _load_dataset(workspace_dir)
    cases = data.get("cases", [])
    counts: dict[str, int] = defaultdict(int)
    disagreements = 0
    adjudicated = 0
    sources_total = 0
    sources_with_snap = 0
    for c in cases:
        counts[str(c.get("category"))] += 1
        if c.get("review_disagreement"):
            disagreements += 1
        if c.get("adjudicator"):
            adjudicated += 1
        for src in c.get("ground_truth_sources", []):
            sources_total += 1
            if src.get("snapshot_file"):
                sources_with_snap += 1

    print(f"Dataset Type   : {data.get('dataset_type')} (schema v{data.get('schema_version', '1.0')})")
    print(f"Real Holdout?  : {data.get('counts_toward_real_holdout_quota')}")
    print(f"Status         : {data.get('status')} (engine target: {data.get('engine_version_target')})")
    print(f"Reference Date : {data.get('reference_date')}")
    print(f"Total Progress : {len(cases)} / {data.get('total_target', 100)}")
    print(f"Snapshots      : {sources_with_snap} / {sources_total} sources archived")
    print(f"Disagreements  : {disagreements} (adjudicated: {adjudicated})\n")
    print(f"{'CATEGORY':<34} {'COLLECTED':>9} {'TARGET':>7} {'REMAINING':>9}")
    print("-" * 63)
    for cat, target in data.get("target_quotas", {}).items():
        got = counts[cat]
        print(f"{cat:<34} {got:>9} {target:>7} {max(0, target - got):>9}")


def cmd_validate(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    _, data = _load_dataset(workspace_dir)
    all_errors: list[str] = []
    all_warnings: list[str] = []
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()

    if not _is_valid_iso_date(data.get("reference_date")):
        all_errors.append("dataset 'reference_date' must be ISO YYYY-MM-DD")

    pilot_hashes = (
        _load_pilot_hashes(workspace_dir, Path(args.pilot_dir) if args.pilot_dir else None)
        if data.get("counts_toward_real_holdout_quota", True)
        else {}
    )
    for case in data.get("cases", []):
        errs, warns = _validate_case(
            case,
            dataset=data,
            workspace_dir=workspace_dir,
            seen_ids=seen_ids,
            seen_text_hashes=seen_hashes,
            pilot_text_hashes=pilot_hashes,
            check_pii=True,
        )
        all_errors.extend(errs)
        all_warnings.extend(warns)

    _verify_review_locks(workspace_dir, data, required=False)
    _verify_evaluation_ledger(workspace_dir)

    for w in all_warnings:
        print(f"WARNING: {w}")
    for e in all_errors:
        print(f"ERROR: {e}")

    print(
        f"Validation complete: {len(data.get('cases', []))} cases, "
        f"{len(all_errors)} errors, {len(all_warnings)} warnings."
    )
    if all_errors:
        sys.exit(1)


def cmd_freeze(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    ds_path, data = _load_dataset(workspace_dir)
    if data.get("status") == "frozen":
        raise SystemExit("Dataset is already frozen.")

    if data.get("counts_toward_real_holdout_quota", True) and args.allow_partial:
        raise SystemExit(
            "FORBIDDEN: --allow-partial is unconditionally prohibited for the official holdout "
            "(counts_toward_real_holdout_quota is true). Complete all 100 quota cases first."
        )

    cases = data.get("cases", [])
    if not cases:
        raise SystemExit("Cannot freeze an empty dataset.")

    pilot_hashes = (
        _load_pilot_hashes(workspace_dir, Path(args.pilot_dir) if args.pilot_dir else None)
        if data.get("counts_toward_real_holdout_quota", True)
        else {}
    )
    all_errors: list[str] = []
    all_warnings: list[str] = []
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    for c in cases:
        errs, warns = _validate_case(
            c,
            dataset=data,
            workspace_dir=workspace_dir,
            seen_ids=seen_ids,
            seen_text_hashes=seen_hashes,
            pilot_text_hashes=pilot_hashes,
            check_pii=True,
        )
        all_errors.extend(errs)
        all_warnings.extend(warns)
    if all_errors:
        for e in all_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit("Freeze aborted due to validation errors.")

    pending = [c.get("id") for c in cases if c.get("adjudication_status") == "pending_adjudication"]
    if pending:
        raise SystemExit(
            f"Freeze aborted: case(s) awaiting independent third-reviewer adjudication: {pending}"
        )
    verified_locks = _verify_review_locks(workspace_dir, data, required=True)
    assert verified_locks is not None

    target_total = int(data.get("total_target", 100))
    cat_counts: dict[str, int] = defaultdict(int)
    snap_hashes: dict[str, str] = {}
    for c in cases:
        cat_counts[str(c["category"])] += 1
        for src in c.get("ground_truth_sources", []):
            rel = src.get("snapshot_file")
            if rel:
                snap_hashes[str(rel)] = _sha256_file(workspace_dir / str(rel))

    quota_gaps = {
        cat: target - cat_counts[cat]
        for cat, target in data["target_quotas"].items()
        if cat_counts[cat] < target
    }
    if (len(cases) < target_total or quota_gaps) and not args.allow_partial:
        if data.get("counts_toward_real_holdout_quota", True):
            raise SystemExit(
                f"Official holdout incomplete ({len(cases)}/{target_total}; gaps={quota_gaps}). "
                "Do NOT use --allow-partial for the official 100-case benchmark."
            )
        raise SystemExit(
            f"Dataset incomplete ({len(cases)}/{target_total}; gaps={quota_gaps}). "
            "Pass --allow-partial only for a pilot dry run."
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    data["status"] = "frozen"
    data["frozen_at"] = now_iso
    data["frozen_engine_version"] = ENGINE_VERSION
    _save_dataset(ds_path, data)

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "dataset_type": data.get("dataset_type"),
        "counts_toward_real_holdout_quota": data.get("counts_toward_real_holdout_quota"),
        "is_partial_freeze": len(cases) < target_total or bool(quota_gaps),
        "frozen_at": now_iso,
        "engine_version": ENGINE_VERSION,
        "reference_date": data["reference_date"],
        "total_cases": len(cases),
        "category_counts": dict(sorted(cat_counts.items())),
        "dataset_sha256": _dataset_hash(data),
        "review_lock_sha256": verified_locks["current_lock_sha256"],
        "snapshot_hashes": dict(sorted(snap_hashes.items())),
        "warnings_at_freeze": all_warnings,
    }
    manifest_path = workspace_dir / MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"FROZEN {data['dataset_type']} ({len(cases)}/{target_total} cases, engine={ENGINE_VERSION})")
    print(f"  Manifest       : {manifest_path}")
    print(f"  Dataset SHA256 : {manifest['dataset_sha256']}")
    print(f"  Snapshots      : {len(snap_hashes)} hashed")


def _write_error_worksheet(path: Path, results: dict[str, Any]) -> None:
    lines = [
        "# M13.2 Evaluation & Error-Review Worksheet",
        "",
        f"- **Generated at:** `{results['evaluated_at']}`",
        f"- **Dataset type:** `{results['dataset_type']}` (counts toward real holdout: `{results['counts_toward_real_holdout_quota']}`)",
        f"- **Schema version:** `{results['schema_version']}`",
        f"- **Engine version:** `{results['engine_version']}`",
        f"- **Evaluation mode:** `{results['evaluation_mode']}` ({results['discovery_note']})",
        f"- **Freeze state:** `{results['freeze_state']}`",
        f"- **Dataset SHA-256:** `{results['dataset_sha256']}`",
        f"- **Cases evaluated:** `{results['total_cases']}`",
        f"- **Reviewer disagreements / adjudicated:** `{results['review_summary']['disagreements']}` / `{results['review_summary']['adjudicated']}`",
        "",
        "## Headline Metrics (Separate Dimensions)",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Verdict accuracy | `{results['verdict_accuracy']}` |",
        f"| Temporal accuracy | `{results['temporal_accuracy']}` |",
        f"| Strict FPR (legit -> `high_risk`/`contradicted`) | `{results['strict_fpr']}` (`{results['counts']['legit_false_accusation']}/{results['counts']['legit_total']}`) |",
        f"| Inconclusive legit rate | `{results['inconclusive_legit_rate']}` (`{results['counts']['legit_inconclusive']}/{results['counts']['legit_total']}`) |",
        f"| Strict FNR (risky -> `supported`) | `{results['strict_fnr']}` (`{results['counts']['risky_cleared_supported']}/{results['counts']['risky_total']}`) |",
        f"| Missed-detection FNR | `{results['missed_detection_fnr']}` (`{results['counts']['risky_missed_detection']}/{results['counts']['risky_total']}`) |",
        f"| Citation violations | `{results['citation_violations']}` |",
        f"| Avg `risk_score` | `{results['avg_risk_score']}` |",
        f"| Avg `evidence_confidence` | `{results['avg_evidence_confidence']}` |",
        f"| Avg `verification_completeness` | `{results['avg_verification_completeness']}` |",
        "",
        "## Claim-Level Precision / Recall / F1",
        "",
        "| Status | TP | FP | FN | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for status, m in results["claim_status_prf1"].items():
        lines.append(
            f"| `{status}` | {m['tp']} | {m['fp']} | {m['fn']} | {m['precision']} | {m['recall']} | {m['f1']} |"
        )

    lines.extend(
        [
            "",
            "## Post-Evaluation Error Review (Fill Only After Evaluation Completes)",
            "",
            "| Case ID | Category | Expected Verdict | Actual Verdict | Risk | Conf | Comp | Disagreed? | Claim Mismatches | Root Cause Bucket | Action Notes |",
            "| --- | --- | --- | --- | ---: | ---: | ---: | :---: | --- | --- | --- |",
        ]
    )
    mismatches = [r for r in results["cases"] if not r["ok"] or r["claim_mismatches"]]
    if not mismatches:
        lines.append("| *(none)* | — | — | — | — | — | — | — | — | — | — |")
    else:
        for r in mismatches:
            cm_str = ", ".join(r["claim_mismatches"]) or "none"
            dis_str = "yes" if r["review_disagreement"] else "no"
            lines.append(
                f"| `{r['id']}` | `{r['category']}` | `{r['expected_verdict']}` | `{r['verdict']}` | "
                f"{r['risk_score']} | {r['confidence']} | {r['completeness']} | {dis_str} | {cm_str} | *(todo)* | *(todo)* |"
            )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_evaluate(args: argparse.Namespace) -> None:
    workspace_dir = Path(args.dir).resolve()
    _, data = _load_dataset(workspace_dir)

    if args.unfrozen_pilot:
        _verify_review_locks(workspace_dir, data, required=True)
        freeze_state = "PILOT_UNFROZEN"
        ds_hash = _dataset_hash(data)
    else:
        verified_locks = _verify_review_locks(workspace_dir, data, required=True)
        assert verified_locks is not None
        manifest = _verify_manifest(workspace_dir, data)
        if manifest.get("review_lock_sha256") != verified_locks.get("current_lock_sha256"):
            raise SystemExit(
                "TAMPER CHECK FAILED: review_locks.json current_lock_sha256 does not match freeze_manifest.json"
            )
        freeze_state = "FROZEN_PARTIAL" if manifest.get("is_partial_freeze") else "FROZEN_COMPLETE"
        ds_hash = manifest["dataset_sha256"]

    pending = [c.get("id") for c in data.get("cases", []) if c.get("adjudication_status") == "pending_adjudication"]
    if pending:
        raise SystemExit(f"Cannot evaluate while case(s) remain pending adjudication: {pending}")

    mode: str = args.mode
    live_provider = None
    discovery_note = {
        "snapshot": "Archived local snapshots supplied directly (tests extraction/matching/risk, NOT search discovery recall).",
        "offline": "No evidence supplied (tests claim extraction and uncertainty restraint only).",
        "live": "Live Tavily search discovery via backend/.env (end-to-end discovery + verification).",
    }[mode]

    if mode == "live":
        from app.config import settings
        from app.services.discovery.factory import build_search_provider_from_settings

        live_provider = build_search_provider_from_settings(settings)

    default_ref_date = date.fromisoformat(data["reference_date"])
    cases = data.get("cases", [])

    ext_tp = ext_fp = ext_fn = 0
    field_total = field_exact = 0
    per_field: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    claim_status_total = claim_status_correct = 0
    claim_prf: dict[str, dict[str, int]] = {
        s: {"tp": 0, "fp": 0, "fn": 0} for s in ("verified", "contradicted", "unverified")
    }
    claim_confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    verdict_correct = 0
    temporal_correct = 0
    legit_total = legit_false_accusation = legit_inconclusive = 0
    risky_total = risky_cleared_supported = risky_missed_detection = 0
    citation_violations = 0
    total_missing_snapshots = 0
    disagreements = 0
    adjudicated = 0

    verdict_confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_category: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    case_results: list[dict[str, Any]] = []

    for case in cases:
        if case.get("review_disagreement"):
            disagreements += 1
        if case.get("adjudicator"):
            adjudicated += 1

        if mode == "snapshot":
            cands, missing_snaps = _build_snapshot_candidates(workspace_dir, case)
            total_missing_snapshots += missing_snaps
            provider = _ArchivedSnapshotProvider(cands)
            vmode_override = VerificationMode.FIXTURE if cands else VerificationMode.UNAVAILABLE
            fetch_pages = False
        elif mode == "offline":
            provider = UnconfiguredSearchProvider()
            vmode_override = VerificationMode.UNAVAILABLE
            fetch_pages = False
        else:
            provider = live_provider
            vmode_override = None
            fetch_pages = True

        case_ref_date = (
            date.fromisoformat(case["evaluation_reference_date"])
            if _is_valid_iso_date(case.get("evaluation_reference_date"))
            else default_ref_date
        )

        # Strictly strip all ground-truth labels, reviewer data, excerpts, and notes.
        report = verify_announcement(
            case["submitted_text"],
            search_provider=provider,
            fetch_discovered_pages=fetch_pages,
            verification_mode_override=vmode_override,
            reference_date=case_ref_date,
            submission_id=case["id"],
        )

        claims_list = list(report["claims"])  # type: ignore[arg-type]
        extracted_types = {str(c["type"]) for c in claims_list}
        expected_types = set(case.get("expected_claim_types", []))
        ext_tp += len(extracted_types & expected_types)
        ext_fp += len(extracted_types - expected_types)
        ext_fn += len(expected_types - extracted_types)

        claims_map = {str(c["type"]): c for c in claims_list}

        for ftype, expected_val in case.get("expected_field_values", {}).items():
            field_total += 1
            per_field[ftype][1] += 1
            actual = claims_map.get(ftype)
            if actual is not None and _norm_text(actual["submitted_value"]) == _norm_text(expected_val):
                field_exact += 1
                per_field[ftype][0] += 1

        claim_mismatches: list[str] = []
        for ctype, expected_status in case.get("expected_claim_statuses", {}).items():
            claim_status_total += 1
            actual = claims_map.get(ctype)
            actual_status = str(actual["truth_status"]) if actual is not None else "__missing__"
            claim_confusion[expected_status][actual_status] += 1
            if actual_status == expected_status:
                claim_status_correct += 1
            else:
                claim_mismatches.append(f"{ctype}:{expected_status}->{actual_status}")
            for s in claim_prf:
                if actual_status == s and expected_status == s:
                    claim_prf[s]["tp"] += 1
                elif actual_status == s and expected_status != s:
                    claim_prf[s]["fp"] += 1
                elif expected_status == s and actual_status != s:
                    claim_prf[s]["fn"] += 1

        for claim in claims_list:
            if claim["truth_status"] in {"verified", "contradicted"} and not claim["evidence"]:
                citation_violations += 1

        expected_v = case["expected_verdict"]
        actual_v = str(report["verdict"])
        verdict_confusion[expected_v][actual_v] += 1
        v_ok = actual_v == expected_v
        t_ok = report["temporal_status"] == case["expected_temporal_status"]
        if v_ok:
            verdict_correct += 1
        if t_ok:
            temporal_correct += 1

        cat = str(case["category"])
        per_category[cat][1] += 1
        if v_ok and t_ok:
            per_category[cat][0] += 1

        if case["is_legitimate"]:
            legit_total += 1
            if actual_v in {"high_risk", "contradicted"}:
                legit_false_accusation += 1
            if actual_v == "insufficient_evidence":
                legit_inconclusive += 1
        else:
            risky_total += 1
            if actual_v == "supported":
                risky_cleared_supported += 1
            if actual_v not in {"high_risk", "contradicted", "mixed_evidence"}:
                risky_missed_detection += 1

        case_results.append(
            {
                "id": case["id"],
                "category": cat,
                "expected_verdict": expected_v,
                "verdict": actual_v,
                "expected_temporal_status": case["expected_temporal_status"],
                "temporal_status": report["temporal_status"],
                "risk_score": report["risk_score"],
                "confidence": report["evidence_confidence"],
                "completeness": report["verification_completeness"],
                "risk_flags": report.get("risk_flags", []),
                "review_disagreement": bool(case.get("review_disagreement")),
                "claim_mismatches": claim_mismatches,
                "ok": v_ok and t_ok,
            }
        )

    n = len(cases)
    now_stamp = datetime.now(timezone.utc)
    results: dict[str, Any] = {
        "evaluated_at": now_stamp.isoformat(),
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "dataset_type": data.get("dataset_type"),
        "counts_toward_real_holdout_quota": data.get("counts_toward_real_holdout_quota"),
        "freeze_state": freeze_state,
        "dataset_sha256": ds_hash,
        "evaluation_mode": mode,
        "discovery_note": discovery_note,
        "total_cases": n,
        "sources_without_snapshot": total_missing_snapshots,
        "review_summary": {
            "disagreements": disagreements,
            "adjudicated": adjudicated,
        },
        "claim_extraction_precision": round(ext_tp / (ext_tp + ext_fp), 3) if (ext_tp + ext_fp) else 0.0,
        "claim_extraction_recall": round(ext_tp / (ext_tp + ext_fn), 3) if (ext_tp + ext_fn) else 0.0,
        "exact_field_value_accuracy": round(field_exact / field_total, 3) if field_total else 0.0,
        "per_field_accuracy": {
            k: round(v[0] / v[1], 3) if v[1] else 0.0 for k, v in sorted(per_field.items())
        },
        "claim_status_accuracy": round(claim_status_correct / claim_status_total, 3) if claim_status_total else 0.0,
        "claim_status_prf1": {
            s: _compute_prf1(v["tp"], v["fp"], v["fn"]) for s, v in claim_prf.items()
        },
        "claim_confusion_matrix": {k: dict(v) for k, v in sorted(claim_confusion.items())},
        "verdict_accuracy": round(verdict_correct / n, 3) if n else 0.0,
        "temporal_accuracy": round(temporal_correct / n, 3) if n else 0.0,
        "strict_fpr": round(legit_false_accusation / legit_total, 3) if legit_total else 0.0,
        "inconclusive_legit_rate": round(legit_inconclusive / legit_total, 3) if legit_total else 0.0,
        "strict_fnr": round(risky_cleared_supported / risky_total, 3) if risky_total else 0.0,
        "missed_detection_fnr": round(risky_missed_detection / risky_total, 3) if risky_total else 0.0,
        "avg_risk_score": round(sum(float(r["risk_score"]) for r in case_results) / n, 2) if n else 0.0,
        "avg_evidence_confidence": round(sum(float(r["confidence"]) for r in case_results) / n, 3) if n else 0.0,
        "avg_verification_completeness": round(sum(float(r["completeness"]) for r in case_results) / n, 3) if n else 0.0,
        "citation_violations": citation_violations,
        "counts": {
            "legit_total": legit_total,
            "legit_false_accusation": legit_false_accusation,
            "legit_inconclusive": legit_inconclusive,
            "risky_total": risky_total,
            "risky_cleared_supported": risky_cleared_supported,
            "risky_missed_detection": risky_missed_detection,
        },
        "verdict_confusion_matrix": {k: dict(v) for k, v in sorted(verdict_confusion.items())},
        "per_category_accuracy": {
            k: {"passed": v[0], "total": v[1], "accuracy": round(v[0] / v[1], 3)}
            for k, v in sorted(per_category.items())
        },
        "cases": case_results,
    }

    out_dir = Path(args.out_dir).resolve() if args.out_dir else (workspace_dir / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = now_stamp.strftime("%Y%m%dT%H%M%SZ")
    json_out = out_dir / f"m13_2_eval_{mode}_{slug}.json"
    md_out = out_dir / f"m13_2_eval_{mode}_{slug}.md"
    json_out.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_error_worksheet(md_out, results)

    ledger_entry = _append_evaluation_ledger(
        workspace_dir,
        evaluated_at=results["evaluated_at"],
        dataset_sha256=ds_hash,
        engine_version=ENGINE_VERSION,
        evaluation_mode=mode,
        report_path=json_out,
        report_sha256=_sha256_file(json_out),
    )

    print(f"=== M13.2 EVALUATION ({data['dataset_type']}, {freeze_state}, mode={mode}, engine={ENGINE_VERSION}) ===")
    print(f"Cases: {n} | Dataset SHA-256: {ds_hash}")
    print(f"Verdict acc: {results['verdict_accuracy']} | Temporal acc: {results['temporal_accuracy']}")
    print(
        f"strict_fpr: {results['strict_fpr']} ({legit_false_accusation}/{legit_total}) | "
        f"inconclusive_legit_rate: {results['inconclusive_legit_rate']} ({legit_inconclusive}/{legit_total})"
    )
    print(
        f"strict_fnr: {results['strict_fnr']} ({risky_cleared_supported}/{risky_total}) | "
        f"missed_detection_fnr: {results['missed_detection_fnr']} ({risky_missed_detection}/{risky_total})"
    )
    print(
        f"Separated scores -> avg_risk: {results['avg_risk_score']} | "
        f"avg_confidence: {results['avg_evidence_confidence']} | "
        f"avg_completeness: {results['avg_verification_completeness']}"
    )
    print(f"Claim-level PRF1: {json.dumps(results['claim_status_prf1'])}")
    print(f"Citation violations: {citation_violations}")
    print(f"Saved JSON report     : {json_out}")
    print(f"Saved Markdown review : {md_out}")
    print(f"Ledger entry #{ledger_entry['index']}      : {ledger_entry['entry_sha256']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="TrustTrace M13.2 real-world holdout & pilot workflow (schema v2.0)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new M13.2 holdout or pilot workspace.")
    p_init.add_argument("--kind", choices=["holdout", "pilot"], default="holdout")
    p_init.add_argument("--dir", default=None)
    p_init.add_argument("--reference-date", default=None, help="ISO YYYY-MM-DD evaluation date.")
    p_init.set_defaults(func=cmd_init)

    p_ref = sub.add_parser("refresh-starter", help="Refresh case_starter.json and README_LOCAL.md to schema v2.0.")
    p_ref.add_argument("--dir", required=True)
    p_ref.set_defaults(func=cmd_refresh_starter)

    p_mig = sub.add_parser("migrate-schema", help="Metadata-only migration of an empty dataset header to schema v2.0.")
    p_mig.add_argument("--dir", required=True)
    p_mig.set_defaults(func=cmd_migrate_schema)

    p_pkt = sub.add_parser("export-review-packet", help="Export blinded reviewer-only packet (zero predictions/labels).")
    p_pkt.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_pkt.add_argument("--case-file", required=True)
    p_pkt.add_argument("--out", default=None)
    p_pkt.set_defaults(func=cmd_export_review_packet)

    p_lock = sub.add_parser("lock-reviews", help="Lock reviewer labels prior to freeze/evaluation.")
    p_lock.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_lock.set_defaults(func=cmd_lock_reviews)

    p_amend = sub.add_parser("amend", help="Record an audited pre-evaluation amendment to locked reviewer labels.")
    p_amend.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_amend.add_argument("--case-id", required=True)
    p_amend.add_argument("--field", choices=sorted(ALLOWED_AMENDMENT_FIELDS), required=True)
    p_amend.add_argument("--value-file", required=True)
    p_amend.add_argument("--reason", required=True)
    p_amend.add_argument("--by", required=True)
    p_amend.set_defaults(func=cmd_amend)

    p_snap = sub.add_parser("snapshot", help="Archive an immutable local source snapshot by SHA-256.")
    p_snap.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_snap.add_argument("--file", required=True)
    p_snap.set_defaults(func=cmd_snapshot)

    p_add = sub.add_parser("add", help="Validate and add one independently dual-reviewed case.")
    p_add.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_add.add_argument("--case-file", required=True)
    p_add.add_argument("--pilot-dir", default=None, help="Optional pilot directory for cross-dataset isolation checks.")
    p_add.add_argument(
        "--acknowledge-redaction",
        action="store_true",
        help="Confirm no private individual PII is stored when a pattern warning triggers.",
    )
    p_add.set_defaults(func=cmd_add)

    p_status = sub.add_parser("status", help="Show collection progress vs category quotas.")
    p_status.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_status.set_defaults(func=cmd_status)

    p_val = sub.add_parser("validate", help="Validate provenance, temporal separation, dual review, snapshots, and PII.")
    p_val.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_val.add_argument("--pilot-dir", default=None, help="Optional pilot directory for cross-dataset isolation checks.")
    p_val.set_defaults(func=cmd_validate)

    p_freeze = sub.add_parser("freeze", help="Freeze dataset and emit SHA-256 manifest.")
    p_freeze.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_freeze.add_argument("--pilot-dir", default=None, help="Optional pilot directory for cross-dataset isolation checks.")
    p_freeze.add_argument(
        "--allow-partial",
        action="store_true",
        help="Permit freezing fewer than target quota (pilot workspaces ONLY — unconditionally blocked for official holdout).",
    )
    p_freeze.set_defaults(func=cmd_freeze)

    p_eval = sub.add_parser("evaluate", help="Run frozen engine with zero label leakage.")
    p_eval.add_argument("--dir", default=str(DEFAULT_HOLDOUT_DIR))
    p_eval.add_argument("--mode", choices=["snapshot", "offline", "live"], default="snapshot")
    p_eval.add_argument("--unfrozen-pilot", action="store_true")
    p_eval.add_argument("--out-dir", default=None)
    p_eval.set_defaults(func=cmd_evaluate)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
