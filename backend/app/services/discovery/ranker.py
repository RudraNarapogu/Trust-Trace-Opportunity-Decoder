"""Multi-factor evidence ranking with syndication deduplication.

Important design principles:
  - HTTPS alone NEVER boosts source authority or rank score.
  - Unknown publication dates receive neutral freshness (0.5) and `is_fresh=None`
    (never assumed fresh).
  - Multiple websites republishing identical press-release text share the same
    `syndication_group` so ten echoes are never counted as ten independent confirmations.
"""

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import re
from urllib.parse import urlsplit

from app.schemas.enums import AuthorityLevel, ClaimType
from app.services.discovery.providers import EvidenceCandidate
from app.services.extraction.claims import ExtractedClaim, extract_claims
from app.services.matching.matcher import AUTHORITY_WEIGHTS
from app.services.normalization.text import extract_registrable_domain_hint

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "from", "this", "that", "your", "our",
        "are", "was", "were", "have", "has", "will", "not", "you", "all",
    }
)

# Starting heuristic weights (sum to 1.0) — to be calibrated against M13 labelled data.
_W_AUTHORITY = 0.35
_W_INDEPENDENCE = 0.20
_W_RELEVANCE = 0.20
_W_FRESHNESS = 0.10
_W_COVERAGE = 0.15


def _tokenize(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def compute_syndication_group(cand: EvidenceCandidate) -> str:
    """Fingerprint normalized body/snippet text to detect syndicated copies across domains."""
    base = (cand.content_text or cand.snippet or cand.title).lower()
    tokens = sorted(_TOKEN_RE.findall(base))
    if len(tokens) >= 6:
        # Order-insensitive signature catches lightly wrapped/formatted press-release copies.
        normalized = " ".join(tokens[:80])
    else:
        normalized = f"{cand.domain}:{cand.canonical_url}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _freshness_score(
    published_at: datetime | None,
    *,
    now: datetime,
    stale_after_days: int,
) -> tuple[float, bool, bool | None]:
    """Return `(score, is_stale, is_fresh)` where unknown date has `is_fresh=None`."""
    if published_at is None:
        return 0.5, False, None
    pub = published_at if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
    age_days = (now - pub).total_seconds() / 86400.0
    if age_days < 0:
        return 0.5, False, None  # future/skewed clock timestamp is unverified, not proven fresh
    if age_days <= 30:
        return 1.0, False, True
    if age_days <= 180:
        return 0.85, False, True
    if age_days <= stale_after_days:
        return 0.65, False, False
    return 0.25, True, False


def rank_and_deduplicate_candidates(
    candidates: list[EvidenceCandidate],
    *,
    claims: list[ExtractedClaim],
    submitted_app_url: str | None = None,
    reference_time: datetime | None = None,
    stale_after_days: int = 365,
) -> list[EvidenceCandidate]:
    """Deduplicate by canonical effective URL, flag syndication echoes, and rank transparently."""
    now = reference_time or datetime.now(timezone.utc)
    submitted_domain = (
        extract_registrable_domain_hint(urlsplit(submitted_app_url).hostname or "")
        if submitted_app_url
        else ""
    )

    query_tokens: set[str] = set()
    target_claim_types: set[ClaimType] = set()
    for c in claims:
        target_claim_types.add(c.claim_type)
        if c.claim_type in {ClaimType.ORGANIZATION, ClaimType.ROLE, ClaimType.OPPORTUNITY_TYPE}:
            query_tokens.update(_tokenize(c.claim_value))

    # Deduplicate by canonical effective URL, keeping highest authority/richest content copy
    best_by_url: dict[str, EvidenceCandidate] = {}
    for cand in candidates:
        canon = cand.canonical_url
        existing = best_by_url.get(canon)
        if existing is None:
            best_by_url[canon] = cand
            continue
        existing_rank = (
            AUTHORITY_WEIGHTS.get(existing.authority_level, 0.2),
            len(existing.content_text),
            int(existing.fetched_via_safe_layer),
        )
        new_rank = (
            AUTHORITY_WEIGHTS.get(cand.authority_level, 0.2),
            len(cand.content_text),
            int(cand.fetched_via_safe_layer),
        )
        if new_rank > existing_rank:
            best_by_url[canon] = cand

    # Order highest-authority first before assigning primary vs syndicated duplicate
    prelim_ordered = sorted(
        best_by_url.values(),
        key=lambda c: (
            -AUTHORITY_WEIGHTS.get(c.authority_level, 0.2),
            -len(c.content_text),
            c.canonical_url,
        ),
    )

    seen_groups: dict[str, str] = {}
    scored: list[EvidenceCandidate] = []
    for cand in prelim_ordered:
        auth = AUTHORITY_WEIGHTS.get(cand.authority_level, 0.2)
        group_id = compute_syndication_group(cand)
        is_syndicated_dup = group_id in seen_groups
        if not is_syndicated_dup:
            seen_groups[group_id] = cand.canonical_url

        if is_syndicated_dup:
            # Syndicated copy echoing an already-seen press release adds minimal independence.
            independence = 0.15
        elif cand.authority_level == AuthorityLevel.TIER_1_OFFICIAL:
            independence = 1.0
        elif submitted_domain and cand.domain and cand.domain != submitted_domain:
            independence = 1.0
        elif submitted_domain and cand.domain == submitted_domain:
            independence = 0.2
        else:
            independence = 0.7

        cand_tokens = _tokenize(f"{cand.title} {cand.snippet} {cand.content_text[:1500]}")
        relevance = (
            len(query_tokens & cand_tokens) / len(query_tokens)
            if query_tokens
            else 0.5
        )

        freshness, is_stale, is_fresh = _freshness_score(
            cand.published_at,
            now=now,
            stale_after_days=stale_after_days,
        )

        cand_claim_types = {c.claim_type for c in extract_claims(cand.content_text or cand.snippet)}
        coverage = (
            len(target_claim_types & cand_claim_types) / len(target_claim_types)
            if target_claim_types
            else 0.0
        )

        total_score = (
            _W_AUTHORITY * auth
            + _W_INDEPENDENCE * independence
            + _W_RELEVANCE * relevance
            + _W_FRESHNESS * freshness
            + _W_COVERAGE * coverage
        )
        scored.append(
            replace(
                cand,
                rank_score=round(max(0.0, min(1.0, total_score)), 3),
                is_stale=is_stale,
                is_fresh=is_fresh,
                syndication_group=group_id,
                is_syndicated_duplicate=is_syndicated_dup,
            )
        )

    scored.sort(
        key=lambda c: (
            -c.rank_score,
            -AUTHORITY_WEIGHTS.get(c.authority_level, 0.2),
            c.canonical_url,
        )
    )
    return scored
