"""Configurable rule-based risk scorer separating risk_score from evidence_confidence."""

from dataclasses import dataclass
import re

from app.schemas.enums import ClaimType, TemporalStatus, TruthStatus, Verdict
from app.services.domain_intel.analyzer import DomainObservationResult, is_free_email_for_org
from app.services.source_registry.registry import SourceRegistry
from app.services.verification.verifier import EvaluatedClaim

# Configurable starter weights matching TRUSTTRACE_ANALYSIS_AND_BLUEPRINT.md §4.3.
DEFAULT_RISK_WEIGHTS: dict[str, tuple[int, str]] = {
    "CONTRA_STIPEND": (25, "high"),
    "CONTRA_FEE": (30, "critical"),
    "CONTRA_DEADLINE": (10, "medium"),
    "CONTRA_DURATION": (10, "medium"),
    "CONTRA_ELIGIBILITY": (20, "medium"),
    "CONTRA_APP_URL": (30, "critical"),
    "ENDORSEMENT_DENIED": (35, "critical"),
    "DOMAIN_IMPERSONATION": (35, "critical"),
    "UNOFFICIAL_APP_DOMAIN": (20, "medium"),
    "SHORTENER_APP_URL": (15, "medium"),
    "PLAIN_HTTP_APP_URL": (10, "low"),
    "HTTPS_DOWNGRADE": (15, "medium"),
    "FEE_REQUIRED_UNVERIFIED": (25, "high"),
    "FEE_REQUIRED_OFFICIAL": (5, "info"),
    "FREE_EMAIL_RECRUITER": (15, "medium"),
    "URGENCY_LANGUAGE": (10, "low"),
    "EXPIRED_OPPORTUNITY": (0, "info"),
}

_URGENCY_RE = re.compile(
    r"(?i)\b(?:pay\s+(?:now|today|immediately)|last\s+chance|urgent|hurry|limited\s+seats\s+left|guaranteed\s+(?:job|internship|selection))\b"
)
_CORE_CLAIMS: frozenset[ClaimType] = frozenset(
    {
        ClaimType.ORGANIZATION,
        ClaimType.ROLE,
        ClaimType.STIPEND,
        ClaimType.REGISTRATION_FEE,
        ClaimType.APPLICATION_URL,
    }
)


@dataclass(frozen=True, slots=True)
class RiskFlagItem:
    code: str
    severity: str
    weight: int
    explanation: str

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "weight": self.weight,
            "explanation": self.explanation,
        }


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    risk_score: int
    evidence_confidence: float
    verdict: Verdict
    temporal_status: TemporalStatus
    risk_flags: tuple[RiskFlagItem, ...]
    recommendation: str


def _flag(
    code: str,
    explanation: str,
    weights: dict[str, tuple[int, str]],
) -> RiskFlagItem:
    weight, severity = weights.get(code, (10, "medium"))
    return RiskFlagItem(code=code, severity=severity, weight=weight, explanation=explanation)


