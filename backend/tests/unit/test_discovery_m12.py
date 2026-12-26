"""Offline M12 tests covering BraveSearchProvider, queries, provenance, ranking, and errors."""

from datetime import datetime, timedelta, timezone
import json

import httpx
from pydantic import SecretStr
import pytest

from app.config import Settings
from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.brave import (
    BraveSearchProvider,
    build_search_provider_from_settings,
    classify_source_url,
)
from app.services.discovery.orchestrator import discover_evidence
from app.services.discovery.providers import (
    EvidenceCandidate,
    FixtureSearchProvider,
    SearchProviderError,
    UnconfiguredSearchProvider,
)
from app.services.discovery.queries import build_targeted_queries
from app.services.discovery.ranker import rank_and_deduplicate_candidates
from app.services.extraction.claims import extract_claims
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.pipeline import verify_announcement
from app.services.source_registry.registry import build_default_registry

FAKE_SECRET = "BSA_SUPER_SECRET_TEST_TOKEN_987654"

SAMPLE_POSTER_TEXT = (
    "Company: Example Technologies\n"
    "Program: AI Internship 2027\n"
    "Stipend: INR 30,000/month\n"
    "Duration: 3 months\n"
    "Registration fee: INR 499\n"
    "Deadline: 31 January 2027\n"
    "Application: http://example-careers.in/apply"
)


def _mock_brave_transport(payload: dict | None = None, status_code: int = 200, exc: Exception | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        # API key MUST travel only in X-Subscription-Token header, never in URL query params.
        assert FAKE_SECRET not in str(request.url)
        assert request.headers.get("X-Subscription-Token") == FAKE_SECRET
        if exc is not None:
            raise exc
        return httpx.Response(status_code, json=payload if payload is not None else {})

    return httpx.MockTransport(handler)


def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def test_targeted_queries_cover_all_five_categories() -> None:
    claims = extract_claims(SAMPLE_POSTER_TEXT)
    queries = build_targeted_queries(claims, registry=build_default_registry(), max_queries=5)
    categories = [q.category for q in queries]

    assert "official_announcement" in categories
    assert "opportunity_title" in categories
    assert "organization_identity" in categories
    assert "application_url" in categories
    assert "risk_reports" in categories
    assert any("site:example.org" in q.text for q in queries)


def test_brave_valid_results_with_safe_fetch_and_provenance() -> None:
    brave_payload = {
        "web": {
            "results": [
                {
                    "url": "https://example.org/ai-2027?utm_source=brave",
                    "title": "<strong>AI Internship 2027</strong> — Example Technologies",
                    "description": "Official <b>announcement</b> for AI Internship 2027.",
                    "age": "2 days ago",
                },
                {
                    "url": "https://example.org/ai-2027?utm_source=dup",
                    "title": "Duplicate entry",
                    "description": "Should deduplicate cleanly.",
                },
                {
                    "url": "https://reddit.com/r/internships/comments/123/example-tech",
                    "title": "Warning about example-careers.in fee",
                    "description": "Students report unofficial fee requests.",
                    "age": "1 week ago",
                },
            ]
        }
    }
    brave = BraveSearchProvider(
        FAKE_SECRET,
        transport=_mock_brave_transport(brave_payload),
        registry=build_default_registry(),
        claimed_org="Example Technologies",
    )
    assert FAKE_SECRET not in repr(brave)

    def page_handler(req: httpx.Request) -> httpx.Response:
        if "ai-2027" in str(req.url) and "/careers/" not in str(req.url):
            return httpx.Response(302, headers={"Location": "/careers/ai-internship-2027"})
        if "careers/ai-internship-2027" in str(req.url):
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=(
                    b"<html><head><title>AI Internship 2027</title></head><body>"
                    b"<p>Organization: Example Technologies</p>"
                    b"<p>Monthly stipend: INR 20,000</p>"
                    b"<p>Duration: 3 months</p>"
                    b"<p>Application fee: None (free to apply)</p>"
                    b"<p>Deadline: 31 January 2027</p>"
                    b"</body></html>"
                ),
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html><body><p>Community discussion warning about fee.</p></body></html>",
        )

    fetcher = SafeURLFetcher(resolver=_public_resolver, transport=httpx.MockTransport(page_handler))
    report = verify_announcement(
        SAMPLE_POSTER_TEXT,
        search_provider=brave,
        fetcher=fetcher,
        fetch_discovered_pages=True,
        max_queries=2,
        max_pages_to_fetch=2,
        registry=build_default_registry(),
    )

    # Zero secret leakage anywhere in serialized report
    assert FAKE_SECRET not in json.dumps(report)

    assert report["verdict"] == "high_risk"
    assert report["discovery"]["has_provider_failure"] is False
    assert report["discovery"]["total_pages_fetched"] == 2
    assert report["verification_summary"]["official_confirmations"]
    assert "stipend" in report["verification_summary"]["contradictions"]
    assert "registration_fee" in report["verification_summary"]["contradictions"]

    stipend_claim = next(c for c in report["claims"] if c["type"] == "stipend")
    ev = stipend_claim["evidence"][0]
    assert ev["final_url"] == "https://example.org/careers/ai-internship-2027"
    assert ev["http_status"] == 200
    assert ev["redirect_chain"] == ["https://example.org/ai-2027?utm_source=brave"]
    assert len(ev["content_hash"]) == 64
    assert len(ev["source_content_hash"]) == 64
    assert ev["fetched_via_safe_layer"] is True
    assert ev["provider_name"] == "brave"


