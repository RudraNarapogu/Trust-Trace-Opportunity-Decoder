"""Tavily Search API provider adapter reusing TrustTrace's SearchProvider contract."""

from datetime import datetime, timezone

import httpx

from app.services.discovery.brave import classify_source_url
from app.services.discovery.providers import EvidenceCandidate, SearchProviderError
from app.services.source_registry.registry import SourceRegistry

TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"


def _parse_published_date(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = raw.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(cleaned)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class TavilySearchProvider:
    """Live web discovery adapter for the Tavily Search REST API.

    Security:
      - API key is transmitted via `Authorization: Bearer` header only.
      - Key is masked in `repr()` and sanitized from all error messages.
      - Search results are treated as candidate URLs only; full page retrieval
        always goes through `SafeURLFetcher` in the discovery orchestrator.
    """

    provider_name: str = "tavily"

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = TAVILY_SEARCH_ENDPOINT,
        timeout_seconds: float = 10.0,
        search_depth: str = "basic",
        transport: httpx.BaseTransport | None = None,
        registry: SourceRegistry | None = None,
        claimed_org: str | None = None,
    ) -> None:
        cleaned = (api_key or "").strip()
        if not cleaned:
            raise SearchProviderError(
                "UNCONFIGURED_API_KEY",
                "Tavily API key is not configured.",
                provider=self.provider_name,
                retryable=False,
            )
        self._api_key = cleaned
        self._endpoint = endpoint
        self._timeout = httpx.Timeout(timeout_seconds)
        self._search_depth = search_depth
        self._transport = transport
        self._registry = registry
        self._claimed_org = claimed_org

    def __repr__(self) -> str:
        return f"TavilySearchProvider(endpoint={self._endpoint!r}, api_key='***REDACTED***')"

    def _sanitize_error_text(self, text: str) -> str:
        return text.replace(self._api_key, "***REDACTED***") if self._api_key else text

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]:
        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        count = max(1, min(20, max_results))
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        body = {
            "query": cleaned_query,
            "search_depth": self._search_depth,
            "max_results": count,
            "include_answer": False,
            "include_raw_content": False,
        }

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(self._endpoint, json=body, headers=headers)
        except httpx.TimeoutException:
            raise SearchProviderError(
                "TIMEOUT",
                "Tavily Search API request timed out.",
                provider=self.provider_name,
                retryable=True,
            ) from None
        except httpx.RequestError as exc:
            raise SearchProviderError(
                "NETWORK_ERROR",
                self._sanitize_error_text(f"Tavily Search network error: {type(exc).__name__}"),
                provider=self.provider_name,
                retryable=True,
            ) from None

        code = response.status_code
        if code == 429:
            raise SearchProviderError(
                "RATE_LIMITED",
                "Tavily Search API rate limit exceeded (HTTP 429).",
                provider=self.provider_name,
                retryable=True,
                status_code=429,
            )
        if code in {401, 403}:
            raise SearchProviderError(
                "AUTH_ERROR",
                f"Tavily Search API authentication failed (HTTP {code}).",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            )
        if code < 200 or code >= 300:
            raise SearchProviderError(
                "API_ERROR",
                f"Tavily Search API returned HTTP {code}.",
                provider=self.provider_name,
                retryable=code >= 500,
                status_code=code,
            )

        try:
            payload = response.json()
        except ValueError:
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Tavily Search API returned invalid JSON.",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            ) from None

        if not isinstance(payload, dict):
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Tavily Search API payload must be a JSON object.",
                provider=self.provider_name,
                retryable=False,
                status_code=code,
            )

        raw_results = payload.get("results")
        if raw_results is None:
            return []
        if not isinstance(raw_results, list):
            raise SearchProviderError(
                "INVALID_RESPONSE",
                "Tavily Search API 'results' field is malformed.",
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
            title = " ".join(str(item.get("title") or "").split()).strip()
            snippet = " ".join(str(item.get("content") or "").split()).strip()
            source_type, authority = classify_source_url(
                url,
                registry=self._registry,
                claimed_org=self._claimed_org,
            )
            published_at = _parse_published_date(item.get("published_date"))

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