def assess_risk_and_verdict(
    evaluated_claims: list[EvaluatedClaim],
    *,
    raw_text: str,
    domain_obs: DomainObservationResult | None = None,
    claimed_org: str | None = None,
    registry: SourceRegistry | None = None,
    weights: dict[str, tuple[int, str]] | None = None,
) -> RiskAssessment:
    """Calculate explainable risk score (0–100), evidence confidence (0–1), and verdict."""
    w = weights or DEFAULT_RISK_WEIGHTS
    flags: list[RiskFlagItem] = []
    seen_codes: set[str] = set()

    def add_flag(code: str, explanation: str) -> None:
        if code not in seen_codes:
            seen_codes.add(code)
            flags.append(_flag(code, explanation, w))

    # 1. Claim-driven contradictions, fees, urgency, and free emails
    temporal_status = TemporalStatus.UNKNOWN
    for ev in evaluated_claims:
        ctype = ev.claim.claim_type
        if ctype == ClaimType.DEADLINE:
            temporal_status = ev.temporal_status
            if ev.temporal_status == TemporalStatus.EXPIRED:
                add_flag(
                    "EXPIRED_OPPORTUNITY",
                    f"Application deadline ({ev.claim.claim_value}) has passed; expired does not imply fraud.",
                )

        if ev.truth_status == TruthStatus.CONTRADICTED:
            if any(cit.extracted_value == "endorsement_denied" for cit in ev.evidence):
                add_flag(
                    "ENDORSEMENT_DENIED",
                    (
                        f"Authoritative source explicitly denies endorsement or affiliation "
                        f"for '{ev.claim.claim_value}'. This does not imply the named "
                        f"organization itself is fraudulent."
                    ),
                )
            elif ctype == ClaimType.STIPEND:
                add_flag("CONTRA_STIPEND", ev.explanation)
            elif ctype == ClaimType.REGISTRATION_FEE:
                add_flag("CONTRA_FEE", ev.explanation)
            elif ctype == ClaimType.DEADLINE:
                add_flag("CONTRA_DEADLINE", ev.explanation)
            elif ctype == ClaimType.DURATION:
                add_flag("CONTRA_DURATION", ev.explanation)
            elif ctype in {ClaimType.ELIGIBILITY, ClaimType.LOCATION}:
                add_flag("CONTRA_ELIGIBILITY", ev.explanation)
            elif ctype == ClaimType.APPLICATION_URL:
                add_flag("CONTRA_APP_URL", ev.explanation)

        if ctype == ClaimType.REGISTRATION_FEE:
            fee_amt = float(ev.claim.structured_value.get("amount", 0))
            if fee_amt > 0:
                if ev.truth_status == TruthStatus.VERIFIED:
                    add_flag(
                        "FEE_REQUIRED_OFFICIAL",
                        f"Official source confirms an application fee of {ev.claim.claim_value}.",
                    )
                elif ev.truth_status == TruthStatus.UNVERIFIED:
                    add_flag(
                        "FEE_REQUIRED_UNVERIFIED",
                        f"Upfront fee ({ev.claim.claim_value}) is not corroborated by an official source.",
                    )

        if ctype == ClaimType.CONTACT_EMAIL and is_free_email_for_org(
            ev.claim.claim_value,
            claimed_org=claimed_org,
            registry=registry,
        ):
            add_flag(
                "FREE_EMAIL_RECRUITER",
                f"Uses personal free email '{ev.claim.claim_value}' while claiming to represent '{claimed_org}'.",
            )

    # 2. Domain intelligence flags
    if domain_obs is not None:
        if domain_obs.is_subdomain_spoof or domain_obs.is_typosquat_candidate:
            add_flag(
                "DOMAIN_IMPERSONATION",
                " ".join(domain_obs.notes) or f"Domain '{domain_obs.registrable_domain}' resembles an official domain.",
            )
        elif domain_obs.is_lookalike_keyword_domain or domain_obs.matches_official_domain is False:
            add_flag(
                "UNOFFICIAL_APP_DOMAIN",
                f"Application domain '{domain_obs.registrable_domain}' does not match official domain '{domain_obs.matched_official_domain}'.",
            )
        if domain_obs.is_shortener:
            add_flag(
                "SHORTENER_APP_URL",
                f"Application URL uses indirect shortener/form host '{domain_obs.registrable_domain}'.",
            )
        if domain_obs.is_plain_http:
            add_flag(
                "PLAIN_HTTP_APP_URL",
                "Application URL uses unencrypted HTTP instead of HTTPS.",
            )
        if domain_obs.https_downgraded:
            add_flag(
                "HTTPS_DOWNGRADE",
                "Redirect chain downgraded HTTPS to unencrypted HTTP.",
            )

    # 3. High-pressure language
    if _URGENCY_RE.search(raw_text or ""):
        add_flag(
            "URGENCY_LANGUAGE",
            "Contains high-pressure urgency or guaranteed-selection language.",
        )

    risk_score = min(100, sum(f.weight for f in flags))

    # Evidence confidence: weighted average over core claims (or all claims if no core).
    relevant = [ev for ev in evaluated_claims if ev.claim.claim_type in _CORE_CLAIMS] or evaluated_claims
    evidence_confidence = (
        round(sum(ev.confidence for ev in relevant) / len(relevant), 2)
        if relevant
        else 0.0
    )

    # Hard guardrails for verdict selection
    contradicted_claims = [ev for ev in evaluated_claims if ev.truth_status == TruthStatus.CONTRADICTED]
    critical_contradicted = any(ev.claim.claim_type in _CORE_CLAIMS for ev in contradicted_claims)
    has_impersonation = "DOMAIN_IMPERSONATION" in seen_codes
    core_verified = [
        ev for ev in evaluated_claims
        if ev.claim.claim_type in {ClaimType.ORGANIZATION, ClaimType.APPLICATION_URL}
        and ev.truth_status == TruthStatus.VERIFIED
    ]

    if risk_score >= 60 or (has_impersonation and risk_score >= 35):
        verdict = Verdict.HIGH_RISK
        recommendation = (
            "Do NOT pay any fee or share personal documents until you verify this opportunity "
            "directly on the organization's official website."
        )
    elif critical_contradicted:
        verdict = Verdict.CONTRADICTED
        recommendation = (
            "Key claims conflict with authoritative sources. Verify directly with the official "
            "organization before applying."
        )
    elif contradicted_claims:
        verdict = Verdict.MIXED_EVIDENCE
        recommendation = (
            "Some details differ from published evidence. Cross-check the cited official links "
            "before relying on this announcement."
        )
    elif evidence_confidence < 0.35 and risk_score < 25:
        verdict = Verdict.INSUFFICIENT_EVIDENCE
        recommendation = (
            "Insufficient independent evidence was found to confirm or refute this opportunity. "
            "Lack of results does not prove it is fake — look for an official announcement before applying."
        )
    elif risk_score >= 25:
        verdict = Verdict.NEEDS_VERIFICATION
        recommendation = (
            "Risk indicators require manual verification of the application domain and terms "
            "before submitting personal information."
        )
    elif len(core_verified) >= 1 and risk_score < 25:
        verdict = Verdict.SUPPORTED
        recommendation = (
            "Core claims are supported by authoritative sources with no major risk indicators. "
            "Still double-check deadlines and URLs before applying."
        )
    else:
        verdict = Verdict.NEEDS_VERIFICATION
        recommendation = "Review the cited sources and confirm details directly with the organizer."

    return RiskAssessment(
        risk_score=risk_score,
        evidence_confidence=evidence_confidence,
        verdict=verdict,
        temporal_status=temporal_status,
        risk_flags=tuple(flags),
        recommendation=recommendation,
    )
