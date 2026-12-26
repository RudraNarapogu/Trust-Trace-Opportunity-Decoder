r"""End-to-end M12 demonstration: real PNG poster -> Tesseract OCR -> discovery -> report.

Uses live Brave Search API when `SEARCH_PROVIDER=brave` and `BRAVE_SEARCH_API_KEY`
are set in environment/.env; otherwise runs clearly labelled OFFLINE simulation
using FixtureSearchProvider + httpx.MockTransport so the full pipeline runs anywhere.

Run from `backend/`:
  .\.venv\Scripts\python.exe scripts\demo_m12_poster.py
"""

from datetime import date
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

import httpx

from app.config import settings
from app.schemas.enums import AuthorityLevel, InputType, SourceType, VerificationMode
from app.services.discovery.brave import build_search_provider_from_settings
from app.services.discovery.providers import EvidenceCandidate, FixtureSearchProvider
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.ingestion.resolver import resolve_submission_content
from app.services.pipeline import verify_announcement
from app.services.source_registry.registry import build_default_registry

POSTER_PATH = BACKEND_ROOT / "tests" / "fixtures" / "m11" / "sample_opportunity.png"


def _offline_demo_setup():
    provider = FixtureSearchProvider(
        [
            (
                "Example Technologies",
                [
                    EvidenceCandidate(
                        url="https://example.org/ai-2027",
                        title="AI Internship 2027 — Example Technologies",
                        snippet="Official AI Internship 2027 announcement.",
                        content_text="Official AI Internship 2027 announcement.",
                        source_type=SourceType.OFFICIAL,
                        authority_level=AuthorityLevel.TIER_1_OFFICIAL,
                        provider_name="fixture_demo",
                    ),
                    EvidenceCandidate(
                        url="https://reddit.com/r/internships/comments/demo-warning",
                        title="Heads up about example-careers.in fee request",
                        snippet="Community report noting unofficial INR 499 fee link.",
                        content_text="Community report noting unofficial INR 499 fee link.",
                        source_type=SourceType.COMMUNITY,
                        authority_level=AuthorityLevel.TIER_4_COMMUNITY,
                        provider_name="fixture_demo",
                    ),
                ],
            )
        ]
    )

    def mock_web(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://example.org/ai-2027":
            return httpx.Response(302, headers={"Location": "/careers/ai-internship-2027"})
        if "careers/ai-internship-2027" in str(req.url):
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=(
                    b"<html><head><title>AI Internship 2027 - Example Technologies</title></head><body>"
                    b"<p>Organization: Example Technologies</p>"
                    b"<p>Program: AI Internship 2027</p>"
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
            content=b"<html><body><p>Multiple students reported example-careers.in asking for INR 499.</p></body></html>",
        )

    fetcher = SafeURLFetcher(
        resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(mock_web),
    )
    return provider, fetcher


def main() -> None:
    print("=== TRUSTTRACE M12 END-TO-END POSTER DEMONSTRATION ===\n")
    print(f"[1] Reading real poster fixture: {POSTER_PATH.name}")
    resolved = resolve_submission_content(
        input_type=InputType.IMAGE,
        file_path=POSTER_PATH.name,
        upload_dir=str(POSTER_PATH.parent),
    )
    print(f"    Extraction method : {resolved.method}")
    print("    OCR text preview  :")
    for line in resolved.text.splitlines():
        print(f"      | {line}")

    live_provider = build_search_provider_from_settings(settings)
    live_name = getattr(live_provider, "provider_name", "")
    if live_name == "tavily":
        mode_label = "LIVE (Tavily Search API)"
        mode_override = None
        provider = live_provider
        fetcher = SafeURLFetcher()
    elif live_name == "brave":
        mode_label = "LIVE (Brave Search API)"
        mode_override = None
        provider = live_provider
        fetcher = SafeURLFetcher()
    else:
        mode_label = "OFFLINE SIMULATION (TAVILY_API_KEY not set — FixtureSearchProvider + MockTransport)"
        mode_override = VerificationMode.OFFLINE_SIMULATION
        provider, fetcher = _offline_demo_setup()

    print(f"\n[2] Discovery mode    : {mode_label}")
    report = verify_announcement(
        resolved.text,
        search_provider=provider,
        fetcher=fetcher,
        fetch_discovered_pages=True,
        max_queries=5,
        max_pages_to_fetch=3,
        verification_mode_override=mode_override,
        registry=build_default_registry(),
        reference_date=date(2026, 12, 26),
        submission_id="demo-poster-001",
    )

    if report["is_simulated"]:
        print(f"\n    *** WARNING: {report['simulation_notice']} ***")

    disc = report["discovery"]
    cited_urls = sorted(
        {
            ev["final_url"] or ev["url"]
            for claim in report["claims"]
            for ev in claim["evidence"]
        }
    )
    print(f"\n[3] Verification mode : {report['verification_mode']} (is_simulated={report['is_simulated']})")
    print(f"    Verdict           : {report['verdict']}")
    print(f"    Risk score        : {report['risk_score']} / 100")
    print(f"    Evidence conf.    : {report['evidence_confidence']}")
    print("\n[4] M12 Discovery Audit Metrics:")
    print(f"    Queries executed              : {len(disc['queries_executed'])}")
    print(f"    Results returned (raw)        : {disc['total_candidates_raw']}")
    print(f"    Unique sources fetched OK     : {disc['successful_fetches_count']} / {disc['total_pages_fetched']}")
    print(f"    Official sources discovered   : {disc['official_sources_count']}")
    print(f"    Independent sources discovered: {disc['independent_sources_count']}")
    print(f"    Syndicated duplicates flagged : {disc['syndicated_duplicates_count']}")
    print(f"    Fetch failures                : {len(disc['fetch_failures'])}")
    print(f"    Cited accessible source pages : {cited_urls}")
    print("\n[5] Verification summary:")
    print(json.dumps(report["verification_summary"], indent=2))
    print("\n[6] Traceable score breakdown:")
    print(json.dumps(report["score_breakdown"], indent=2))
    print("\n[7] Traceable claim citations:")
    for claim in report["claims"]:
        ev_urls = [
            f"{ev['relation']} -> {ev['final_url'] or ev['url']} (http={ev['http_status']}, hash={ev['content_hash'][:10]}...)"
            for ev in claim["evidence"]
        ]
        print(
            f"    - {claim['type']:<18} [{claim['truth_status']:<12}] "
            f"submitted={claim['submitted_value']!r} verified={claim['verified_value']!r}"
        )
        for line in ev_urls:
            print(f"        * {line}")


if __name__ == "__main__":
    main()
