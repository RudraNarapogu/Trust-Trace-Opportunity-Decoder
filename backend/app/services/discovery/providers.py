"""SearchProvider protocol, provenance dataclasses, errors, and offline providers."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol
from urllib.parse import urlsplit

from app.schemas.enums import AuthorityLevel, SourceType, VerificationMode
from app.services.normalization.text import canonicalize_url, extract_registrable_domain_hint


class SearchProviderError(RuntimeError):
    """Structured discovery provider error (never includes API credentials)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        provider: str = "unknown",
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider = provider
        self.retryable = retryable
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class EvidenceCandidate:
    """A candidate independent source returned by a discovery provider with full provenance."""

    url: str
    title: str
    snippet: str
    content_text: str
    source_type: SourceType = SourceType.UNKNOWN
    authority_level: AuthorityLevel = AuthorityLevel.TIER_5_UNKNOWN
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    final_url: str | None = None
    http_status: int | None = None
    redirect_chain: tuple[str, ...] = ()
    content_hash: str | None = None
    published_at: datetime | None = None
    provider_name: str = "fixture"
    query_used: str | None = None
    query_category: str | None = None
    fetched_via_safe_layer: bool = False
    https_downgraded: bool = False
    rank_score: float = 0.0
    is_stale: bool = False
    is_fresh: bool | None = None  # None == publication date unknown (never assume fresh)
    syndication_group: str | None = None
    is_syndicated_duplicate: bool = False

    @property
    def effective_url(self) -> str:
        return self.final_url or self.url

    @property
    def canonical_url(self) -> str:
        return canonicalize_url(self.effective_url)

    @property
    def domain(self) -> str:
        return extract_registrable_domain_hint(urlsplit(self.effective_url).hostname or "")


@dataclass(frozen=True, slots=True)
class DiscoveryStatus:
    """Operational trace of an evidence discovery pass (zero secrets)."""

    provider: str
    verification_mode: VerificationMode = VerificationMode.UNAVAILABLE
    queries_executed: tuple[str, ...] = ()
    query_categories: tuple[str, ...] = ()
    queries_succeeded: int = 0
    errors: tuple[dict[str, object], ...] = ()
    total_candidates_raw: int = 0
    total_candidates_unique: int = 0
    total_pages_fetched: int = 0
    successful_fetches_count: int = 0
    official_sources_count: int = 0
    independent_sources_count: int = 0
    syndicated_duplicates_count: int = 0
    fetch_failures: tuple[dict[str, str], ...] = ()

    @property
    def has_provider_failure(self) -> bool:
        return len(self.errors) > 0

    @property
    def no_results_found(self) -> bool:
        return self.total_candidates_unique == 0 and not self.has_provider_failure

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "verification_mode": self.verification_mode.value,
            "queries_executed": list(self.queries_executed),
            "query_categories": list(self.query_categories),
            "queries_succeeded": self.queries_succeeded,
            "errors": list(self.errors),
            "total_candidates_raw": self.total_candidates_raw,
            "total_candidates_unique": self.total_candidates_unique,
            "total_pages_fetched": self.total_pages_fetched,
            "successful_fetches_count": self.successful_fetches_count,
            "official_sources_count": self.official_sources_count,
            "independent_sources_count": self.independent_sources_count,
            "syndicated_duplicates_count": self.syndicated_duplicates_count,
            "fetch_failures": list(self.fetch_failures),
            "has_provider_failure": self.has_provider_failure,
            "no_results_found": self.no_results_found,
        }


class SearchProvider(Protocol):
    """Swappable search interface so TrustTrace never couples to one search vendor."""

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]: ...


class FixtureSearchProvider:
    """Deterministic offline provider for automated tests and evaluation benchmarks."""

    provider_name: str = "fixture"

    def __init__(
        self,
        candidates_by_keyword: list[tuple[str, list[EvidenceCandidate]]] | None = None,
    ) -> None:
        self._entries = list(candidates_by_keyword or [])

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]:
        q = query.lower()
        results: list[EvidenceCandidate] = []
        seen: set[str] = set()
        for keyword, candidates in self._entries:
            if keyword.lower() in q:
                for cand in candidates:
                    canon = cand.canonical_url
                    if canon not in seen:
                        seen.add(canon)
                        results.append(cand)
                        if len(results) >= max_results:
                            return results
        return results


class UnconfiguredSearchProvider:
    """Safe default when no external search API key is configured (returns empty list)."""

    provider_name: str = "unconfigured"

    def search(self, query: str, *, max_results: int = 5) -> list[EvidenceCandidate]:
        return []
