"""Evidence matching comparing extracted claims against independent source content (P0 v0.4.3-p0).

Target-attributed denial model:
  Source -> Assertion -> Target -> Claim
Distinguishes:
  1. Entity issuing a denial/warning (subject)
  2. Specific program/role or external domain being denied (target)
  3. Ordinary policy statements or safety disclaimers (non-denial)
"""

from dataclasses import dataclass
from datetime import datetime
import hashlib
import re
from urllib.parse import urlsplit

from app.schemas.enums import AuthorityLevel, EvidenceRelation, SourceType
from app.services.discovery.providers import EvidenceCandidate
from app.services.extraction.claims import ExtractedClaim, claims_by_type, extract_claims
from app.services.normalization.text import extract_registrable_domain_hint

AUTHORITY_WEIGHTS: dict[AuthorityLevel, float] = {
    AuthorityLevel.TIER_1_OFFICIAL: 1.0,
    AuthorityLevel.TIER_2_AUTHORITATIVE: 0.85,
    AuthorityLevel.TIER_3_REPUTABLE: 0.7,
    AuthorityLevel.TIER_4_COMMUNITY: 0.4,
    AuthorityLevel.TIER_5_UNKNOWN: 0.2,
}

# P0.3: Target-extracting institutional denial patterns (capture group = denied target phrase).
# Uses `(?:\.(?=\s|$)|[;!\n]|$)` so dots inside domains (e.g. `fake-microsoft.example`) are preserved.
# Deliberately excludes generic policy phrasing such as "does not offer" or "never charges".
_TARGET_END = r"(?=\.(?:\s|$)|[;!\n]|$)"
_DENIAL_TARGET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"(?i)\b(?:not\s+(?:affiliated|associated|partnered)\s+with|no\s+(?:affiliation|partnership|connection|endorsement|authorization|authorisation)\s+with)\s+(.{{2,120}}?){_TARGET_END}"
    ),
    re.compile(
        rf"(?i)\b(?:not\s+(?:issuing|endorsing)(?:\s+or\s+(?:issuing|endorsing))?(?:\s+[a-z]+){{0,3}}\s+for)\s+(.{{2,120}}?){_TARGET_END}"
    ),
    re.compile(
        rf"(?i)\b(?:does\s+not|do\s+not)\s+(?:endorse|authorize|authorise|sponsor|affiliate\s+with)\s+(.{{2,120}}?){_TARGET_END}"
    ),
    re.compile(
        rf"(?i)\b(?:unauthorized|unauthorised)\s+use\s+of\s+(.{{2,120}}?){_TARGET_END}"
    ),
    re.compile(
        rf"(?i)\bfalsely\s+claim(?:s|ing)?\s+(?:to\s+be|affiliation\s+with|endorsement\s+(?:by|from))\s+(.{{2,120}}?){_TARGET_END}"
    ),
)

# P0.1: Domain-scoped warning patterns (must bind warning semantics directly to `domain`).
_DOMAIN_IN_CLAUSE_RE = r"[a-z0-9.\-]*{escaped}"

# P0.2: Conservative binary-opposite patterns for eligibility / location scope.
_GLOBAL_SCOPE_RE = re.compile(
    r"(?i)\b(?:worldwide|global|globally|any\s+country|all\s+countries|all\s+nationalities)\b"
)
_REGION_ONLY_RE = re.compile(
    r"(?i)\b(?:"
    r"residents?\s+of\s+[a-z][a-z\s]{1,30}?\s+only"
    r"|[a-z][a-z\s]{1,25}?\s+residents?\s+only"
    r"|[a-z][a-z\s]{1,25}?\s+citizens?\s+only"
    r"|restricted\s+to\s+residents?\s+of\s+[a-z][a-z\s]{1,30}"
    r"|only\s+(?:open\s+)?(?:to|for)\s+residents?\s+of\s+[a-z][a-z\s]{1,30}"
    r"|must\s+reside\s+in\s+[a-z][a-z\s]{1,30}"
    r")\b"
)