def test_brave_empty_results_never_marked_fraud() -> None:
    brave = BraveSearchProvider(FAKE_SECRET, transport=_mock_brave_transport({"web": {"results": []}}))
    report = verify_announcement(
        "Company: Quiet Startup Labs\nRole: ML Intern\nDuration: 2 months",
        search_provider=brave,
        max_queries=2,
    )
    assert report["verdict"] == "insufficient_evidence"
    assert report["risk_score"] == 0
    assert report["discovery"]["no_results_found"] is True
    assert report["discovery"]["has_provider_failure"] is False


@pytest.mark.parametrize(
    ("status_code", "exc", "expected_code"),
    [
        (429, None, "RATE_LIMITED"),
        (401, None, "AUTH_ERROR"),
        (500, None, "API_ERROR"),
        (200, httpx.ReadTimeout("timed out"), "TIMEOUT"),
        (200, httpx.ConnectError(f"failed with {FAKE_SECRET}"), "NETWORK_ERROR"),
    ],
)
def test_brave_error_modes_never_fabricate_or_leak_secret(
    status_code: int,
    exc: Exception | None,
    expected_code: str,
) -> None:
    brave = BraveSearchProvider(
        FAKE_SECRET,
        transport=_mock_brave_transport({"web": {"results": []}}, status_code=status_code, exc=exc),
    )
    with pytest.raises(SearchProviderError) as err:
        brave.search("Example Technologies")
    assert err.value.code == expected_code
    assert FAKE_SECRET not in err.value.message

    # Through the pipeline, provider failure yields insufficient_evidence (never fabricated verified/fraud)
    report = verify_announcement(
        "Company: Quiet Startup Labs\nRole: Research Intern",
        search_provider=brave,
        max_queries=1,
    )
    assert report["verdict"] == "insufficient_evidence"
    assert report["discovery"]["has_provider_failure"] is True
    assert report["discovery"]["errors"][0]["code"] == expected_code
    assert FAKE_SECRET not in json.dumps(report)


