"""TrustTrace M13-ready offline evaluation harness.

Measures:
  - Claim-type extraction precision & recall
  - EXACT field-value extraction accuracy (overall + per field)
  - Claim-level truth_status accuracy
  - Verdict accuracy & full confusion matrix
  - Per-category accuracy
  - Corrected FPR/FNR definitions:
      * strict_fpr: legitimate cases falsely accused (`high_risk` or `contradicted`)
      * inconclusive_legit_rate: legitimate cases left `insufficient_evidence`
      * strict_fnr: risky cases dangerously cleared as `supported`
      * missed_detection_fnr: risky cases NOT flagged `high_risk` / `contradicted`
  - Citation correctness (zero `verified`/`contradicted` claims without evidence)

NOTE: Metrics on `eval_dataset.json` are from a synthetic fixture benchmark and
must NOT be claimed as real-world production accuracy.
"""

from collections import defaultdict
import argparse
from datetime import date
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.providers import EvidenceCandidate, FixtureSearchProvider
from app.services.pipeline import verify_announcement

FIXTURE_PATH = BACKEND_ROOT / "tests" / "fixtures" / "eval_dataset.json"


def _build_provider(raw_candidates: list[dict[str, str]]) -> FixtureSearchProvider:
    grouped: list[tuple[str, list[EvidenceCandidate]]] = []
    for cand in raw_candidates:
        grouped.append(
            (
                cand["keyword"],
                [
                    EvidenceCandidate(
                        url=cand["url"],
                        title=cand["title"],
                        snippet=cand["snippet"],
                        content_text=cand["content_text"],
                        source_type=SourceType(cand["source_type"]),
                        authority_level=AuthorityLevel(cand["authority_level"]),
                    )
                ],
            )
        )
    return FixtureSearchProvider(grouped)


def _norm_val(value: object) -> str:
    return " ".join(str(value or "").lower().split()).strip()


