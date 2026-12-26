"""Offline unit tests for TavilySearchProvider reusing SearchProvider contract."""

import json

import httpx
from pydantic import SecretStr
import pytest

from app.config import Settings
from app.services.discovery.brave import build_search_provider_from_settings
from app.services.discovery.providers import SearchProviderError, UnconfiguredSearchProvider
from app.services.discovery.tavily import TavilySearchProvider
from app.services.pipeline import verify_announcement
from app.services.source_registry.registry import build_default_registry

FAKE_TAVILY_SECRET = "tvly-FAKE_TEST_SECRET_DO_NOT_LEAK_123456"


def _mock_tavily_transport(payload: dict | None = None, status_code: int = 200, exc: Exception | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert FAKE_TAVILY_SECRET not in str(request.url)
        assert FAKE_TAVILY_SECRET not in request.content.decode("utf-8", errors="ignore")
        assert request.headers.get("Authorization") == f"Bearer {FAKE_TAVILY_SECRET}"
        if exc is not None:
            raise exc
        return httpx.Response(status_code, json=payload if payload is not None else {})

    return httpx.MockTransport(handler)


def test_tavily_valid_results_and_redaction() -> None:
    payload = {
        "results": [
            {
                "url": "https://careers.microsoft.com/students/us/en/internship",
                "title": "Microsoft Internship Opportunities",
                "content": "Organization: Microsoft official internship program.",
                "published_date": "2026-12-01T00:00:00Z",
            },
            {
                "url": "https://careers.microsoft.com/students/us/en/internship?utm_source=dup",
                "title": "Duplicate",
                "content": "Duplicate",
            },
        ]
    }
    provider = TavilySearchProvider(
        FAKE_TAVILY_SECRET,
        transport=_mock_tavily_transport(payload),
        registry=build_default_registry(),
        claimed_org="Microsoft",
    )
    assert FAKE_TAVILY_SECRET not in repr(provider)

    hits = provider.search("Microsoft internship")
    assert len(hits) == 1
    assert hits[0].provider_name == "tavily"
    assert hits[0].authority_level.value == "tier_1_official"
    assert hits[0].published_at is not None


@pytest.mark.parametrize(
    ("status_code", "exc", "expected_code"),
    [
        (429, None, "RATE_LIMITED"),
        (401, None, "AUTH_ERROR"),
        (500, None, "API_ERROR"),
        (200, httpx.ReadTimeout("timeout"), "TIMEOUT"),
        (200, httpx.ConnectError(f"err {FAKE_TAVILY_SECRET}"), "NETWORK_ERROR"),
    ],
)
def test_tavily_errors_never_fabricate_or_leak(
    status_code: int,
    exc: Exception | None,
    expected_code: str,
) -> None:
    provider = TavilySearchProvider(
        FAKE_TAVILY_SECRET,
        transport=_mock_tavily_transport({}, status_code=status_code, exc=exc),
    )
    with pytest.raises(SearchProviderError) as err:
        provider.search("Microsoft")
    assert err.value.code == expected_code
    assert FAKE_TAVILY_SECRET not in err.value.message

    report = verify_announcement(
        "Company: Quiet Startup Labs\nRole: Research Intern",
        search_provider=provider,
        max_queries=1,
    )
    assert report["verdict"] == "insufficient_evidence"
    assert report["verification_mode"] == "unavailable"
    assert FAKE_TAVILY_SECRET not in json.dumps(report)


def test_tavily_settings_factory() -> None:
    s_missing = Settings(SEARCH_PROVIDER="tavily", TAVILY_API_KEY=None)
    assert isinstance(build_search_provider_from_settings(s_missing), UnconfiguredSearchProvider)

    s_set = Settings(SEARCH_PROVIDER="tavily", TAVILY_API_KEY=SecretStr(FAKE_TAVILY_SECRET))
    assert FAKE_TAVILY_SECRET not in repr(s_set)
    provider = build_search_provider_from_settings(s_set)
    assert isinstance(provider, TavilySearchProvider)
    assert FAKE_TAVILY_SECRET not in repr(provider)
