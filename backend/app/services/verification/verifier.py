"""Evaluates individual claims strictly from linked independent evidence.

Scoring principles:
  - Source authority depends on the claim being evaluated (e.g., official sites
    are strongest for existence/deadline/URL, while stipend/fee accuracy still
    benefits from independent authoritative corroboration).
  - Syndicated duplicates (multiple sites repeating identical text) collapse to
    one independent corroboration group.
"""

from dataclasses import dataclass, field
from datetime import date

from app.schemas.enums import (
    AuthorityLevel,
    ClaimType,
    EvidenceRelation,
    TemporalStatus,
    TruthStatus,
)
from app.services.extraction.claims import ExtractedClaim
from app.services.matching.matcher import AUTHORITY_WEIGHTS, EvidenceCitation

_AUTHORITATIVE_TIERS: frozenset[AuthorityLevel] = frozenset(
    {
        AuthorityLevel.TIER_1_OFFICIAL,
        AuthorityLevel.TIER_2_AUTHORITATIVE,
        AuthorityLevel.TIER_3_REPUTABLE,
    }
)

# Claim-specific authority weights (default falls back to AUTHORITY_WEIGHTS).
CLAIM_AUTHORITY_WEIGHTS: dict[ClaimType, dict[AuthorityLevel, float]] = {
    ClaimType.STIPEND: {
        AuthorityLevel.TIER_1_OFFICIAL: 0.90,
        AuthorityLevel.TIER_2_AUTHORITATIVE: 0.85,
        AuthorityLevel.TIER_3_REPUTABLE: 0.75,
        AuthorityLevel.TIER_4_COMMUNITY: 0.40,
        AuthorityLevel.TIER_5_UNKNOWN: 0.20,
    },
    ClaimType.REGISTRATION_FEE: {
        AuthorityLevel.TIER_1_OFFICIAL: 0.90,
        AuthorityLevel.TIER_2_AUTHORITATIVE: 0.85,
        AuthorityLevel.TIER_3_REPUTABLE: 0.75,
        AuthorityLevel.TIER_4_COMMUNITY: 0.40,
        AuthorityLevel.TIER_5_UNKNOWN: 0.20,
    },
}


@dataclass(frozen=True, slots=True)
class EvaluatedClaim:
    """Verified/contradicted/unverified decision for one extracted claim."""

    claim: ExtractedClaim
    truth_status: TruthStatus
    temporal_status: TemporalStatus
    confidence: float
    verified_value: str | None
    explanation: str
    evidence: tuple[EvidenceCitation, ...] = field(default_factory=tuple)


def _authority_for_claim(claim_type: ClaimType, level: AuthorityLevel) -> float:
    profile = CLAIM_AUTHORITY_WEIGHTS.get(claim_type)
    if profile is not None:
        return profile.get(level, 0.2)
    return AUTHORITY_WEIGHTS.get(level, 0.2)


def _count_independent_groups(citations: list[EvidenceCitation]) -> tuple[int, int]:
    """Return `(distinct_independent_groups, syndicated_duplicate_count)`."""
    seen: set[str] = set()
    dups = 0
    for cit in citations:
        if cit.is_syndicated_duplicate:
            dups += 1
            continue
        group_key = cit.syndication_group or cit.source_url
        if group_key in seen:
            dups += 1
        else:
            seen.add(group_key)
    return len(seen), dups


def evaluate_temporal_status(
    claim: ExtractedClaim,
    *,
    reference_date: date | None = None,
) -> TemporalStatus:
    """Classify a deadline claim as current/expired without conflating age with fraud."""
    if claim.claim_type != ClaimType.DEADLINE:
        return TemporalStatus.UNKNOWN
    raw_iso = claim.structured_value.get("date")
    if not raw_iso:
        return TemporalStatus.UNKNOWN
    try:
        dl_date = date.fromisoformat(str(raw_iso))
    except ValueError:
        return TemporalStatus.UNKNOWN
    today = reference_date or date.today()
    return TemporalStatus.EXPIRED if dl_date < today else TemporalStatus.CURRENT


def verify_claim(
    claim: ExtractedClaim,
    citations: list[EvidenceCitation],
    *,
    reference_date: date | None = None,
) -> EvaluatedClaim:
    """Determine truth_status strictly from matched evidence citations.

    Guardrail: never return `verified` or `contradicted` without at least one
    supporting or contradicting citation from a sufficiently authoritative source.
    """
    temporal = evaluate_temporal_status(claim, reference_date=reference_date)

    contradicting = [c for c in citations if c.relation == EvidenceRelation.CONTRADICTING]
    supporting = [c for c in citations if c.relation == EvidenceRelation.SUPPORTING]

    auth_contra = [c for c in contradicting if c.authority_level in _AUTHORITATIVE_TIERS]
    auth_support = [c for c in supporting if c.authority_level in _AUTHORITATIVE_TIERS]

    if auth_contra:
        top = max(auth_contra, key=lambda c: _authority_for_claim(claim.claim_type, c.authority_level))
        weight = _authority_for_claim(claim.claim_type, top.authority_level)
        ind_groups, synd_dups = _count_independent_groups(auth_contra)
        conf = round(min(0.98, 0.55 + 0.4 * weight), 2)
        dup_note = f" ({synd_dups} syndicated duplicate(s) collapsed)" if synd_dups else ""
        return EvaluatedClaim(
            claim=claim,
            truth_status=TruthStatus.CONTRADICTED,
            temporal_status=temporal,
            confidence=conf,
            verified_value=top.extracted_value,
            explanation=(
                f"Authoritative source ({top.source_title}) conflicts with submitted value "
                f"'{claim.claim_value}' (source reports '{top.extracted_value or top.excerpt}'); "
                f"{ind_groups} independent group(s){dup_note}."
            ),
            evidence=tuple(citations),
        )

    if auth_support:
        top = max(auth_support, key=lambda c: _authority_for_claim(claim.claim_type, c.authority_level))
        weight = _authority_for_claim(claim.claim_type, top.authority_level)
        ind_groups, synd_dups = _count_independent_groups(auth_support)
        # Corroboration bonus applies ONLY to genuinely distinct non-syndicated groups.
        corroboration_bonus = 0.08 if ind_groups > 1 else 0.0
        conf = round(min(0.98, 0.5 + 0.4 * weight + corroboration_bonus), 2)
        dup_note = f" ({synd_dups} syndicated duplicate(s) excluded from corroboration)" if synd_dups else ""
        return EvaluatedClaim(
            claim=claim,
            truth_status=TruthStatus.VERIFIED,
            temporal_status=temporal,
            confidence=conf,
            verified_value=top.extracted_value or claim.claim_value,
            explanation=(
                f"Supported by {ind_groups} independent authoritative group(s), "
                f"including '{top.source_title}'{dup_note}."
            ),
            evidence=tuple(citations),
        )

    weak_conf = 0.25 if (supporting or contradicting) else 0.0
    explanation = (
        "Only low-authority evidence was found; insufficient to verify or contradict."
        if (supporting or contradicting)
        else "No independent evidence was found for this claim."
    )
    return EvaluatedClaim(
        claim=claim,
        truth_status=TruthStatus.UNVERIFIED,
        temporal_status=temporal,
        confidence=weak_conf,
        verified_value=None,
        explanation=explanation,
        evidence=tuple(citations),
    )
