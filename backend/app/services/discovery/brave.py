"""Brave Search API provider adapter and source authority classifier."""

from datetime import datetime, timedelta, timezone
import html
import re
from urllib.parse import urlsplit

import httpx

from app.schemas.enums import AuthorityLevel, SourceType
from app.services.discovery.providers import EvidenceCandidate, SearchProvider, SearchProviderError
from app.services.normalization.text import extract_registrable_domain_hint
from app.services.source_registry.registry import SourceRegistry

BRAVE_WEB_SEARCH_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_RELATIVE_AGE_RE = re.compile(r"(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago", re.IGNORECASE)

_GOV_SUFFIXES: tuple[str, ...] = (".gov", ".gov.in", ".nic.in", ".gov.uk", ".gov.au")
_ACADEMIC_SUFFIXES: tuple[str, ...] = (".edu", ".edu.in", ".ac.in", ".res.in", ".ac.uk", ".edu.au")
_REPUTABLE_DOMAINS: frozenset[str] = frozenset(
    {
        "linkedin.com", "github.com", "reuters.com", "apnews.com", "bbc.com",
        "thehindu.com", "indianexpress.com", "livemint.com", "techcrunch.com",
        "aicte-india.org", "ncs.gov.in", "unstop.com", "internshala.com", "devpost.com",
    }
)
_COMMUNITY_DOMAINS: frozenset[str] = frozenset(
    {
        "reddit.com", "quora.com", "medium.com", "youtube.com", "x.com",
        "twitter.com", "facebook.com", "instagram.com", "t.me", "discord.com",
    }
)


