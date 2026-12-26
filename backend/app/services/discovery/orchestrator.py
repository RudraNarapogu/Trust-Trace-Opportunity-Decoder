"""Safe evidence discovery orchestrator tying queries, provider, SafeURLFetcher, and ranker."""

from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import logging

from app.core.security import SSRFValidationError
from app.schemas.enums import AuthorityLevel, ClaimType, VerificationMode
from app.services.discovery.brave import classify_source_url
from app.services.discovery.providers import (
    DiscoveryStatus,
    EvidenceCandidate,
    SearchProvider,
    SearchProviderError,
)
from app.services.discovery.queries import build_targeted_queries
from app.services.discovery.ranker import rank_and_deduplicate_candidates
from app.services.extraction.claims import ExtractedClaim, claims_by_type
from app.services.extraction.html import extract_html_content
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.source_registry.registry import SourceRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    candidates: tuple[EvidenceCandidate, ...]
    status: DiscoveryStatus


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _determine_verification_mode(
    *,
    provider_name: str,
    mode_override: VerificationMode | None,
    queries_executed: int,
    queries_succeeded: int,
    errors: list[dict[str, object]],
    fetch_failures: list[dict[str, str]],
) -> VerificationMode:
    if mode_override is not None:
        return mode_override
    lower_name = provider_name.lower()
    if lower_name == "unconfigured":
        return VerificationMode.UNAVAILABLE
    if lower_name.startswith("fixture"):
        return VerificationMode.FIXTURE
    if queries_executed > 0 and queries_succeeded == 0 and errors:
        return VerificationMode.UNAVAILABLE
    if errors or fetch_failures:
        return VerificationMode.PARTIAL
    return VerificationMode.LIVE


