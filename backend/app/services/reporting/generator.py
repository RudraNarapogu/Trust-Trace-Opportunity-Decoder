"""Builds structured, citation-backed verification report dictionaries."""

from datetime import datetime, timezone

from app.schemas.enums import (
    AuthorityLevel,
    ClaimType,
    EvidenceRelation,
    TruthStatus,
    VerificationMode,
)
from app.services.discovery.providers import DiscoveryStatus
from app.services.domain_intel.analyzer import DomainObservationResult
from app.services.risk.scorer import RiskAssessment
from app.services.verification.verifier import EvaluatedClaim

ENGINE_VERSION = "0.4.3-p0"

_MATERIAL_CLAIM_TYPES: frozenset[ClaimType] = frozenset(
    {
        ClaimType.ORGANIZATION,
        ClaimType.ROLE,
        ClaimType.OPPORTUNITY_TYPE,
        ClaimType.STIPEND,
        ClaimType.REGISTRATION_FEE,
        ClaimType.DURATION,
        ClaimType.DEADLINE,
        ClaimType.APPLICATION_URL,
    }
)

_SIMULATION_NOTICES: dict[VerificationMode, str | None] = {
    VerificationMode.LIVE: None,
    VerificationMode.FIXTURE: (
        "Generated using deterministic test fixtures (not live web verification)."
    ),
    VerificationMode.OFFLINE_SIMULATION: (
        "SIMULATION ONLY: No live web search was executed. Do not treat this report "
        "as independently verified real-world evidence."
    ),
    VerificationMode.PARTIAL: (
        "PARTIAL DISCOVERY: One or more live queries or page fetches failed. "
        "Review discovery.errors and discovery.fetch_failures before drawing conclusions."
    ),
    VerificationMode.UNAVAILABLE: (
        "DISCOVERY UNAVAILABLE: No usable live search provider succeeded. "
        "Lack of external evidence is NOT proof of fraud."
    ),
}


