"""Standalone end-to-end verification pipeline (usable with or without FastAPI/DB)."""

from datetime import date, datetime

from app.schemas.enums import ClaimType, VerificationMode
from app.services.discovery.orchestrator import discover_evidence
from app.services.discovery.providers import SearchProvider, UnconfiguredSearchProvider
from app.services.domain_intel.analyzer import DomainObservationResult, analyze_domain
from app.services.extraction.claims import claims_by_type, extract_claims
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.matching.matcher import match_claim_against_candidates
from app.services.normalization.text import normalize_text
from app.services.reporting.generator import generate_report_payload
from app.services.risk.scorer import assess_risk_and_verdict
from app.services.source_registry.registry import SourceRegistry, build_default_registry
from app.services.verification.verifier import EvaluatedClaim, verify_claim


def verify_announcement(
    raw_text: str,
    *,
    source_url: str | None = None,
    https_downgraded: bool = False,
    search_provider: SearchProvider | None = None,
    fetcher: SafeURLFetcher | None = None,
    fetch_discovered_pages: bool = False,
    max_queries: int = 5,
    max_results_per_query: int = 5,
    max_pages_to_fetch: int = 4,
    stale_after_days: int = 365,
    verification_mode_override: VerificationMode | None = None,
    registry: SourceRegistry | None = None,
    reference_date: date | None = None,
    reference_time: datetime | None = None,
    submission_id: str | None = None,
    version: int = 1,
) -> dict[str, object]:
    """Run the full M5–M12 TrustTrace verification engine on extracted text."""
    provider = search_provider or UnconfiguredSearchProvider()
    org_registry = registry or build_default_registry()

    normalized_text = normalize_text(raw_text)
    extracted_claims = extract_claims(normalized_text)
    best_claims = claims_by_type(extracted_claims)

    org_claim = best_claims.get(ClaimType.ORGANIZATION)
    app_url_claim = best_claims.get(ClaimType.APPLICATION_URL)

    claimed_org = org_claim.claim_value if org_claim else None
    domain_target = (app_url_claim.claim_value if app_url_claim else None) or source_url
    domain_obs: DomainObservationResult | None = None
    if domain_target is not None:
        domain_obs = analyze_domain(
            domain_target,
            claimed_org=claimed_org,
            registry=org_registry,
            https_downgraded=https_downgraded,
        )

    discovery_result = discover_evidence(
        claims=extracted_claims,
        raw_text=normalized_text,
        provider=provider,
        registry=org_registry,
        fetcher=fetcher,
        fetch_pages=fetch_discovered_pages,
        max_queries=max_queries,
        max_results_per_query=max_results_per_query,
        max_pages_to_fetch=max_pages_to_fetch,
        reference_time=reference_time,
        stale_after_days=stale_after_days,
        verification_mode_override=verification_mode_override,
    )
    candidates = list(discovery_result.candidates)

    evaluated: list[EvaluatedClaim] = []
    for claim in extracted_claims:
        citations = match_claim_against_candidates(claim, candidates)
        evaluated.append(
            verify_claim(claim, citations, reference_date=reference_date)
        )

    risk_assessment = assess_risk_and_verdict(
        evaluated,
        raw_text=normalized_text,
        domain_obs=domain_obs,
        claimed_org=claimed_org,
        registry=org_registry,
    )

    return generate_report_payload(
        raw_text=normalized_text,
        evaluated_claims=evaluated,
        risk_assessment=risk_assessment,
        domain_obs=domain_obs,
        discovery_status=discovery_result.status,
        submission_id=submission_id,
        version=version,
    )
