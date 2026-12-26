"""Regression tests for P0 target-attributed matching & denial handling (0.4.3-p0)."""

from datetime import date
import json
from pathlib import Path

from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.providers import EvidenceCandidate, FixtureSearchProvider
from app.services.matching.matcher import _is_domain_warning, _is_targeted_denial
from app.services.pipeline import verify_announcement

PRACTICE_100_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "m13_2_practice_100.json"


def _load_practice_cases() -> dict[str, dict]:
    data = json.loads(PRACTICE_100_PATH.read_text(encoding="utf-8"))
    return {c["id"]: c for c in data["cases"]}


def _provider_for_case(case: dict) -> FixtureSearchProvider:
    return FixtureSearchProvider(
        [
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
            for cand in case.get("candidates", [])
        ]
    )


def test_p0_1_all_five_tier2_false_positives_fixed() -> None:
    by_id = _load_practice_cases()
    for cid in ["TT-SYN-003", "TT-SYN-008", "TT-SYN-013", "TT-SYN-018", "TT-SYN-023"]:
        case = by_id[cid]
        report = verify_announcement(
            case["submitted_text"],
            search_provider=_provider_for_case(case),
            reference_date=date(2026, 12, 26),
        )
        assert report["verdict"] == "supported", (cid, report["verdict"], report["risk_flags"])
        assert report["risk_score"] == 0
        assert not any(f["code"] == "CONTRA_APP_URL" for f in report["risk_flags"])
        app_claim = next(c for c in report["claims"] if c["type"] == "application_url")
        assert app_claim["truth_status"] == "verified"
        assert not any(ev["relation"] == "contradicting" for ev in app_claim["evidence"])