def generate_report_payload(
    *,
    raw_text: str,
    evaluated_claims: list[EvaluatedClaim],
    risk_assessment: RiskAssessment,
    domain_obs: DomainObservationResult | None = None,
    discovery_status: DiscoveryStatus | None = None,
    submission_id: str | None = None,
    version: int = 1,
    generated_at: datetime | None = None,
) -> dict[str, object]:
    """Assemble the complete explainable report contract with explicit verification_mode."""
    timestamp = (generated_at or datetime.now(timezone.utc)).isoformat()
    mode = (
        discovery_status.verification_mode
        if discovery_status is not None
        else VerificationMode.UNAVAILABLE
    )
    is_simulated = mode in {VerificationMode.FIXTURE, VerificationMode.OFFLINE_SIMULATION}

    claim_items: list[dict[str, object]] = []
    official_confirmations: list[str] = []
    independent_corroborations: list[str] = []
    contradictions: list[str] = []
    insufficient_evidence_claims: list[str] = []
    stale_evidence_count = 0
    syndicated_duplicates_count = 0
    independent_groups_seen: set[str] = set()
    material_total = 0
    material_resolved = 0
    unresolved_material_claims: list[str] = []

    for ev in evaluated_claims:
        evidence_items = []
        has_official_support = False
        has_independent_support = False
        for cit in ev.evidence:
            if cit.is_stale:
                stale_evidence_count += 1
            if cit.is_syndicated_duplicate:
                syndicated_duplicates_count += 1
            elif cit.authority_level != AuthorityLevel.TIER_1_OFFICIAL:
                independent_groups_seen.add(cit.syndication_group or cit.source_url)

            if cit.relation == EvidenceRelation.SUPPORTING:
                if cit.authority_level == AuthorityLevel.TIER_1_OFFICIAL:
                    has_official_support = True
                elif cit.authority_level in {
                    AuthorityLevel.TIER_2_AUTHORITATIVE,
                    AuthorityLevel.TIER_3_REPUTABLE,
                }:
                    has_independent_support = True

            evidence_items.append(
                {
                    "source_title": cit.source_title,
                    "source_type": cit.source_type.value,
                    "authority_level": cit.authority_level.value,
                    "url": cit.source_url,
                    "final_url": cit.final_url,
                    "http_status": cit.http_status,
                    "redirect_chain": list(cit.redirect_chain),
                    "excerpt": cit.excerpt,
                    "content_hash": cit.content_hash,
                    "source_content_hash": cit.source_content_hash,
                    "relation": cit.relation.value,
                    "relevance_score": cit.relevance_score,
                    "rank_score": cit.rank_score,
                    "is_stale": cit.is_stale,
                    "is_fresh": cit.is_fresh,
                    "syndication_group": cit.syndication_group,
                    "is_syndicated_duplicate": cit.is_syndicated_duplicate,
                    "provider_name": cit.provider_name,
                    "query_category": cit.query_category,
                    "fetched_via_safe_layer": cit.fetched_via_safe_layer,
                    "published_at": cit.published_at.isoformat() if cit.published_at else None,
                    "retrieved_at": cit.retrieved_at.isoformat(),
                }
            )

        ctype = ev.claim.claim_type.value
        is_material = ev.claim.claim_type in _MATERIAL_CLAIM_TYPES
        if is_material:
            material_total += 1
            if ev.truth_status in {TruthStatus.VERIFIED, TruthStatus.CONTRADICTED}:
                material_resolved += 1
            else:
                unresolved_material_claims.append(ctype)

        if ev.truth_status == TruthStatus.CONTRADICTED:
            contradictions.append(ctype)
        elif ev.truth_status == TruthStatus.VERIFIED:
            if has_official_support:
                official_confirmations.append(ctype)
            elif has_independent_support:
                independent_corroborations.append(ctype)
        else:
            insufficient_evidence_claims.append(ctype)

        claim_items.append(
            {
                "type": ctype,
                "submitted_value": ev.claim.claim_value,
                "structured_value": ev.claim.structured_value,
                "verified_value": ev.verified_value,
                "truth_status": ev.truth_status.value,
                "temporal_status": ev.temporal_status.value,
                "confidence": ev.confidence,
                "explanation": ev.explanation,
                "evidence": evidence_items,
            }
        )

    domain_summary = (
        {
            "url": domain_obs.url,
            "hostname": domain_obs.hostname,
            "registrable_domain": domain_obs.registrable_domain,
            "matches_official_domain": domain_obs.matches_official_domain,
            "matched_official_domain": domain_obs.matched_official_domain,
            "is_subdomain_spoof": domain_obs.is_subdomain_spoof,
            "is_typosquat_candidate": domain_obs.is_typosquat_candidate,
            "is_lookalike_keyword_domain": domain_obs.is_lookalike_keyword_domain,
            "is_punycode_idn": domain_obs.is_punycode_idn,
            "is_shortener": domain_obs.is_shortener,
            "is_plain_http": domain_obs.is_plain_http,
            "https_downgraded": domain_obs.https_downgraded,
            "domain_age_days": domain_obs.domain_age_days,
            "notes": list(domain_obs.notes),
        }
        if domain_obs is not None
        else None
    )

    score_breakdown = [
        {
            "code": f.code,
            "weight": f.weight,
            "severity": f.severity,
            "reason": f.explanation,
        }
        for f in risk_assessment.risk_flags
    ]

    verification_completeness = (
        round(material_resolved / material_total, 2) if material_total else 0.0
    )
    completeness_breakdown = {
        "resolved_material_claims": material_resolved,
        "total_material_claims": material_total,
        "unresolved_material_claims": unresolved_material_claims,
    }

    verification_summary = {
        "official_confirmations": official_confirmations,
        "independent_corroborations": independent_corroborations,
        "contradictions": contradictions,
        "suspicious_signals": [f.code for f in risk_assessment.risk_flags if f.weight > 0],
        "insufficient_evidence_claims": insufficient_evidence_claims,
        "verification_completeness": verification_completeness,
        "independent_group_count": len(independent_groups_seen),
        "syndicated_duplicate_count": syndicated_duplicates_count,
        "stale_evidence_count": stale_evidence_count,
    }

    return {
        "submission_id": submission_id,
        "version": version,
        "engine_version": ENGINE_VERSION,
        "verification_mode": mode.value,
        "is_simulated": is_simulated,
        "simulation_notice": _SIMULATION_NOTICES[mode],
        "verdict": risk_assessment.verdict.value,
        "risk_score": risk_assessment.risk_score,
        "score_breakdown": score_breakdown,
        "evidence_confidence": risk_assessment.evidence_confidence,
        "verification_completeness": verification_completeness,
        "completeness_breakdown": completeness_breakdown,
        "temporal_status": risk_assessment.temporal_status.value,
        "verification_summary": verification_summary,
        "discovery": discovery_status.to_dict() if discovery_status is not None else None,
        "claims": claim_items,
        "domain_observation": domain_summary,
        "risk_flags": [flag.to_dict() for flag in risk_assessment.risk_flags],
        "risk_indicators": [f"{f.explanation} ({f.code})" for f in risk_assessment.risk_flags],
        "recommendation": risk_assessment.recommendation,
        "generated_at": timestamp,
    }