def classify_source_url(
    url: str,
    *,
    registry: SourceRegistry | None = None,
    claimed_org: str | None = None,
) -> tuple[SourceType, AuthorityLevel]:
    """Classify a source URL's type and authority tier conservatively."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    reg_domain = extract_registrable_domain_hint(host)
    if not reg_domain:
        return SourceType.UNKNOWN, AuthorityLevel.TIER_5_UNKNOWN

    if registry and claimed_org:
        is_official = registry.is_official_domain(claimed_org, host)
        if is_official is True:
            return SourceType.OFFICIAL, AuthorityLevel.TIER_1_OFFICIAL

    if registry and registry.find_by_domain(host) is not None and not claimed_org:
        return SourceType.OFFICIAL, AuthorityLevel.TIER_1_OFFICIAL

    if any(host.endswith(suffix) for suffix in _GOV_SUFFIXES):
        return SourceType.GOVERNMENT, AuthorityLevel.TIER_2_AUTHORITATIVE
    if any(host.endswith(suffix) for suffix in _ACADEMIC_SUFFIXES):
        return SourceType.ACADEMIC, AuthorityLevel.TIER_2_AUTHORITATIVE
    if reg_domain in _REPUTABLE_DOMAINS:
        return SourceType.NEWS, AuthorityLevel.TIER_3_REPUTABLE
    if reg_domain in _COMMUNITY_DOMAINS:
        return SourceType.COMMUNITY, AuthorityLevel.TIER_4_COMMUNITY

    return SourceType.UNKNOWN, AuthorityLevel.TIER_5_UNKNOWN


def _clean_snippet(raw: str) -> str:
    return " ".join(html.unescape(_HTML_TAG_RE.sub(" ", raw or "")).split()).strip()


def _parse_brave_timestamp(item: dict[str, object], now: datetime) -> datetime | None:
    page_age = item.get("page_age")
    if isinstance(page_age, str) and page_age.strip():
        try:
            iso = page_age.strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(iso)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    age = item.get("age")
    if isinstance(age, str) and age.strip():
        m = _RELATIVE_AGE_RE.search(age)
        if m:
            qty = int(m.group(1))
            unit = m.group(2).lower()
            deltas = {
                "minute": timedelta(minutes=qty),
                "hour": timedelta(hours=qty),
                "day": timedelta(days=qty),
                "week": timedelta(weeks=qty),
                "month": timedelta(days=30 * qty),
                "year": timedelta(days=365 * qty),
            }
            return now - deltas[unit]
    return None


class BraveSearchProvider:
    """Live web discovery adapter for the Brave Search API.

    Security: the API key is transmitted only via `X-Subscription-Token` header
    and never included in logs, URLs, reports, database records, or `repr()`.
    """

    provider_name: str = "brave"

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = BRAVE_WEB_SEARCH_ENDPOINT,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        registry: SourceRegistry | None = None,
        claimed_org: str | None = None,
    ) -> None:
        cleaned = (api_key or "").strip()
        if not cleaned:
            raise SearchProviderError(
                "UNCONFIGURED_API_KEY",
                "Brave Search API key is not configured.",
                provider=self.provider_name,
                retryable=False,
            )
        self._api_key = cleaned
        self._endpoint = endpoint
        self._timeout = httpx.Timeout(timeout_seconds)
        self._transport = transport
        self._registry = registry
        self._claimed_org = claimed_org

    def __repr__(self) -> str:
        return f"BraveSearchProvider(endpoint={self._endpoint!r}, api_key='***REDACTED***')"

    def _sanitize_error_text(self, text: str) -> str:
        return text.replace(self._api_key, "***REDACTED***") if self._api_key else text

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]:
        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        count = max(1, min(20, max_results))
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": self._api_key,
        }
        params = {"q": cleaned_query, "count": count}

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.get(self._endpoint, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise SearchProviderError(
                "TIMEOUT",
                "Brave Search API request timed out.",
                provider=self.provider_name,
                retryable=True,
            ) from None
        except httpx.RequestError as exc:
            raise SearchProviderError(
                "NETWORK_ERROR",
                self._sanitize_error_text(f"Brave Search network error: {type(exc).__name__}"),
                provider=self.provider_name,
                retryable=True,
            ) from None

        code = response.status_code
        if code == 429:
            raise SearchProviderError(
                "RATE_LIMITED",
                "Brave Search API rate limit exceeded (HTTP 429).",
                provider=self.provider_name,
                retryable=True,
                status_code=429,
            )
        if code in {401, 403}:
            raise SearchProviderError(
                "AUTH_ERROR",
                f"Brave Search API authentication failed (HTTP {code}).",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            )
        if code < 200 or code >= 300:
            raise SearchProviderError(
                "API_ERROR",
                f"Brave Search API returned HTTP {code}.",
                provider=self.provider_name,
                retryable=code >= 500,
                status_code=code,
            )

        try:
            payload = response.json()
        except ValueError:
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Brave Search API returned invalid JSON.",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            ) from None

        if not isinstance(payload, dict):
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Brave Search API payload must be a JSON object.",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            )

        web_block = payload.get("web") or {}
        raw_results = web_block.get("results") if isinstance(web_block, dict) else None
        if raw_results is None:
            return []
        if not isinstance(raw_results, list):
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Brave Search API 'web.results' field is malformed.",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            )

        now = datetime.now(timezone.utc)
        candidates: list[EvidenceCandidate] = []
        seen_urls: set[str] = set()

        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or not url.lower().startswith(("http://", "https://")):
                continue
            title = _clean_snippet(str(item.get("title") or ""))
            snippet = _clean_snippet(str(item.get("description") or ""))
            source_type, authority = classify_source_url(
                url,
                registry=self._registry,
                claimed_org=self._claimed_org,
            )
            published_at = _parse_brave_timestamp(item, now)

            candidate = EvidenceCandidate(
                url=url,
                title=title or url,
                snippet=snippet,
                content_text=snippet,
                source_type=source_type,
                authority_level=authority,
                retrieved_at=now,
                published_at=published_at,
                provider_name=self.provider_name,
                query_used=cleaned_query,
            )
            canon = candidate.canonical_url
            if canon in seen_urls:
                continue
            seen_urls.add(canon)
            candidates.append(candidate)
            if len(candidates) >= count:
                break

        return candidates


def build_search_provider_from_settings(
    settings_obj: object,
    *,
    registry: SourceRegistry | None = None,
    claimed_org: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> SearchProvider:
    """Instantiate the configured search provider without leaking secrets."""
    from app.services.discovery.providers import UnconfiguredSearchProvider
    from app.services.discovery.tavily import TavilySearchProvider

    provider_name = str(getattr(settings_obj, "SEARCH_PROVIDER", "unconfigured")).strip().lower()
    if provider_name == "brave":
        secret = getattr(settings_obj, "BRAVE_SEARCH_API_KEY", None)
        raw_key = secret.get_secret_value() if hasattr(secret, "get_secret_value") else str(secret or "")
        if not raw_key.strip():
            return UnconfiguredSearchProvider()
        timeout_s = float(getattr(settings_obj, "BRAVE_SEARCH_TIMEOUT_SECONDS", 10.0))
        return BraveSearchProvider(
            raw_key,
            timeout_seconds=timeout_s,
            transport=transport,
            registry=registry,
            claimed_org=claimed_org,
        )
    if provider_name == "tavily":
        secret = getattr(settings_obj, "TAVILY_API_KEY", None)
        raw_key = secret.get_secret_value() if hasattr(secret, "get_secret_value") else str(secret or "")
        if not raw_key.strip():
            return UnconfiguredSearchProvider()
        timeout_s = float(getattr(settings_obj, "TAVILY_SEARCH_TIMEOUT_SECONDS", 10.0))
        return TavilySearchProvider(
            raw_key,
            timeout_seconds=timeout_s,
            transport=transport,
            registry=registry,
            claimed_org=claimed_org,
        )
    return UnconfiguredSearchProvider()