def test_p0_1_tier1_mismatch_and_tier2_explicit_warning_still_contradict() -> None:
    tier1 = EvidenceCandidate(
        url="https://example.org/careers/ai-2027",
        title="AI Intern",
        snippet="Official.",
        content_text="Organization: Example Technologies\nProgram: AI Intern",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    rep1 = verify_announcement(
        "Organization: Example Technologies\nProgram: AI Intern\nApplication: https://example-careers.in/apply",
        search_provider=FixtureSearchProvider([("Example Technologies", [tier1])]),
    )
    app1 = next(c for c in rep1["claims"] if c["type"] == "application_url")
    assert app1["truth_status"] == "contradicted"
    assert any(f["code"] == "CONTRA_APP_URL" for f in rep1["risk_flags"])

    tier2_warn = EvidenceCandidate(
        url="https://cert.gov.in/advisory/123",
        title="Cybersecurity Advisory",
        snippet="Warning about unofficial domain.",
        content_text="Warning: scam-portal.example is unofficial and impersonating an internship portal.",
        source_type=SourceType.GOVERNMENT,
        authority_level=AuthorityLevel.TIER_2_AUTHORITATIVE,
    )
    rep2 = verify_announcement(
        "Organization: Example Technologies\nProgram: AI Intern\nApplication: https://scam-portal.example/apply",
        search_provider=FixtureSearchProvider([("Example Technologies", [tier2_warn])]),
    )
    app2 = next(c for c in rep2["claims"] if c["type"] == "application_url")
    assert app2["truth_status"] == "contradicted"
    assert any(f["code"] == "CONTRA_APP_URL" for f in rep2["risk_flags"])


def test_p0_2_and_p0_3_all_four_false_negative_contradictions_fixed() -> None:
    by_id = _load_practice_cases()

    for cid in ["TT-SYN-074", "TT-SYN-079"]:
        case = by_id[cid]
        report = verify_announcement(
            case["submitted_text"],
            search_provider=_provider_for_case(case),
            reference_date=date(2026, 12, 26),
        )
        assert report["verdict"] == "mixed_evidence", (cid, report["verdict"])
        assert report["verdict"] != "supported"
        assert any(f["code"] == "CONTRA_ELIGIBILITY" for f in report["risk_flags"])
        assert report["risk_score"] == sum(f["weight"] for f in report["score_breakdown"])

    # Program-level denial MUST NOT contradict organization existence!
    for cid in ["TT-SYN-075", "TT-SYN-080"]:
        case = by_id[cid]
        report = verify_announcement(
            case["submitted_text"],
            search_provider=_provider_for_case(case),
            reference_date=date(2026, 12, 26),
        )
        assert report["verdict"] == "contradicted", (cid, report["verdict"])
        assert any(f["code"] == "ENDORSEMENT_DENIED" for f in report["risk_flags"])

        org_claim = next(c for c in report["claims"] if c["type"] == "organization")
        assert org_claim["truth_status"] == "unverified"
        assert not any(ev["relation"] == "supporting" for ev in org_claim["evidence"])
        assert not any(ev["relation"] == "contradicting" for ev in org_claim["evidence"])

        role_claim = next(c for c in report["claims"] if c["type"] == "role")
        assert role_claim["truth_status"] == "contradicted"
        assert report["risk_score"] == sum(f["weight"] for f in report["score_breakdown"])


def test_p0_org_remains_verified_alongside_program_level_denial() -> None:
    org_site = EvidenceCandidate(
        url="https://brightpath.example.org/about",
        title="BrightPath Foundation",
        snippet="Registered nonprofit.",
        content_text="Organization: BrightPath Foundation",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    univ_denial = EvidenceCandidate(
        url="https://university.example.ac.in/notice/denial",
        title="University Notice",
        snippet="Denial.",
        content_text="University is not issuing or endorsing certificates for BrightPath Foundation Cybersecurity Trainee.",
        source_type=SourceType.ACADEMIC,
        authority_level=AuthorityLevel.TIER_2_AUTHORITATIVE,
    )
    report = verify_announcement(
        "Organization: BrightPath Foundation\nProgram: Cybersecurity Trainee",
        search_provider=FixtureSearchProvider([("BrightPath Foundation", [org_site, univ_denial])]),
    )
    org_claim = next(c for c in report["claims"] if c["type"] == "organization")
    role_claim = next(c for c in report["claims"] if c["type"] == "role")
    assert org_claim["truth_status"] == "verified"
    assert role_claim["truth_status"] == "contradicted"
    assert report["verdict"] == "contradicted"


def test_p0_probes_a_b_c_d_target_attribution() -> None:
    # Probe A: ordinary policy statement must NOT trigger denial
    assert _is_targeted_denial(
        "Microsoft does not offer paid internships requiring a deposit.",
        "Microsoft",
        ignore_domain_tokens=True,
    ) is False

    # Probe B: org issuing warning about external domain (even containing org name!)
    for bad_dom in ["fake-ms.example", "fake-microsoft.example"]:
        line = f"Warning: Microsoft is not affiliated with {bad_dom}."
        assert _is_targeted_denial(line, "Microsoft", ignore_domain_tokens=True) is False
        assert _is_domain_warning(line, bad_dom, same_host=False) is True

    # Probe C: partner domain mentioned beside unrelated OTP warning
    partner_line = "We partner with iitb.ac.in — warning: do not share OTPs."
    assert _is_domain_warning(partner_line, "iitb.ac.in", same_host=False) is False

    # Probe D: safety boilerplate MUST NOT suppress explicit warning against fake domain
    multi_line = "Microsoft only posts jobs on careers.microsoft.com; beware of fake sites like bad.example"
    assert _is_domain_warning(multi_line, "careers.microsoft.com", same_host=False) is False
    assert _is_domain_warning(multi_line, "bad.example", same_host=False) is True

    # Multiple domains & unrelated clause controls
    clause_line = "Official jobs are on careers.microsoft.com; do not apply at scam.example."
    assert _is_domain_warning(clause_line, "careers.microsoft.com", same_host=True) is False
    assert _is_domain_warning(clause_line, "scam.example", same_host=False) is True

    unauth_line = "Advisory: unauthorized domain fake-apply.example impersonates recruitment portal."
    assert _is_domain_warning(unauth_line, "fake-apply.example", same_host=False) is True


def test_p0_2_eligibility_negative_controls_stay_unverified_or_verified() -> None:
    global_cand = EvidenceCandidate(
        url="https://example.org/global",
        title="Global Program",
        snippet="Open globally.",
        content_text="Organization: Example Technologies\nEligibility: Open globally to all nationalities",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    rep_ok = verify_announcement(
        "Organization: Example Technologies\nEligibility: Worldwide",
        search_provider=FixtureSearchProvider([("Example Technologies", [global_cand])]),
    )
    elig_ok = next(c for c in rep_ok["claims"] if c["type"] == "eligibility")
    assert elig_ok["truth_status"] == "verified"

    amb_cand = EvidenceCandidate(
        url="https://example.org/amb",
        title="Intern",
        snippet="CS students.",
        content_text="Organization: Example Technologies\nEligibility: Computer science undergraduates",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    rep_amb = verify_announcement(
        "Organization: Example Technologies\nEligibility: Engineering students",
        search_provider=FixtureSearchProvider([("Example Technologies", [amb_cand])]),
    )
    elig_amb = next(c for c in rep_amb["claims"] if c["type"] == "eligibility")
    assert elig_amb["truth_status"] == "unverified"


def test_p0_3_legitimate_antiscam_disclaimers_and_policy_statements() -> None:
    disclaimers = [
        "Organization: Microsoft\nProgram: Software Engineering Intern\nBeware of fake job offers. Microsoft never charges fees and only posts jobs at careers.microsoft.com.",
        "Organization: Microsoft\nProgram: Software Engineering Intern\nMicrosoft does not endorse third-party recruitment agencies offering paid placements.",
        "Organization: Microsoft\nProgram: Software Engineering Intern\nMicrosoft does not offer paid internships requiring a deposit.",
        "Organization: Microsoft\nProgram: Software Engineering Intern\nWarning: Microsoft is not affiliated with fake-microsoft.example.",
    ]
    for body in disclaimers:
        official = EvidenceCandidate(
            url="https://careers.microsoft.com/students",
            title="Microsoft Student Careers",
            snippet="Official careers.",
            content_text=body,
            source_type=SourceType.OFFICIAL,
            authority_level=AuthorityLevel.TIER_1_OFFICIAL,
        )
        report = verify_announcement(
            "Organization: Microsoft\nProgram: Software Engineering Intern\nApplication: https://careers.microsoft.com/students",
            search_provider=FixtureSearchProvider([("Microsoft", [official])]),
        )
        assert report["verdict"] == "supported", (body, report["verdict"], report["risk_flags"])
        assert report["risk_score"] == 0
        assert not any(f["code"] in {"ENDORSEMENT_DENIED", "CONTRA_APP_URL"} for f in report["risk_flags"])
        org_claim = next(c for c in report["claims"] if c["type"] == "organization")
        assert org_claim["truth_status"] == "verified"