_GENERIC_THIRD_PARTY_TARGET_RE = re.compile(
    r"(?i)\b(?:third[\s\-]party\s+(?:recruitment\s+)?agenc(?:y|ies)|unauthorized\s+agents?|middlemen)\b"
)
_DOMAIN_LIKE_RE = re.compile(r"\b[a-z0-9][a-z0-9\-]*\.[a-z]{2,}\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class DenialAssertion:
    """Structured `Source -> Assertion -> Target` denial record."""

    line: str
    target_text: str
    target_is_domain: bool


@dataclass(frozen=True, slots=True)
class EvidenceCitation:
    """Single passage retrieved from an independent source tied to a claim."""

    source_url: str
    source_title: str
    source_type: SourceType
    authority_level: AuthorityLevel
    excerpt: str
    content_hash: str
    relation: EvidenceRelation
    relevance_score: float
    retrieved_at: datetime
    extracted_value: str | None = None
    final_url: str | None = None
    http_status: int | None = None
    redirect_chain: tuple[str, ...] = ()
    source_content_hash: str | None = None
    published_at: datetime | None = None
    provider_name: str = "fixture"
    query_category: str | None = None
    rank_score: float = 0.0
    is_stale: bool = False
    is_fresh: bool | None = None
    syndication_group: str | None = None
    is_syndicated_duplicate: bool = False
    fetched_via_safe_layer: bool = False


def _excerpt_for_line(content: str, needle: str, fallback: str) -> str:
    lower_needle = needle.lower()
    for line in content.splitlines():
        if lower_needle and lower_needle in line.lower():
            return line.strip()[:280]
    return fallback.strip()[:280]


def _matching_lines(content: str, needle: str) -> list[str]:
    lower_needle = needle.lower()
    if not lower_needle:
        return []
    return [line.strip() for line in content.splitlines() if lower_needle in line.lower()]


def _extract_denial_assertions(line: str) -> list[DenialAssertion]:
    """Extract explicit denial assertions with their grammatical object as target."""
    assertions: list[DenialAssertion] = []
    for pattern in _DENIAL_TARGET_PATTERNS:
        for match in pattern.finditer(line):
            raw_target = match.group(1).strip().strip(".,;:'\"")
            if not raw_target:
                continue
            if _GENERIC_THIRD_PARTY_TARGET_RE.search(raw_target):
                continue
            assertions.append(
                DenialAssertion(
                    line=line.strip(),
                    target_text=raw_target,
                    target_is_domain=bool(_DOMAIN_LIKE_RE.search(raw_target)),
                )
            )
    return assertions


def _is_targeted_denial(line: str, target: str, *, ignore_domain_tokens: bool = False) -> bool:
    """Return True only when `target` is the explicit object of a denial assertion.

    The subject issuing the warning (e.g. 'Microsoft' in
    'Microsoft is not affiliated with fake-ms.example') is NOT a denied target.
    When `ignore_domain_tokens=True`, domain substrings like 'fake-microsoft.example'
    do not cause 'Microsoft' itself to be treated as the denied entity.
    """
    if not target:
        return False
    norm_target = target.lower().strip()
    for assertion in _extract_denial_assertions(line):
        haystack = (
            _DOMAIN_LIKE_RE.sub(" ", assertion.target_text)
            if ignore_domain_tokens
            else assertion.target_text
        ).lower()
        if norm_target in haystack:
            return True
    return False


def _is_domain_warning(line: str, domain: str, *, same_host: bool = False) -> bool:
    """Return True only when warning/denial language directly targets `domain`.

    Splits lines on clause separators (;, —, --) so unrelated warnings in another
    clause (e.g. 'We partner with iitb.ac.in — warning: do not share OTPs.') do
    NOT contaminate a legitimate domain, and benign safety boilerplate elsewhere
    on the line does NOT suppress an explicit warning against a fake domain.
    """
    if not domain:
        return False
    dom = domain.lower().strip()
    if dom not in line.lower():
        return False

    escaped = re.escape(dom)
    dom_tok = _DOMAIN_IN_CLAUSE_RE.format(escaped=escaped)

    # Check denial assertions whose target explicitly names this domain
    for assertion in _extract_denial_assertions(line):
        if dom in assertion.target_text.lower():
            return True

    # Clause-scoped explicit domain-warning patterns (apply equally to external domains;
    # on same_host, require direct self-denial syntax).
    direct_warning_patterns = (
        rf"(?i)\bdo\s+not\s+apply\s+(?:at|on|via|through)\s+(?:https?://)?{dom_tok}\b",
        rf"(?i)\b{dom_tok}\s+is\s+(?:a\s+|an\s+)?(?:scam|fake|unofficial|phishing|unauthorized|unauthorised|fraudulent)\b",
        rf"(?i)\b(?:unauthorized|unauthorised)\s+(?:domain|site|website|portal|use\s+of)\s+(?:https?://)?{dom_tok}\b",
        rf"(?i)\bnot\s+affiliated\s+with\s+(?:https?://)?{dom_tok}\b",
    )
    for pat in direct_warning_patterns:
        if re.search(pat, line):
            return True

    if same_host:
        return False

    # External domain clause-local checks (e.g. 'beware of fake sites like bad.example')
    clause_patterns = (
        rf"(?i)\b(?:beware\s+of|avoid|report|watch\s+out\s+for)\s+(?:fake|fraudulent|scam|phishing|unofficial)\s+(?:sites?|domains?|websites?|links?|portals?)\s+(?:like|such\s+as|including)\s+(?:https?://)?{dom_tok}\b",
        rf"(?i)\b(?:fake|fraudulent|scam|phishing|unofficial|impersonat\w*)\s+(?:site|domain|website|link|portal)\s*[:\-]?\s*(?:https?://)?{dom_tok}\b",
        rf"(?i)\bwarning\s*[:\-]\s*(?:https?://)?{dom_tok}\s+(?:is\s+)?(?:unofficial|fake|scam|fraudulent|phishing|not\s+official|not\s+affiliated)\b",
    )
    return any(re.search(pat, line) for pat in clause_patterns)


def _make_citation(
    cand: EvidenceCandidate,
    *,
    relation: EvidenceRelation,
    excerpt: str,
    relevance_score: float,
    extracted_value: str | None = None,
) -> EvidenceCitation:
    digest = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
    return EvidenceCitation(
        source_url=cand.canonical_url,
        source_title=cand.title,
        source_type=cand.source_type,
        authority_level=cand.authority_level,
        excerpt=excerpt,
        content_hash=digest,
        relation=relation,
        relevance_score=round(max(0.0, min(1.0, relevance_score)), 2),
        retrieved_at=cand.retrieved_at,
        extracted_value=extracted_value,
        final_url=cand.final_url,
        http_status=cand.http_status,
        redirect_chain=cand.redirect_chain,
        source_content_hash=cand.content_hash,
        published_at=cand.published_at,
        provider_name=cand.provider_name,
        query_category=cand.query_category,
        rank_score=cand.rank_score,
        is_stale=cand.is_stale,
        is_fresh=cand.is_fresh,
        syndication_group=cand.syndication_group,
        is_syndicated_duplicate=cand.is_syndicated_duplicate,
        fetched_via_safe_layer=cand.fetched_via_safe_layer,
    )


def match_claim_against_candidates(
    claim: ExtractedClaim,
    candidates: list[EvidenceCandidate],
) -> list[EvidenceCitation]:
    """Compare one extracted claim against candidate independent evidence sources."""
    from app.schemas.enums import ClaimType

    citations: list[EvidenceCitation] = []

    for cand in candidates:
        full_text = f"{cand.title}\n{cand.snippet}\n{cand.content_text}".strip()
        cand_claims = claims_by_type(extract_claims(cand.content_text or cand.snippet))
        auth_weight = AUTHORITY_WEIGHTS.get(cand.authority_level, 0.2)

        if claim.claim_type == ClaimType.ORGANIZATION:
            org_name = str(claim.structured_value.get("name", claim.claim_value)).strip()
            org_lines = _matching_lines(full_text, org_name)
            if not org_lines:
                continue

            # Program-level denial notices mentioning `org_name` MUST NOT become SUPPORTING
            # evidence for `ORGANIZATION`, AND MUST NOT contradict the organization's own
            # existence (contradiction belongs on the denied program/role/domain claim).
            non_denial_lines = [
                ln for ln in org_lines if not _is_targeted_denial(ln, org_name, ignore_domain_tokens=True)
            ]
            if not non_denial_lines:
                continue

            citations.append(
                _make_citation(
                    cand,
                    relation=EvidenceRelation.SUPPORTING,
                    excerpt=non_denial_lines[0][:280],
                    relevance_score=0.9 * auth_weight,
                    extracted_value=org_name,
                )
            )

        elif claim.claim_type in {ClaimType.ROLE, ClaimType.OPPORTUNITY_TYPE}:
            target = claim.claim_value.strip()
            matched = _matching_lines(full_text, target)
            if not matched:
                continue

            denial_line = next((ln for ln in matched if _is_targeted_denial(ln, target)), None)
            if denial_line is not None:
                if cand.authority_level in {
                    AuthorityLevel.TIER_1_OFFICIAL,
                    AuthorityLevel.TIER_2_AUTHORITATIVE,
                }:
                    citations.append(
                        _make_citation(
                            cand,
                            relation=EvidenceRelation.CONTRADICTING,
                            excerpt=denial_line[:280],
                            relevance_score=0.95 * auth_weight,
                            extracted_value="endorsement_denied",
                        )
                    )
                continue

            citations.append(
                _make_citation(
                    cand,
                    relation=EvidenceRelation.SUPPORTING,
                    excerpt=matched[0][:280],
                    relevance_score=0.88 * auth_weight,
                    extracted_value=claim.claim_value,
                )
            )

        elif claim.claim_type == ClaimType.STIPEND:
            other = cand_claims.get(ClaimType.STIPEND)
            if other is None:
                continue
            sub_amt = claim.structured_value.get("amount")
            sub_cur = claim.structured_value.get("currency")
            oth_amt = other.structured_value.get("amount")
            oth_cur = other.structured_value.get("currency")
            excerpt = _excerpt_for_line(full_text, "stipend", other.claim_value)

            if sub_cur and oth_cur and sub_cur != oth_cur:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTEXTUAL,
                        excerpt=excerpt,
                        relevance_score=0.6 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )
            elif sub_amt == oth_amt:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.SUPPORTING,
                        excerpt=excerpt,
                        relevance_score=0.95 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )
            else:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTRADICTING,
                        excerpt=excerpt,
                        relevance_score=0.95 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )

        elif claim.claim_type == ClaimType.REGISTRATION_FEE:
            other = cand_claims.get(ClaimType.REGISTRATION_FEE)
            if other is None:
                continue
            sub_amt = claim.structured_value.get("amount", 0)
            oth_amt = other.structured_value.get("amount", 0)
            excerpt = _excerpt_for_line(full_text, "fee", other.claim_value)
            if sub_amt == oth_amt:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.SUPPORTING,
                        excerpt=excerpt,
                        relevance_score=0.95 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )
            else:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTRADICTING,
                        excerpt=excerpt,
                        relevance_score=0.95 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )

        elif claim.claim_type == ClaimType.DURATION:
            other = cand_claims.get(ClaimType.DURATION)
            if other is None:
                continue
            sub_m = float(claim.structured_value.get("months", 0))
            oth_m = float(other.structured_value.get("months", 0))
            excerpt = _excerpt_for_line(full_text, "duration", other.claim_value)
            if abs(sub_m - oth_m) <= 0.5:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.SUPPORTING,
                        excerpt=excerpt,
                        relevance_score=0.9 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )
            else:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTRADICTING,
                        excerpt=excerpt,
                        relevance_score=0.9 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )

        elif claim.claim_type == ClaimType.DEADLINE:
            other = cand_claims.get(ClaimType.DEADLINE)
            if other is None:
                continue
            sub_date = claim.structured_value.get("date")
            oth_date = other.structured_value.get("date")
            excerpt = _excerpt_for_line(full_text, "deadline", other.claim_value)
            if sub_date == oth_date:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.SUPPORTING,
                        excerpt=excerpt,
                        relevance_score=0.92 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )
            else:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTRADICTING,
                        excerpt=excerpt,
                        relevance_score=0.9 * auth_weight,
                        extracted_value=other.claim_value,
                    )
                )

        elif claim.claim_type in {ClaimType.ELIGIBILITY, ClaimType.LOCATION}:
            # P0.2: Conservative explicit binary-opposite check (worldwide vs region-only).
            other = cand_claims.get(claim.claim_type) or cand_claims.get(ClaimType.ELIGIBILITY)
            if other is None:
                continue
            sub_val = claim.claim_value
            oth_val = other.claim_value
            sub_global = bool(_GLOBAL_SCOPE_RE.search(sub_val))
            oth_region = bool(_REGION_ONLY_RE.search(oth_val))
            oth_global = bool(_GLOBAL_SCOPE_RE.search(oth_val))
            sub_region = bool(_REGION_ONLY_RE.search(sub_val))

            if (sub_global and oth_region) or (sub_region and oth_global):
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.CONTRADICTING,
                        excerpt=_excerpt_for_line(full_text, oth_val, oth_val),
                        relevance_score=0.9 * auth_weight,
                        extracted_value=oth_val,
                    )
                )
            elif sub_global and oth_global:
                citations.append(
                    _make_citation(
                        cand,
                        relation=EvidenceRelation.SUPPORTING,
                        excerpt=_excerpt_for_line(full_text, oth_val, oth_val),
                        relevance_score=0.85 * auth_weight,
                        extracted_value=oth_val,
                    )
                )

        elif claim.claim_type == ClaimType.APPLICATION_URL:
            if cand.authority_level not in {
                AuthorityLevel.TIER_1_OFFICIAL,
                AuthorityLevel.TIER_2_AUTHORITATIVE,
            }:
                continue
            sub_host = extract_registrable_domain_hint(urlsplit(claim.claim_value).hostname or "")
            cand_host = cand.domain
            if not sub_host or not cand_host:
                continue

            if sub_host == cand_host:
                warn_line = next(
                    (ln for ln in _matching_lines(full_text, sub_host) if _is_domain_warning(ln, sub_host, same_host=True)),
                    None,
                )
                if warn_line is not None:
                    citations.append(
                        _make_citation(
                            cand,
                            relation=EvidenceRelation.CONTRADICTING,
                            excerpt=warn_line[:280],
                            relevance_score=0.92 * auth_weight,
                            extracted_value=cand.canonical_url,
                        )
                    )
                else:
                    citations.append(
                        _make_citation(
                            cand,
                            relation=EvidenceRelation.SUPPORTING,
                            excerpt=f"Official source hosted on '{cand_host}' matches submitted link domain.",
                            relevance_score=0.95 * auth_weight,
                            extracted_value=cand.canonical_url,
                        )
                    )
            else:
                # Check for explicit domain-targeted denial/warning first (works for Tier-1 & Tier-2).
                warn_line = next(
                    (ln for ln in _matching_lines(full_text, sub_host) if _is_domain_warning(ln, sub_host, same_host=False)),
                    None,
                )
                if warn_line is not None:
                    citations.append(
                        _make_citation(
                            cand,
                            relation=EvidenceRelation.CONTRADICTING,
                            excerpt=warn_line[:280],
                            relevance_score=0.95 * auth_weight,
                            extracted_value=cand.canonical_url,
                        )
                    )
                elif cand.authority_level == AuthorityLevel.TIER_1_OFFICIAL:
                    # Preserves Tier-1 official-domain mismatch detection.
                    citations.append(
                        _make_citation(
                            cand,
                            relation=EvidenceRelation.CONTRADICTING,
                            excerpt=f"Official source is hosted on '{cand_host}', not submitted domain '{sub_host}'.",
                            relevance_score=0.92 * auth_weight,
                            extracted_value=cand.canonical_url,
                        )
                    )

    return citations
