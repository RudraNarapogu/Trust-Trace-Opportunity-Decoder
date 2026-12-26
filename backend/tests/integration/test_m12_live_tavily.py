"""Separately marked live Tavily integration test.

Run explicitly when TAVILY_API_KEY is configured in backend/.env or shell env:
  pytest tests/integration/test_m12_live_tavily.py -m live -v
"""

import json

import pytest

from app.config import settings
from app.services.discovery.tavily import TavilySearchProvider
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.pipeline import verify_announcement
from app.services.source_registry.registry import build_default_registry

pytestmark = pytest.mark.live


def test_live_tavily_discovery_returns_traceable_evidence() -> None:
    secret = settings.TAVILY_API_KEY
    api_key = secret.get_secret_value().strip() if secret is not None else ""
    if not api_key:
        pytest.skip("TAVILY_API_KEY is not configured.")

    registry = build_default_registry()
    provider = TavilySearchProvider(
        api_key,
        timeout_seconds=settings.TAVILY_SEARCH_TIMEOUT_SECONDS,
        registry=registry,
        claimed_org="Microsoft",
    )
    report = verify_announcement(
        "Organization: Microsoft\nProgram: Internship\nApplication: https://careers.microsoft.com",
        search_provider=provider,
        fetcher=SafeURLFetcher(timeout_seconds=8.0, max_redirects=5),
        fetch_discovered_pages=True,
        max_queries=3,
        max_results_per_query=3,
        max_pages_to_fetch=3,
        registry=registry,
    )

    assert api_key not in json.dumps(report)
    assert report["verification_mode"] in {"live", "partial"}
    assert report["is_simulated"] is False
    assert report["discovery"]["total_candidates_unique"] >= 1
    assert report["discovery"]["official_sources_count"] >= 1