def test_brave_invalid_json_handled_safely() -> None:
    def bad_json(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json{{{")

    brave = BraveSearchProvider(FAKE_SECRET, transport=httpx.MockTransport(bad_json))
    with pytest.raises(SearchProviderError) as err:
        brave.search("test")
    assert err.value.code == "INVALID_RESPONSE"


def test_unconfigured_api_key_handling() -> None:
    with pytest.raises(SearchProviderError) as err:
        BraveSearchProvider("   ")
    assert err.value.code == "UNCONFIGURED_API_KEY"

    s_missing = Settings(SEARCH_PROVIDER="brave", BRAVE_SEARCH_API_KEY=None)
    assert isinstance(build_search_provider_from_settings(s_missing), UnconfiguredSearchProvider)

    s_set = Settings(SEARCH_PROVIDER="brave", BRAVE_SEARCH_API_KEY=SecretStr(FAKE_SECRET))
    assert FAKE_SECRET not in repr(s_set)
    provider = build_search_provider_from_settings(s_set)
    assert isinstance(provider, BraveSearchProvider)
    assert FAKE_SECRET not in repr(provider)


def test_ssrf_redirect_during_discovered_page_fetch_blocked() -> None:
    provider = FixtureSearchProvider(
        [
            (
                "Example Technologies",
                [
                    EvidenceCandidate(
                        url="https://evil-bounce.example/post",
                        title="Example Technologies AI Internship",
                        snippet="Official looking post",
                        content_text="Official looking post",
                        source_type=SourceType.UNKNOWN,
                        authority_level=AuthorityLevel.TIER_5_UNKNOWN,
                    )
                ],
            )
        ]
    )
    fetcher = SafeURLFetcher(
        resolver=_public_resolver,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
        ),
    )
    result = discover_evidence(
        claims=extract_claims("Company: Example Technologies\nRole: AI Internship"),
        raw_text="",
        provider=provider,
        fetcher=fetcher,
        fetch_pages=True,
        max_queries=1,
    )
    assert result.status.fetch_failures
    assert result.status.fetch_failures[0]["code"] == "BLOCKED_IP"


def test_ranking_dedup_stale_and_conflicting_evidence() -> None:
    now = datetime(2026, 12, 26, tzinfo=timezone.utc)
    old_date = now - timedelta(days=500)
    fresh_date = now - timedelta(days=3)

    claims = extract_claims(SAMPLE_POSTER_TEXT)
    candidates = [
        EvidenceCandidate(
            url="https://reddit.com/r/jobs/post1",
            title="Old Example Technologies stipend thread",
            snippet="Stipend INR 10,000",
            content_text="Organization: Example Technologies\nStipend: INR 10,000/month",
            source_type=SourceType.COMMUNITY,
            authority_level=AuthorityLevel.TIER_4_COMMUNITY,
            published_at=old_date,
        ),
        EvidenceCandidate(
            url="https://example.org/careers/ai-2027?utm_source=a",
            title="AI Internship 2027 — Example Technologies",
            snippet="Official post",
            content_text="Organization: Example Technologies\nProgram: AI Internship 2027\nMonthly stipend: INR 20,000\nApplication fee: None",
            source_type=SourceType.OFFICIAL,
            authority_level=AuthorityLevel.TIER_1_OFFICIAL,
            published_at=fresh_date,
        ),
        EvidenceCandidate(
            url="https://example.org/careers/ai-2027?utm_source=b",
            title="Duplicate tracking variant",
            snippet="dup",
            content_text="dup",
            source_type=SourceType.OFFICIAL,
            authority_level=AuthorityLevel.TIER_1_OFFICIAL,
            published_at=fresh_date,
        ),
    ]
    ranked = rank_and_deduplicate_candidates(
        candidates,
        claims=claims,
        submitted_app_url="http://example-careers.in/apply",
        reference_time=now,
        stale_after_days=365,
    )
    assert len(ranked) == 2
    assert ranked[0].authority_level == AuthorityLevel.TIER_1_OFFICIAL
    assert ranked[0].is_stale is False
    assert ranked[1].is_stale is True
    assert ranked[0].rank_score > ranked[1].rank_score


def test_source_registry_classification_tiers() -> None:
    reg = build_default_registry()
    assert classify_source_url("https://careers.example.org/ai", registry=reg, claimed_org="Example Technologies") == (
        SourceType.OFFICIAL,
        AuthorityLevel.TIER_1_OFFICIAL,
    )
    assert classify_source_url("https://scholarships.gov.in/2027") == (
        SourceType.GOVERNMENT,
        AuthorityLevel.TIER_2_AUTHORITATIVE,
    )
    assert classify_source_url("https://iitb.ac.in/intern") == (
        SourceType.ACADEMIC,
        AuthorityLevel.TIER_2_AUTHORITATIVE,
    )
    assert classify_source_url("https://reddit.com/r/cscareerquestions") == (
        SourceType.COMMUNITY,
        AuthorityLevel.TIER_4_COMMUNITY,
    )
    assert classify_source_url("https://random-unknown-blog.xyz/post") == (
        SourceType.UNKNOWN,
        AuthorityLevel.TIER_5_UNKNOWN,
    )


def test_verification_mode_labels_prevent_misleading_reports() -> None:
    from app.schemas.enums import VerificationMode

    # Unconfigured -> unavailable
    rep_unconf = verify_announcement(
        "Company: Quiet Startup Labs\nRole: ML Intern",
        search_provider=UnconfiguredSearchProvider(),
    )
    assert rep_unconf["verification_mode"] == VerificationMode.UNAVAILABLE.value
    assert rep_unconf["is_simulated"] is False
    assert "DISCOVERY UNAVAILABLE" in rep_unconf["simulation_notice"]

    # Fixture -> fixture + is_simulated=True
    rep_fix = verify_announcement(
        "Company: Example Technologies\nRole: AI Internship",
        search_provider=FixtureSearchProvider([]),
    )
    assert rep_fix["verification_mode"] == VerificationMode.FIXTURE.value
    assert rep_fix["is_simulated"] is True
    assert rep_fix["simulation_notice"] is not None

    # Explicit offline_simulation -> clearly flagged
    rep_sim = verify_announcement(
        "Company: Example Technologies\nRole: AI Internship",
        search_provider=FixtureSearchProvider([]),
        verification_mode_override=VerificationMode.OFFLINE_SIMULATION,
    )
    assert rep_sim["verification_mode"] == VerificationMode.OFFLINE_SIMULATION.value
    assert rep_sim["is_simulated"] is True
    assert "SIMULATION ONLY" in rep_sim["simulation_notice"]

    # Clean Brave response -> live + is_simulated=False + no notice
    brave_ok = BraveSearchProvider(FAKE_SECRET, transport=_mock_brave_transport({"web": {"results": []}}))
    rep_live = verify_announcement(
        "Company: Quiet Startup Labs\nRole: ML Intern",
        search_provider=brave_ok,
        max_queries=1,
    )
    assert rep_live["verification_mode"] == VerificationMode.LIVE.value
    assert rep_live["is_simulated"] is False
    assert rep_live["simulation_notice"] is None

    # Failed Brave call -> unavailable (all queries failed)
    brave_fail = BraveSearchProvider(FAKE_SECRET, transport=_mock_brave_transport({}, status_code=500))
    rep_fail = verify_announcement(
        "Company: Quiet Startup Labs\nRole: ML Intern",
        search_provider=brave_fail,
        max_queries=1,
    )
    assert rep_fail["verification_mode"] == VerificationMode.UNAVAILABLE.value


def test_syndicated_press_releases_collapse_to_one_independent_group() -> None:
    from app.services.matching.matcher import match_claim_against_candidates
    from app.services.verification.verifier import verify_claim

    press_release = (
        "Organization: Example Technologies announces AI Internship 2027 "
        "with monthly stipend INR 20,000 and free application for students."
    )
    claims = extract_claims("Company: Example Technologies\nStipend: INR 20,000/month")
    candidates = [
        EvidenceCandidate(
            url=f"https://repost-{i}.example.net/press-release",
            title=f"Repost {i}",
            snippet=press_release,
            content_text=press_release,
            source_type=SourceType.NEWS,
            authority_level=AuthorityLevel.TIER_3_REPUTABLE,
        )
        for i in range(3)
    ]
    ranked = rank_and_deduplicate_candidates(candidates, claims=claims)
    assert len(ranked) == 3
    assert sum(1 for c in ranked if c.is_syndicated_duplicate) == 2
    assert len({c.syndication_group for c in ranked}) == 1

    stipend_claim = next(c for c in claims if c.claim_type.value == "stipend")
    cits = match_claim_against_candidates(stipend_claim, ranked)
    ev = verify_claim(stipend_claim, cits)
    assert "1 independent authoritative group(s)" in ev.explanation
    assert "2 syndicated duplicate(s) excluded" in ev.explanation


def test_unknown_date_not_fresh_and_https_not_legitimacy() -> None:
    claims = extract_claims("Company: Example Technologies\nRole: AI Internship")
    c_https = EvidenceCandidate(
        url="https://unknown-site.xyz/post",
        title="AI Internship Example Technologies",
        snippet="Details",
        content_text="Details",
        source_type=SourceType.UNKNOWN,
        authority_level=AuthorityLevel.TIER_5_UNKNOWN,
        published_at=None,
    )
    c_http = EvidenceCandidate(
        url="http://unknown-site.xyz/post",
        title="AI Internship Example Technologies",
        snippet="Details",
        content_text="Details",
        source_type=SourceType.UNKNOWN,
        authority_level=AuthorityLevel.TIER_5_UNKNOWN,
        published_at=None,
    )
    r_https = rank_and_deduplicate_candidates([c_https], claims=claims)[0]
    r_http = rank_and_deduplicate_candidates([c_http], claims=claims)[0]
    assert r_https.is_fresh is None
    assert r_https.is_stale is False
    assert r_https.rank_score == r_http.rank_score


def test_claim_specific_authority_and_traceable_score_breakdown() -> None:
    from app.services.matching.matcher import match_claim_against_candidates
    from app.services.verification.verifier import verify_claim

    claims = extract_claims(SAMPLE_POSTER_TEXT)
    official = EvidenceCandidate(
        url="https://example.org/ai-2027",
        title="AI Internship 2027 — Example Technologies",
        snippet="Official announcement.",
        content_text="Organization: Example Technologies\nMonthly stipend: INR 30,000",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    org_claim = next(c for c in claims if c.claim_type.value == "organization")
    stipend_claim = next(c for c in claims if c.claim_type.value == "stipend")
    ev_org = verify_claim(org_claim, match_claim_against_candidates(org_claim, [official]))
    ev_stip = verify_claim(stipend_claim, match_claim_against_candidates(stipend_claim, [official]))
    assert ev_org.confidence > ev_stip.confidence

    report = verify_announcement(
        SAMPLE_POSTER_TEXT,
        search_provider=FixtureSearchProvider([("Example Technologies", [official])]),
    )
    breakdown_sum = sum(item["weight"] for item in report["score_breakdown"])
    assert report["risk_score"] == min(100, breakdown_sum)


def test_verification_completeness_separated_from_confidence_and_risk() -> None:
    # Official confirms organization only; stipend/fee/deadline remain unverified.
    official = EvidenceCandidate(
        url="https://example.org/about",
        title="Example Technologies",
        snippet="Official company site.",
        content_text="Organization: Example Technologies",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
    )
    report = verify_announcement(
        "Company: Example Technologies\nRole: Research Intern\nStipend: INR 25,000/month\nDeadline: 31 January 2027",
        search_provider=FixtureSearchProvider([("Example Technologies", [official])]),
    )
    assert "evidence_confidence" in report
    assert "risk_score" in report
    assert "verification_completeness" in report
    cb = report["completeness_breakdown"]
    assert 0.0 < report["verification_completeness"] < 1.0
    assert cb["resolved_material_claims"] < cb["total_material_claims"]
    assert "stipend" in cb["unresolved_material_claims"]
    assert report["verification_summary"]["verification_completeness"] == report["verification_completeness"]


def test_official_source_reserved_fetch_slots_not_displaced_by_aggregators() -> None:
    fetched_urls: list[str] = []

    # 5 aggregators with rich claim text + 1 official announcement + 1 independent warning
    aggregators = [
        EvidenceCandidate(
            url=f"https://aggregator-{i}.example.net/microsoft-intern",
            title=f"Microsoft Software Engineering Internship Copy {i}",
            snippet="Organization: Microsoft Program: Software Engineering Internship Stipend: INR 50,000",
            content_text="Organization: Microsoft\nProgram: Software Engineering Internship\nStipend: INR 50,000",
            source_type=SourceType.NEWS,
            authority_level=AuthorityLevel.TIER_3_REPUTABLE,
            query_category="opportunity_title",
        )
        for i in range(5)
    ]
    official = EvidenceCandidate(
        url="https://careers.microsoft.com/students/internships",
        title="Microsoft Careers",
        snippet="Official Microsoft student internships.",
        content_text="Official Microsoft student internships.",
        source_type=SourceType.OFFICIAL,
        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
        query_category="official_announcement",
    )
    provider = FixtureSearchProvider([("Microsoft", [*aggregators, official])])

    def handler(req: httpx.Request) -> httpx.Response:
        fetched_urls.append(str(req.url))
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html><body><p>Organization: Microsoft internship program.</p></body></html>",
        )

    fetcher = SafeURLFetcher(resolver=_public_resolver, transport=httpx.MockTransport(handler))
    result = discover_evidence(
        claims=extract_claims("Organization: Microsoft\nProgram: Software Engineering Internship"),
        raw_text="",
        provider=provider,
        registry=build_default_registry(),
        fetcher=fetcher,
        fetch_pages=True,
        max_queries=1,
        max_results_per_query=10,
        max_pages_to_fetch=2,
    )
    assert "https://careers.microsoft.com/students/internships" in fetched_urls
    assert any("aggregator-" in u for u in fetched_urls)
    assert result.status.official_sources_count >= 1
    assert result.status.independent_sources_count >= 1


def test_runner_passes_registry_and_claimed_org_to_provider_factory(
    test_db_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models.job import ProcessingJob
    from app.models.submission import Submission
    from app.workers import runner as runner_mod

    captured: dict[str, object] = {}

    def fake_factory(_settings, *, registry=None, claimed_org=None, transport=None):
        captured["registry"] = registry
        captured["claimed_org"] = claimed_org
        return UnconfiguredSearchProvider()

    monkeypatch.setattr(runner_mod, "build_search_provider_from_settings", fake_factory)

    db = test_db_factory()
    try:
        sub = Submission(
            input_type="text",
            original_text="Organization: Microsoft\nProgram: Explore Internship\nApplication: https://careers.microsoft.com",
            content_hash="c" * 64,
        )
        db.add(sub)
        db.flush()
        job = ProcessingJob(submission_id=sub.id)
        db.add(job)
        db.commit()
        sub_id, job_id = sub.id, job.id
    finally:
        db.close()

    runner_mod.execute_verification_job(sub_id, job_id, session_factory=test_db_factory)
    assert captured["registry"] is not None
    assert captured["claimed_org"] == "Microsoft"