def run_evaluation(dataset_path: Path = FIXTURE_PATH) -> dict[str, object]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    ref_date = date.fromisoformat(data["reference_date"])
    cases = data["cases"]

    ext_tp = ext_fp = ext_fn = 0
    field_total = field_exact = 0
    per_field: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [exact, total]
    claim_status_total = claim_status_correct = 0
    verdict_correct = 0
    temporal_correct = 0

    legit_total = legit_false_accusation = legit_inconclusive = 0
    risky_total = risky_cleared_supported = risky_missed_detection = 0
    citation_violations = 0

    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_category: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [passed, total]
    case_results: list[dict[str, object]] = []

    for case in cases:
        provider = _build_provider(case.get("candidates", []))
        report = verify_announcement(
            case["submitted_text"],
            search_provider=provider,
            reference_date=ref_date,
            submission_id=case["id"],
        )

        claims_list = report["claims"]  # type: ignore[union-attr]
        extracted_types = {str(c["type"]) for c in claims_list}
        expected_types = set(case.get("expected_claim_types", []))
        ext_tp += len(extracted_types & expected_types)
        ext_fp += len(extracted_types - expected_types)
        ext_fn += len(expected_types - extracted_types)

        claims_map = {str(c["type"]): c for c in claims_list}

        # Exact field-value accuracy
        for ftype, expected_val in case.get("expected_field_values", {}).items():
            field_total += 1
            per_field[ftype][1] += 1
            actual = claims_map.get(ftype)
            if actual is not None and _norm_val(actual["submitted_value"]) == _norm_val(expected_val):
                field_exact += 1
                per_field[ftype][0] += 1

        # Claim truth_status accuracy
        for ctype, expected_status in case.get("expected_claim_statuses", {}).items():
            claim_status_total += 1
            actual = claims_map.get(ctype)
            if actual and actual["truth_status"] == expected_status:
                claim_status_correct += 1

        # Zero-hallucination citation guardrail
        for claim in claims_list:
            if claim["truth_status"] in {"verified", "contradicted"} and not claim["evidence"]:
                citation_violations += 1

        expected_v = case["expected_verdict"]
        actual_v = str(report["verdict"])
        confusion[expected_v][actual_v] += 1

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
                "verdict": actual_v,
                "expected_verdict": expected_v,
                "risk_score": report["risk_score"],
                "confidence": report["evidence_confidence"],
                "completeness": report["verification_completeness"],
                "temporal_status": report["temporal_status"],
                "ok": v_ok and t_ok,
            }
        )

    precision = ext_tp / (ext_tp + ext_fp) if (ext_tp + ext_fp) else 0.0
    recall = ext_tp / (ext_tp + ext_fn) if (ext_tp + ext_fn) else 0.0
    exact_acc = field_exact / field_total if field_total else 0.0
    status_acc = claim_status_correct / claim_status_total if claim_status_total else 0.0

    avg_completeness = (
        sum(float(r["completeness"]) for r in case_results) / len(case_results)
        if case_results
        else 0.0
    )

    return {
        "dataset_type": data.get("dataset_type", "synthetic"),
        "disclaimer": data.get("disclaimer", ""),
        "total_cases": len(cases),
        "cases": case_results,
        "claim_extraction_precision": round(precision, 3),
        "claim_extraction_recall": round(recall, 3),
        "exact_field_value_accuracy": round(exact_acc, 3),
        "per_field_accuracy": {
            k: round(v[0] / v[1], 3) if v[1] else 0.0 for k, v in sorted(per_field.items())
        },
        "claim_status_accuracy": round(status_acc, 3),
        "avg_verification_completeness": round(avg_completeness, 3),
        "verdict_accuracy": round(verdict_correct / len(cases), 3) if cases else 0.0,
        "temporal_accuracy": round(temporal_correct / len(cases), 3) if cases else 0.0,
        "strict_fpr": round(legit_false_accusation / legit_total, 3) if legit_total else 0.0,
        "inconclusive_legit_rate": round(legit_inconclusive / legit_total, 3) if legit_total else 0.0,
        "strict_fnr": round(risky_cleared_supported / risky_total, 3) if risky_total else 0.0,
        "missed_detection_fnr": round(risky_missed_detection / risky_total, 3) if risky_total else 0.0,
        "citation_violations": citation_violations,
        "confusion_matrix": {k: dict(v) for k, v in sorted(confusion.items())},
        "per_category_accuracy": {
            k: {"passed": v[0], "total": v[1], "accuracy": round(v[0] / v[1], 3)}
            for k, v in sorted(per_category.items())
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate TrustTrace against a labelled dataset.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=FIXTURE_PATH,
        help="Path to labelled evaluation dataset JSON (defaults to synthetic regression fixture).",
    )
    args = parser.parse_args()
    metrics = run_evaluation(args.dataset)
    print("=== TRUSTTRACE SYNTHETIC BENCHMARK EVALUATION ===")
    print(f"Dataset type: {metrics['dataset_type']} ({metrics['total_cases']} cases)")
    print(f"NOTICE: {metrics['disclaimer']}\n")

    print(f"{'CASE':<34} {'CATEGORY':<22} {'EXPECTED':<21} {'ACTUAL':<21} {'RISK':>4} {'OK'}")
    print("-" * 110)
    for row in metrics["cases"]:  # type: ignore[union-attr]
        mark = "PASS" if row["ok"] else "FAIL"
        print(
            f"{row['id']:<34} {row['category']:<22} {row['expected_verdict']:<21} "
            f"{row['verdict']:<21} {row['risk_score']:>4} {mark}"
        )

    print("\nSummary Metrics (synthetic fixture — NOT production accuracy):")
    for key in [
        "claim_extraction_precision",
        "claim_extraction_recall",
        "exact_field_value_accuracy",
        "claim_status_accuracy",
        "avg_verification_completeness",
        "verdict_accuracy",
        "temporal_accuracy",
        "strict_fpr",
        "inconclusive_legit_rate",
        "strict_fnr",
        "missed_detection_fnr",
        "citation_violations",
    ]:
        print(f"  {key:<28}: {metrics[key]}")

    print("\nPer-field exact accuracy:", json.dumps(metrics["per_field_accuracy"]))
    print("Per-category accuracy   :", json.dumps(metrics["per_category_accuracy"]))
    print("Verdict confusion matrix:", json.dumps(metrics["confusion_matrix"]))

    all_ok = all(row["ok"] for row in metrics["cases"]) and metrics["citation_violations"] == 0  # type: ignore[union-attr]
    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