def discover_evidence(
    *,
    claims: list[ExtractedClaim],
    raw_text: str,
    provider: SearchProvider,
    registry: SourceRegistry | None = None,
    fetcher: SafeURLFetcher | None = None,
    fetch_pages: bool = False,
    max_queries: int = 5,
    max_results_per_query: int = 5,
    max_pages_to_fetch: int = 4,
    reference_time: datetime | None = None,
    stale_after_days: int = 365,
    verification_mode_override: VerificationMode | None = None,
) -> DiscoveryResult:
    """Run targeted queries, safely fetch top discovered pages, capture provenance, and rank."""
    provider_name = str(getattr(provider, "provider_name", type(provider).__name__))
    best_claims = claims_by_type(claims)
    claimed_org = best_claims[ClaimType.ORGANIZATION].claim_value if ClaimType.ORGANIZATION in best_claims else None
    submitted_app_url = (
        best_claims[ClaimType.APPLICATION_URL].claim_value
        if ClaimType.APPLICATION_URL in best_claims
        else None
    )

    queries = build_targeted_queries(
        claims,
        fallback_text=raw_text,
        registry=registry,
        max_queries=max_queries,
    )

    raw_candidates: list[EvidenceCandidate] = []
    queries_executed: list[str] = []
    query_categories: list[str] = []
    queries_succeeded = 0
    errors: list[dict[str, object]] = []

    for q in queries:
        queries_executed.append(q.text)
        query_categories.append(q.category)
        try:
            hits = provider.search(q.text, max_results=max_results_per_query)
            queries_succeeded += 1
        except SearchProviderError as exc:
            logger.warning(
                "Discovery query failed [provider=%s code=%s retryable=%s]",
                exc.provider,
                exc.code,
                exc.retryable,
            )
            errors.append(
                {
                    "code": exc.code,
                    "message": exc.message,
                    "category": q.category,
                    "retryable": exc.retryable,
                }
            )
            continue
        except Exception as exc:
            logger.exception("Unexpected discovery error [provider=%s]", provider_name, exc_info=exc)
            errors.append(
                {
                    "code": "PROVIDER_ERROR",
                    "message": f"Unexpected discovery failure ({type(exc).__name__}).",
                    "category": q.category,
                    "retryable": False,
                }
            )
            continue

        for hit in hits:
            enriched = replace(
                hit,
                query_used=hit.query_used or q.text,
                query_category=hit.query_category or q.category,
                content_hash=hit.content_hash or _sha256(hit.content_text or hit.snippet or hit.title),
            )
            raw_candidates.append(enriched)

    # First-pass dedup & rank so safe page fetching prioritizes the strongest sources.
    preliminary = rank_and_deduplicate_candidates(
        raw_candidates,
        claims=claims,
        submitted_app_url=submitted_app_url,
        reference_time=reference_time,
        stale_after_days=stale_after_days,
    )

    fetch_failures: list[dict[str, str]] = []
    pages_fetched = 0
    final_pool: list[EvidenceCandidate] = []

    if fetch_pages and fetcher is not None:
        # Allocate fetch budget with reserved slots so official sources are not
        # displaced by aggregators, while independent sources stay represented.
        official_pool = [
            c
            for c in preliminary
            if c.authority_level == AuthorityLevel.TIER_1_OFFICIAL
            or c.query_category == "official_announcement"
        ]
        independent_pool = [c for c in preliminary if c not in official_pool]

        selected_to_fetch: list[EvidenceCandidate] = []
        selected_urls: set[str] = set()

        def _take(pool: list[EvidenceCandidate], limit: int) -> None:
            for item in pool:
                if len(selected_to_fetch) >= max_pages_to_fetch or limit <= 0:
                    return
                if item.canonical_url in selected_urls:
                    continue
                selected_urls.add(item.canonical_url)
                selected_to_fetch.append(item)
                limit -= 1

        if max_pages_to_fetch >= 2:
            official_quota = max(1, max_pages_to_fetch // 2)
            _take(official_pool, official_quota)
            _take(independent_pool, 1)
        elif max_pages_to_fetch == 1:
            _take(official_pool, 1)

        # Fill any remaining slots in global rank order
        _take(preliminary, max_pages_to_fetch - len(selected_to_fetch))

        fetched_urls: set[str] = {c.canonical_url for c in selected_to_fetch}
        for cand in preliminary:
            if cand.canonical_url not in fetched_urls:
                final_pool.append(cand)
                continue
            try:
                page = fetcher.fetch(cand.url)
            except SSRFValidationError as exc:
                fetch_failures.append({"url": cand.url, "code": exc.code, "reason": exc.message})
                final_pool.append(cand)
                continue
            except Exception as exc:
                fetch_failures.append(
                    {"url": cand.url, "code": "FETCH_ERROR", "reason": type(exc).__name__}
                )
                final_pool.append(cand)
                continue

            pages_fetched += 1
            if not page.is_success:
                fetch_failures.append(
                    {
                        "url": cand.url,
                        "code": "FETCH_HTTP_ERROR",
                        "reason": f"HTTP {page.http_status}",
                    }
                )
                final_pool.append(
                    replace(
                        cand,
                        final_url=page.final_url,
                        http_status=page.http_status,
                        redirect_chain=page.redirect_chain,
                        https_downgraded=page.https_downgraded,
                        fetched_via_safe_layer=True,
                    )
                )
                continue

            extracted = extract_html_content(
                page.body_bytes,
                base_url=page.final_url,
                charset=page.charset,
            )
            body_text = extracted.text or cand.snippet
            page_hash = _sha256(body_text)

            # Re-classify authority using the FINAL URL (protects against deceptive redirects!).
            final_type, final_auth = classify_source_url(
                page.final_url,
                registry=registry,
                claimed_org=claimed_org,
            )
            final_pool.append(
                replace(
                    cand,
                    title=extracted.title or cand.title,
                    content_text=body_text,
                    source_type=final_type,
                    authority_level=final_auth,
                    final_url=page.final_url,
                    http_status=page.http_status,
                    redirect_chain=page.redirect_chain,
                    content_hash=page_hash,
                    fetched_via_safe_layer=True,
                    https_downgraded=page.https_downgraded,
                )
            )
    else:
        final_pool = preliminary

    ranked = rank_and_deduplicate_candidates(
        final_pool,
        claims=claims,
        submitted_app_url=submitted_app_url,
        reference_time=reference_time,
        stale_after_days=stale_after_days,
    )

    successful_fetches = sum(
        1 for c in ranked if c.fetched_via_safe_layer and c.http_status is not None and 200 <= c.http_status < 300
    )
    official_domains = {
        c.domain for c in ranked if c.authority_level == AuthorityLevel.TIER_1_OFFICIAL and c.domain
    }
    independent_groups = {
        c.syndication_group or c.domain
        for c in ranked
        if c.authority_level != AuthorityLevel.TIER_1_OFFICIAL and not c.is_syndicated_duplicate
    }
    syndicated_dups = sum(1 for c in ranked if c.is_syndicated_duplicate)
    mode = _determine_verification_mode(
        provider_name=provider_name,
        mode_override=verification_mode_override,
        queries_executed=len(queries_executed),
        queries_succeeded=queries_succeeded,
        errors=errors,
        fetch_failures=fetch_failures,
    )

    status = DiscoveryStatus(
        provider=provider_name,
        verification_mode=mode,
        queries_executed=tuple(queries_executed),
        query_categories=tuple(query_categories),
        queries_succeeded=queries_succeeded,
        errors=tuple(errors),
        total_candidates_raw=len(raw_candidates),
        total_candidates_unique=len(ranked),
        total_pages_fetched=pages_fetched,
        successful_fetches_count=successful_fetches,
        official_sources_count=len(official_domains),
        independent_sources_count=len(independent_groups),
        syndicated_duplicates_count=syndicated_dups,
        fetch_failures=tuple(fetch_failures),
    )
    return DiscoveryResult(candidates=tuple(ranked), status=status)
