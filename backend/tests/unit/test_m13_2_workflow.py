"""Unit & regression tests for the M13.2 schema v2.0 pilot/holdout workflow."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_ROOT.parent
SCRIPT = BACKEND_ROOT / "scripts" / "m13_2_workflow.py"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(BACKEND_ROOT),
    )


def _sample_case(
    tmp_path: Path,
    *,
    case_id: str = "holdout_001",
    split: str = "holdout_test",
    category: str = "genuine_opportunities",
    text: str = (
        "Organization: Microsoft\n"
        "Role: Software Engineering Intern\n"
        "Deadline: 2027-02-15\n"
        "Application: https://careers.microsoft.com/students/us/en/swe-intern"
    ),
    snapshot_path: Path | None = None,
    verdict: str = "supported",
    temporal_status: str = "current",
    original_publication_date: str | None = "2026-12-01",
    collection_date: str = "2026-12-26",
    opportunity_deadline: str | None = "2027-02-15",
    evaluation_reference_date: str = "2026-12-26",
    claim_statuses: dict[str, str] | None = None,
    sources: list[dict[str, object]] | None = None,
    is_legitimate: bool = True,
    reviewer_1: str = "AB",
    reviewer_2: str = "CD",
    reviewer_1_labels: dict[str, object] | None = None,
    reviewer_2_labels: dict[str, object] | None = None,
    review_disagreement: bool = False,
    adjudication_status: str | None = None,
    adjudicator: str | None = None,
    adjudicated_labels: dict[str, object] | None = None,
    adjudication_notes: str = "",
) -> Path:
    cs = (
        claim_statuses
        if claim_statuses is not None
        else {"organization": "verified", "application_url": "verified"}
    )
    if sources is None:
        sources = [
            {
                "url": "https://careers.microsoft.com/students/us/en/swe-intern",
                "final_url": "https://careers.microsoft.com/students/us/en/swe-intern",
                "title": "Microsoft Careers SWE Intern",
                "source_organization": "Microsoft",
                "published_date": "2026-12-01",
                "retrieved_date": "2026-12-26",
                "retrieved_at": "2026-12-26T10:15:00Z",
                "http_status": 200,
                "redirect_chain": [],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "Software Engineering Intern — Deadline: 2027-02-15",
                "snapshot_file": str(snapshot_path) if snapshot_path else None,
                "snapshot_sha256": None,
            }
        ]
    default_bundle = {
        "predictions_hidden": True,
        "verdict": verdict,
        "temporal_status": temporal_status,
        "claim_statuses": cs,
    }
    default_adj = {
        "verdict": verdict,
        "temporal_status": temporal_status,
        "claim_statuses": cs,
    }
    field_values: dict[str, str] = {"organization": "Microsoft"}
    if opportunity_deadline is not None:
        field_values["deadline"] = opportunity_deadline

    case = {
        "id": case_id,
        "category": category,
        "split": split,
        "is_legitimate": is_legitimate,
        "submitted_text": text,
        "source_collected_from": "web",
        "original_announcement_url": "https://careers.microsoft.com/students/us/en/swe-intern",
        "original_publication_date": original_publication_date,
        "collection_date": collection_date,
        "opportunity_deadline": opportunity_deadline,
        "evaluation_reference_date": evaluation_reference_date,
        "ground_truth_verdict": verdict,
        "expected_verdict": verdict,
        "expected_temporal_status": temporal_status,
        "ground_truth_sources": sources,
        "expected_claim_types": ["organization", "role", "opportunity_type", "deadline", "application_url"],
        "expected_field_values": field_values,
        "expected_claim_statuses": cs,
        "reviewer_1": reviewer_1,
        "reviewer_2": reviewer_2,
        "reviewer_1_labels": reviewer_1_labels if reviewer_1_labels is not None else default_bundle,
        "reviewer_2_labels": reviewer_2_labels if reviewer_2_labels is not None else dict(default_bundle),
        "review_disagreement": review_disagreement,
        "adjudication_status": adjudication_status
        if adjudication_status is not None
        else ("adjudicated" if review_disagreement else "unanimous"),
        "adjudicator": adjudicator,
        "adjudicated_labels": adjudicated_labels if adjudicated_labels is not None else default_adj,
        "adjudication_notes": adjudication_notes,
        "amendments": [],
        "notes": "Verified independently against official careers posting.",
    }
    p = tmp_path / f"{case_id}.json"
    p.write_text(json.dumps(case, indent=2), encoding="utf-8")
    return p


def test_full_v2_lifecycle_preserves_provenance_temporal_and_review_fields(tmp_path: Path) -> None:
    pilot = tmp_path / "pilot"
    holdout = tmp_path / "holdout"
    snap_src = tmp_path / "official.txt"
    snap_src.write_text(
        "Organization: Microsoft\n"
        "Role: Software Engineering Intern\n"
        "Deadline: 2027-02-15\n"
        "Apply at https://careers.microsoft.com/students/us/en/swe-intern\n",
        encoding="utf-8",
    )

    assert _run_cli("init", "--kind", "pilot", "--dir", str(pilot), "--reference-date", "2026-12-26").returncode == 0
    assert _run_cli("init", "--kind", "holdout", "--dir", str(holdout), "--reference-date", "2026-12-26").returncode == 0
    ds = json.loads((holdout / "m13_2_holdout.json").read_text(encoding="utf-8"))
    assert ds["counts_toward_real_holdout_quota"] is True
    assert ds["schema_version"] == "2.0"

    snap_res = _run_cli("snapshot", "--dir", str(pilot), "--file", str(snap_src))
    assert snap_res.returncode == 0
    snap_meta = json.loads(snap_res.stdout)
    assert snap_meta["snapshot_file"].startswith("snapshots/")
    assert snap_meta["retrieved_at"].endswith("Z")

    p_case_file = _sample_case(tmp_path, case_id="pilot_life", split="pilot_only", snapshot_path=snap_src)
    assert _run_cli("add", "--dir", str(pilot), "--case-file", str(p_case_file)).returncode == 0
    assert _run_cli("validate", "--dir", str(pilot)).returncode == 0

    saved = json.loads((pilot / "m13_2_pilot.json").read_text(encoding="utf-8"))["cases"][0]
    src = saved["ground_truth_sources"][0]
    for key in (
        "final_url",
        "retrieved_at",
        "http_status",
        "redirect_chain",
        "source_organization",
        "published_date",
        "evidence_excerpt",
        "snapshot_file",
        "snapshot_sha256",
    ):
        assert key in src
    for key in (
        "original_publication_date",
        "collection_date",
        "opportunity_deadline",
        "evaluation_reference_date",
        "reviewer_1",
        "reviewer_2",
        "reviewer_1_labels",
        "reviewer_2_labels",
        "review_disagreement",
        "adjudicator",
        "adjudicated_labels",
        "adjudication_notes",
    ):
        assert key in saved

    # Official holdout forbids partial freeze even with --allow-partial (S10b)
    h_case_file = _sample_case(tmp_path, case_id="holdout_001", split="holdout_test", snapshot_path=snap_src)
    assert _run_cli("add", "--dir", str(holdout), "--case-file", str(h_case_file), "--pilot-dir", str(tmp_path / "empty_pilot")).returncode == 0
    assert _run_cli("lock-reviews", "--dir", str(holdout)).returncode == 0
    assert _run_cli("freeze", "--dir", str(holdout)).returncode != 0
    res_forbidden = _run_cli("freeze", "--dir", str(holdout), "--allow-partial")
    assert res_forbidden.returncode != 0
    assert "unconditionally prohibited" in res_forbidden.stderr

    # Pilot can dry-run partial freeze only after locking reviews
    assert _run_cli("evaluate", "--dir", str(pilot), "--mode", "snapshot", "--unfrozen-pilot").returncode != 0
    assert _run_cli("lock-reviews", "--dir", str(pilot)).returncode == 0
    assert _run_cli("freeze", "--dir", str(pilot)).returncode != 0
    assert _run_cli("freeze", "--dir", str(pilot), "--allow-partial").returncode == 0
    manifest = json.loads((pilot / "freeze_manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine_version"] == "0.4.3-p0"
    assert manifest["schema_version"] == "2.0"
    assert "review_lock_sha256" in manifest

    eval_res = _run_cli("evaluate", "--dir", str(pilot), "--mode", "snapshot")
    assert eval_res.returncode == 0, eval_res.stderr
    assert "engine=0.4.3-p0" in eval_res.stdout

    report = json.loads(next((pilot / "reports").glob("m13_2_eval_snapshot_*.json")).read_text(encoding="utf-8"))
    assert report["schema_version"] == "2.0"
    assert report["engine_version"] == "0.4.3-p0"
    assert report["verdict_accuracy"] == 1.0
    assert report["citation_violations"] == 0
    assert (pilot / "reports" / "evaluation_ledger.jsonl").exists()

    # Adding after evaluation reports exist is blocked
    unfrozen = tmp_path / "holdout_after_eval"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(unfrozen), "--reference-date", "2026-12-26").returncode == 0
    (unfrozen / "reports" / "m13_2_eval_snapshot_dummy.json").write_text("{}", encoding="utf-8")
    res_after = _run_cli("add", "--dir", str(unfrozen), "--case-file", str(h_case_file))
    assert res_after.returncode != 0
    assert "Blind-labelling guardrail" in res_after.stderr or "Blind-review guardrail" in res_after.stderr


def test_provenance_and_timestamp_validation(tmp_path: Path) -> None:
    holdout = tmp_path / "holdout"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(holdout), "--reference-date", "2026-12-26").returncode == 0

    # Missing timezone in retrieved_at
    bad_ts = _sample_case(
        tmp_path,
        case_id="bad_tz",
        sources=[
            {
                "url": "https://careers.microsoft.com/a",
                "final_url": "https://careers.microsoft.com/a",
                "title": "MS",
                "source_organization": "Microsoft",
                "published_date": "2026-12-01",
                "retrieved_date": "2026-12-26",
                "retrieved_at": "2026-12-26T10:00:00",  # no TZ
                "http_status": 200,
                "redirect_chain": [],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "Quote",
                "snapshot_file": None,
                "snapshot_sha256": None,
            }
        ],
    )
    res = _run_cli("add", "--dir", str(holdout), "--case-file", str(bad_ts))
    assert res.returncode != 0
    assert "ISO 8601 timestamp with timezone" in res.stderr

    # Missing source_organization and evidence_excerpt + invalid http_status + redirect_chain
    bad_prov = _sample_case(
        tmp_path,
        case_id="bad_prov",
        sources=[
            {
                "url": "https://careers.microsoft.com/a",
                "final_url": "not-a-url",
                "title": "MS",
                "source_organization": "",
                "published_date": "2027-01-05",  # after retrieved_at
                "retrieved_date": "2026-12-25",  # mismatches retrieved_at date
                "retrieved_at": "2026-12-26T10:00:00+00:00",
                "http_status": 999,
                "redirect_chain": ["ftp://bad"],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "",
                "snapshot_file": None,
                "snapshot_sha256": None,
            }
        ],
    )
    res2 = _run_cli("add", "--dir", str(holdout), "--case-file", str(bad_prov))
    assert res2.returncode != 0
    for expected_msg in (
        "final_url",
        "retrieved_date",
        "http_status",
        "redirect_chain",
        "source_organization",
        "published_date",
        "evidence_excerpt",
    ):
        assert expected_msg in res2.stderr


def test_temporal_consistency_validation(tmp_path: Path) -> None:
    holdout = tmp_path / "holdout"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(holdout), "--reference-date", "2026-12-26").returncode == 0

    bad_dates = _sample_case(
        tmp_path,
        case_id="bad_dates",
        original_publication_date="2026-12-28",  # after collection_date & deadline
        collection_date="2026-12-26",
        opportunity_deadline="2026-12-20",  # before reference_date while marked current
        evaluation_reference_date="2026-12-25",  # != dataset reference_date
        temporal_status="current",
    )
    res = _run_cli("add", "--dir", str(holdout), "--case-file", str(bad_dates))
    assert res.returncode != 0
    assert "evaluation_reference_date" in res.stderr
    assert "after 'collection_date'" in res.stderr
    assert "before 'original_publication_date'" in res.stderr
    assert "opportunity_deadline" in res.stderr


def test_dual_reviewer_disagreement_and_adjudication(tmp_path: Path) -> None:
    holdout = tmp_path / "holdout"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(holdout), "--reference-date", "2026-12-26").returncode == 0

    # Same reviewer rejected
    same_rev = _sample_case(tmp_path, case_id="same_rev", reviewer_1="AB", reviewer_2="ab")
    res_same = _run_cli("add", "--dir", str(holdout), "--case-file", str(same_rev))
    assert res_same.returncode != 0
    assert "distinct reviewers" in res_same.stderr

    # Prediction leak inside reviewer labels & predictions_hidden False rejected
    leaked = _sample_case(
        tmp_path,
        case_id="leaked_pred",
        reviewer_1_labels={
            "predictions_hidden": False,
            "trusttrace_verdict": "supported",
            "verdict": "supported",
            "temporal_status": "current",
            "claim_statuses": {"organization": "verified", "application_url": "verified"},
        },
    )
    res_leak = _run_cli("add", "--dir", str(holdout), "--case-file", str(leaked))
    assert res_leak.returncode != 0
    assert "forbidden TrustTrace prediction keys" in res_leak.stderr
    assert "predictions_hidden" in res_leak.stderr

    # Undeclared disagreement rejected
    r1_b = {
        "predictions_hidden": True,
        "verdict": "supported",
        "temporal_status": "current",
        "claim_statuses": {"organization": "verified", "application_url": "verified"},
    }
    r2_b = {
        "predictions_hidden": True,
        "verdict": "mixed_evidence",
        "temporal_status": "current",
        "claim_statuses": {"organization": "verified", "application_url": "unverified"},
    }
    undec = _sample_case(
        tmp_path,
        case_id="undeclared_dis",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=False,
    )
    res_undec = _run_cli("add", "--dir", str(holdout), "--case-file", str(undec))
    assert res_undec.returncode != 0
    assert "review_disagreement" in res_undec.stderr

    # Declared disagreement without adjudicator/notes rejected
    no_adj = _sample_case(
        tmp_path,
        case_id="no_adj",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=True,
        adjudicator=None,
        adjudication_notes="",
    )
    res_no_adj = _run_cli("add", "--dir", str(holdout), "--case-file", str(no_adj))
    assert res_no_adj.returncode != 0
    assert "'adjudicator' is required" in res_no_adj.stderr
    assert "'adjudication_notes' is required" in res_no_adj.stderr

    # Proper disagreement with independent adjudicator succeeds
    good_adj = _sample_case(
        tmp_path,
        case_id="good_adj",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=True,
        adjudication_status="adjudicated",
        adjudicator="EF",
        adjudication_notes="Confirmed official careers URL matches announcement directly.",
    )
    res_ok = _run_cli("add", "--dir", str(holdout), "--case-file", str(good_adj))
    assert res_ok.returncode == 0, res_ok.stderr

    # Adjudicator matching reviewer_1 or reviewer_2 must be rejected (3-way distinctness)
    self_adj_1 = _sample_case(
        tmp_path,
        case_id="self_adj_1",
        text="Organization: Google\nRole: Intern\nDeadline: 2027-02-20",
        reviewer_1="AB",
        reviewer_2="CD",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=True,
        adjudication_status="adjudicated",
        adjudicator="ab",
        adjudication_notes="Reviewer 1 tried to self-adjudicate.",
    )
    res_s1 = _run_cli("add", "--dir", str(holdout), "--case-file", str(self_adj_1))
    assert res_s1.returncode != 0
    assert "distinct from 'reviewer_1'" in res_s1.stderr

    self_adj_2 = _sample_case(
        tmp_path,
        case_id="self_adj_2",
        text="Organization: Meta\nRole: Intern\nDeadline: 2027-02-21",
        reviewer_1="AB",
        reviewer_2="CD",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=True,
        adjudication_status="adjudicated",
        adjudicator="CD",
        adjudication_notes="Reviewer 2 tried to self-adjudicate.",
    )
    res_s2 = _run_cli("add", "--dir", str(holdout), "--case-file", str(self_adj_2))
    assert res_s2.returncode != 0
    assert "distinct from 'reviewer_2'" in res_s2.stderr

    # Pending adjudication allowed during collection/validate, blocked at lock-reviews & freeze
    pending_ws = tmp_path / "pending_ws"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(pending_ws), "--reference-date", "2026-12-26").returncode == 0
    pending_case = _sample_case(
        tmp_path,
        case_id="pending_001",
        reviewer_1="AB",
        reviewer_2="CD",
        reviewer_1_labels=r1_b,
        reviewer_2_labels=r2_b,
        review_disagreement=True,
        adjudication_status="pending_adjudication",
        adjudicator=None,
        adjudicated_labels=None,
        adjudication_notes="Awaiting independent third reviewer.",
    )
    assert _run_cli("add", "--dir", str(pending_ws), "--case-file", str(pending_case)).returncode == 0
    val_p = _run_cli("validate", "--dir", str(pending_ws))
    assert val_p.returncode == 0
    assert "awaiting independent third-reviewer adjudication" in val_p.stdout
    assert _run_cli("lock-reviews", "--dir", str(pending_ws)).returncode != 0
    assert _run_cli("freeze", "--dir", str(pending_ws), "--allow-partial").returncode != 0


def test_pilot_holdout_separation_and_tamper_detection(tmp_path: Path) -> None:
    pilot = tmp_path / "pilot"
    holdout = tmp_path / "holdout"
    assert _run_cli("init", "--kind", "pilot", "--dir", str(pilot), "--reference-date", "2026-12-26").returncode == 0
    assert _run_cli("init", "--kind", "holdout", "--dir", str(holdout), "--reference-date", "2026-12-26").returncode == 0

    pilot_data = json.loads((pilot / "m13_2_pilot.json").read_text(encoding="utf-8"))
    holdout_data = json.loads((holdout / "m13_2_holdout.json").read_text(encoding="utf-8"))
    assert pilot_data["counts_toward_real_holdout_quota"] is False
    assert pilot_data["total_target"] == 6
    assert holdout_data["counts_toward_real_holdout_quota"] is True
    assert holdout_data["total_target"] == 100

    # Cross-split rejection
    pilot_case = _sample_case(tmp_path, case_id="pilot_001", split="pilot_only")
    res_cross = _run_cli("add", "--dir", str(holdout), "--case-file", str(pilot_case))
    assert res_cross.returncode != 0
    assert "Never transfer pilot cases into holdout" in res_cross.stderr

    # Snapshot tampering detection after lock + freeze
    snap_src = tmp_path / "s.txt"
    snap_src.write_text("Organization: Microsoft\nDeadline: 2027-02-15\n", encoding="utf-8")
    p_case = _sample_case(tmp_path, case_id="pilot_snap", split="pilot_only", snapshot_path=snap_src)
    assert _run_cli("add", "--dir", str(pilot), "--case-file", str(p_case)).returncode == 0
    assert _run_cli("lock-reviews", "--dir", str(pilot)).returncode == 0
    assert _run_cli("freeze", "--dir", str(pilot), "--allow-partial").returncode == 0

    saved_pilot = json.loads((pilot / "m13_2_pilot.json").read_text(encoding="utf-8"))
    snap_rel = saved_pilot["cases"][0]["ground_truth_sources"][0]["snapshot_file"]
    (pilot / snap_rel).write_text("TAMPERED CONTENT", encoding="utf-8")

    tamper_res = _run_cli("evaluate", "--dir", str(pilot), "--mode", "snapshot")
    assert tamper_res.returncode != 0
    assert "TAMPER CHECK FAILED" in tamper_res.stderr


def test_gitignore_has_targeted_m13_2_exclusions() -> None:
    lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert "/data/m13_2_holdout/" in lines
    assert "/data/m13_2_pilot/" in lines
    assert "/data/" not in lines
    assert "data/" not in lines


def test_metadata_only_migration_from_v1_to_v2(tmp_path: Path) -> None:
    ws = tmp_path / "legacy_holdout"
    ws.mkdir(parents=True)
    legacy = {
        "dataset_type": "m13_2_independent_holdout",
        "counts_toward_real_holdout_quota": True,
        "status": "collecting",
        "frozen_at": None,
        "engine_version_target": "0.4.3-p0",
        "reference_date": "2026-12-26",
        "target_quotas": {"genuine_opportunities": 25},
        "total_target": 100,
        "cases": [],
    }
    ds_path = ws / "m13_2_holdout.json"
    ds_path.write_text(json.dumps(legacy, indent=2), encoding="utf-8")

    mig = _run_cli("migrate-schema", "--dir", str(ws))
    assert mig.returncode == 0, mig.stderr
    assert "BEFORE_SHA256" in mig.stdout
    assert "AFTER_SHA256" in mig.stdout

    migrated = json.loads(ds_path.read_text(encoding="utf-8"))
    assert migrated["schema_version"] == "2.0"
    assert migrated["dataset_type"] == "m13_2_independent_holdout"
    assert migrated["counts_toward_real_holdout_quota"] is True
    assert migrated["reference_date"] == "2026-12-26"
    assert migrated["total_target"] == 100
    assert migrated["cases"] == []


def test_blind_packet_lock_amendment_and_silent_overwrite_detection(tmp_path: Path) -> None:
    ws = tmp_path / "blind_ws"
    snap_src = tmp_path / "page.txt"
    snap_src.write_text("Organization: Microsoft\nDeadline: 2027-02-15\n", encoding="utf-8")
    assert _run_cli("init", "--kind", "pilot", "--dir", str(ws), "--reference-date", "2026-12-26").returncode == 0

    case_file = _sample_case(tmp_path, case_id="pilot_blind", split="pilot_only", snapshot_path=snap_src)

    # Export blinded packet contains zero verdicts, excerpts, or predictions
    pkt_res = _run_cli("export-review-packet", "--dir", str(ws), "--case-file", str(case_file))
    assert pkt_res.returncode == 0, pkt_res.stderr
    pkt_path = ws / "review_packets" / "pilot_blind_packet.json"
    pkt = json.loads(pkt_path.read_text(encoding="utf-8"))
    assert pkt["predictions_accessible"] is False
    assert "ground_truth_verdict" not in pkt
    assert "expected_verdict" not in pkt
    assert "evidence_excerpt" not in pkt["archived_sources"][0]
    assert "supports_or_contradicts" not in pkt["archived_sources"][0]

    assert _run_cli("add", "--dir", str(ws), "--case-file", str(case_file)).returncode == 0
    # Evaluating before review lock must be refused
    pre_lock_eval = _run_cli("evaluate", "--dir", str(ws), "--mode", "snapshot", "--unfrozen-pilot")
    assert pre_lock_eval.returncode != 0
    assert "review_locks.json" in pre_lock_eval.stderr

    # Lock reviews
    assert _run_cli("lock-reviews", "--dir", str(ws)).returncode == 0

    # Adding after lock must fail
    extra = _sample_case(
        tmp_path,
        case_id="pilot_extra",
        split="pilot_only",
        text="Organization: Acme\nRole: Intern\nDeadline: 2027-03-01",
    )
    assert _run_cli("add", "--dir", str(ws), "--case-file", str(extra)).returncode != 0

    # Valid pre-evaluation amendment records immutable audit trail
    amend_val = tmp_path / "amend_r1.json"
    amend_val.write_text(
        json.dumps(
            {
                "predictions_hidden": True,
                "verdict": "supported",
                "temporal_status": "current",
                "claim_statuses": {"organization": "verified", "application_url": "verified"},
            }
        ),
        encoding="utf-8",
    )
    amend_res = _run_cli(
        "amend",
        "--dir",
        str(ws),
        "--case-id",
        "pilot_blind",
        "--field",
        "reviewer_1_labels",
        "--value-file",
        str(amend_val),
        "--reason",
        "Fixed typo in reviewer 1 attestation bundle prior to evaluation.",
        "--by",
        "AB",
    )
    assert amend_res.returncode == 0, amend_res.stderr
    saved = json.loads((ws / "m13_2_pilot.json").read_text(encoding="utf-8"))["cases"][0]
    assert len(saved["amendments"]) == 1
    assert saved["amendments"][0]["amended_by"] == "AB"
    assert saved["amendments"][0]["previous_sha256"] != ""

    # Silent post-lock overwrite detected by validate
    ds_path = ws / "m13_2_pilot.json"
    tampered = json.loads(ds_path.read_text(encoding="utf-8"))
    tampered["cases"][0]["adjudication_notes"] = "silent edit"
    ds_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
    tamper_val = _run_cli("validate", "--dir", str(ws))
    assert tamper_val.returncode != 0
    assert "REVIEW LOCK VIOLATION" in tamper_val.stderr


def test_adversarial_hardening_s1_s2d_s3_s4b_s6_s8b_s10b(tmp_path: Path) -> None:
    snap = tmp_path / "snap.txt"
    snap.write_text("Organization: Microsoft\nRole: Intern\nDeadline: 2027-02-15\n", encoding="utf-8")

    # S1: Nested forbidden key in reviewer bundle, extra key on source, prediction marker in title/excerpt
    ws1 = tmp_path / "ws1"
    assert _run_cli("init", "--kind", "pilot", "--dir", str(ws1), "--reference-date", "2026-12-26").returncode == 0
    nested_case = _sample_case(
        tmp_path,
        case_id="pilot_nested",
        split="pilot_only",
        snapshot_path=snap,
        reviewer_1_labels={
            "predictions_hidden": True,
            "verdict": "supported",
            "temporal_status": "current",
            "claim_statuses": {"organization": "verified", "application_url": "verified"},
            "nested": [{"trusttrace_verdict": "high_risk", "risk_score": 88}],
        },
    )
    r_nest = _run_cli("add", "--dir", str(ws1), "--case-file", str(nested_case))
    assert r_nest.returncode != 0
    assert "nested[0].trusttrace_verdict" in r_nest.stderr
    assert "nested[0].risk_score" in r_nest.stderr

    extra_src_case = _sample_case(
        tmp_path,
        case_id="pilot_extra_src",
        split="pilot_only",
        snapshot_path=snap,
        sources=[
            {
                "url": "https://careers.microsoft.com/a",
                "final_url": "https://careers.microsoft.com/a",
                "title": "Legitimate anti-scam warning: risk score discussion",  # must NOT false-positive
                "source_organization": "Microsoft",
                "published_date": "2026-12-01",
                "retrieved_date": "2026-12-26",
                "retrieved_at": "2026-12-26T10:15:00Z",
                "http_status": 200,
                "redirect_chain": [],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "Apply directly — never pay registration fees.",
                "snapshot_file": str(snap),
                "snapshot_sha256": None,
                "unexpected_meta": "bad",
            }
        ],
    )
    r_ext = _run_cli("add", "--dir", str(ws1), "--case-file", str(extra_src_case))
    assert r_ext.returncode != 0
    assert "unexpected key(s): ['unexpected_meta']" in r_ext.stderr
    assert "prediction marker" not in r_ext.stderr

    marker_src_case = _sample_case(
        tmp_path,
        case_id="pilot_marker_src",
        split="pilot_only",
        snapshot_path=snap,
        sources=[
            {
                "url": "https://careers.microsoft.com/a",
                "final_url": "https://careers.microsoft.com/a",
                "title": "MS [trusttrace_verdict=supported]",
                "source_organization": "Microsoft",
                "published_date": "2026-12-01",
                "retrieved_date": "2026-12-26",
                "retrieved_at": "2026-12-26T10:15:00Z",
                "http_status": 200,
                "redirect_chain": [],
                "supports_or_contradicts": "supporting",
                "source_type": "official",
                "authority_level": "tier_1_official",
                "evidence_excerpt": "risk_score=90",
                "snapshot_file": str(snap),
                "snapshot_sha256": None,
            }
        ],
    )
    r_mrk = _run_cli("add", "--dir", str(ws1), "--case-file", str(marker_src_case))
    assert r_mrk.returncode != 0
    assert "title contains TrustTrace prediction marker" in r_mrk.stderr
    assert "evidence_excerpt contains TrustTrace prediction marker" in r_mrk.stderr

    # S2d / S3 / S6: Lock-chain history, new_value, forged amendments, lock_history tamper, source tamper
    ws2 = tmp_path / "ws2"
    assert _run_cli("init", "--kind", "pilot", "--dir", str(ws2), "--reference-date", "2026-12-26").returncode == 0
    c2 = _sample_case(tmp_path, case_id="pilot_chain", split="pilot_only", snapshot_path=snap)
    assert _run_cli("add", "--dir", str(ws2), "--case-file", str(c2)).returncode == 0
    assert _run_cli("lock-reviews", "--dir", str(ws2)).returncode == 0
    lock_orig = json.loads((ws2 / "review_locks.json").read_text(encoding="utf-8"))
    orig_lock_sha = lock_orig["current_lock_sha256"]

    val_file = tmp_path / "r1_new.json"
    val_file.write_text(
        json.dumps(
            {
                "predictions_hidden": True,
                "verdict": "supported",
                "temporal_status": "current",
                "claim_statuses": {"organization": "verified", "application_url": "verified"},
                "reviewer_note": "clarified",
            }
        ),
        encoding="utf-8",
    )
    assert (
        _run_cli(
            "amend",
            "--dir",
            str(ws2),
            "--case-id",
            "pilot_chain",
            "--field",
            "reviewer_1_labels",
            "--value-file",
            str(val_file),
            "--reason",
            "Add clarifying reviewer note pre-eval",
            "--by",
            "AB",
        ).returncode
        == 0
    )
    lock_after = json.loads((ws2 / "review_locks.json").read_text(encoding="utf-8"))
    assert lock_after["previous_lock_sha256"] == orig_lock_sha
    assert len(lock_after["lock_history"]) == 1
    assert lock_after["lock_history"][0]["lock_sha256"] == orig_lock_sha
    saved_amend = json.loads((ws2 / "m13_2_pilot.json").read_text(encoding="utf-8"))["cases"][0]["amendments"][0]
    assert "previous_value" in saved_amend and "new_value" in saved_amend
    assert saved_amend["previous_lock_sha256"] == orig_lock_sha

    # S2d: forged amendments[] caught
    ds2_path = ws2 / "m13_2_pilot.json"
    ds2_orig = ds2_path.read_text(encoding="utf-8")
    ds2_forged = json.loads(ds2_orig)
    ds2_forged["cases"][0]["amendments"].append({"forged": True})
    ds2_path.write_text(json.dumps(ds2_forged, indent=2), encoding="utf-8")
    assert _run_cli("validate", "--dir", str(ws2)).returncode != 0
    ds2_path.write_text(ds2_orig, encoding="utf-8")

    # S6: unfrozen post-lock source URL edit caught
    ds2_src = json.loads(ds2_orig)
    ds2_src["cases"][0]["ground_truth_sources"][0]["url"] = "https://spoof.example/fake"
    ds2_path.write_text(json.dumps(ds2_src, indent=2), encoding="utf-8")
    assert _run_cli("validate", "--dir", str(ws2)).returncode != 0
    assert _run_cli("evaluate", "--dir", str(ws2), "--mode", "snapshot", "--unfrozen-pilot").returncode != 0
    ds2_path.write_text(ds2_orig, encoding="utf-8")

    # Lock history tampering caught
    lk_path = ws2 / "review_locks.json"
    lk_orig = lk_path.read_text(encoding="utf-8")
    lk_tampered = json.loads(lk_orig)
    lk_tampered["lock_history"] = []
    lk_path.write_text(json.dumps(lk_tampered, indent=2), encoding="utf-8")
    assert _run_cli("validate", "--dir", str(ws2)).returncode != 0
    lk_path.write_text(lk_orig, encoding="utf-8")

    # S4b: External --out-dir evaluation recorded in workspace ledger; post-eval amend/add blocked; ledger tamper caught
    ext_out = tmp_path / "external_reports"
    assert (
        _run_cli(
            "evaluate",
            "--dir",
            str(ws2),
            "--mode",
            "snapshot",
            "--unfrozen-pilot",
            "--out-dir",
            str(ext_out),
        ).returncode
        == 0
    )
    ledger_path = ws2 / "reports" / "evaluation_ledger.jsonl"
    assert ledger_path.exists()
    r_post_amend = _run_cli(
        "amend",
        "--dir",
        str(ws2),
        "--case-id",
        "pilot_chain",
        "--field",
        "reviewer_1_labels",
        "--value-file",
        str(val_file),
        "--reason",
        "Should fail post-eval",
        "--by",
        "AB",
    )
    assert r_post_amend.returncode != 0
    assert "evaluation_ledger.jsonl" in r_post_amend.stderr

    # Ledger tamper caught
    ledger_orig = ledger_path.read_text(encoding="utf-8")
    ledger_path.write_text("", encoding="utf-8")
    r_led_tamper = _run_cli("validate", "--dir", str(ws2))
    assert r_led_tamper.returncode != 0
    assert "EVALUATION LEDGER VIOLATION" in r_led_tamper.stderr
    ledger_path.write_text(ledger_orig, encoding="utf-8")

    # S8b: Pilot-to-holdout transfer blocked even when split AND id are changed
    ws_h = tmp_path / "ws_holdout"
    assert _run_cli("init", "--kind", "holdout", "--dir", str(ws_h), "--reference-date", "2026-12-26").returncode == 0
    pilot_id_case = _sample_case(
        tmp_path,
        case_id="pilot_999",
        split="holdout_test",
        text="Organization: BrandNew\nRole: Intern\nDeadline: 2027-04-01",
    )
    r_pid = _run_cli("add", "--dir", str(ws_h), "--case-file", str(pilot_id_case), "--pilot-dir", str(ws2))
    assert r_pid.returncode != 0
    assert "pilot-prefixed case ID" in r_pid.stderr

    copied_text_case = _sample_case(
        tmp_path,
        case_id="holdout_007",
        split="holdout_test",
        snapshot_path=snap,
    )
    r_copy = _run_cli("add", "--dir", str(ws_h), "--case-file", str(copied_text_case), "--pilot-dir", str(ws2))
    assert r_copy.returncode != 0
    assert "pilot-to-holdout transfer rejected" in r_copy.stderr


