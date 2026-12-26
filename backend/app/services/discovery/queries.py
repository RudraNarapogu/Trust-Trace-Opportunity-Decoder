"""Targeted query generation for independent opportunity evidence discovery."""

from dataclasses import dataclass
from urllib.parse import urlsplit

from app.schemas.enums import ClaimType
from app.services.extraction.claims import ExtractedClaim, claims_by_type
from app.services.normalization.text import extract_registrable_domain_hint
from app.services.source_registry.registry import SourceRegistry


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """Single targeted discovery query with its investigative purpose."""

    text: str
    category: str


def build_targeted_queries(
    claims: list[ExtractedClaim],
    *,
    fallback_text: str = "",
    registry: SourceRegistry | None = None,
    max_queries: int = 5,
) -> list[SearchQuery]:
    """Generate focused queries covering identity, title, official post, URL, and risk reports."""
    best = claims_by_type(claims)
    org = best[ClaimType.ORGANIZATION].claim_value.strip() if ClaimType.ORGANIZATION in best else ""
    role = best[ClaimType.ROLE].claim_value.strip() if ClaimType.ROLE in best else ""
    app_url = best[ClaimType.APPLICATION_URL].claim_value.strip() if ClaimType.APPLICATION_URL in best else ""

    queries: list[SearchQuery] = []
    seen_texts: set[str] = set()

    def add(text: str, category: str) -> None:
        cleaned = " ".join(text.split()).strip()
        if not cleaned:
            return
        key = cleaned.lower()
        if key not in seen_texts:
            seen_texts.add(key)
            queries.append(SearchQuery(text=cleaned, category=category))

    # 1. Official announcement (prefer site: constraint when org domain is in registry)
    official_domain: str | None = None
    if registry and org:
        rec = registry.find_by_name(org)
        if rec and rec.official_domains:
            official_domain = extract_registrable_domain_hint(rec.official_domains[0])

    if official_domain and role:
        add(f'site:{official_domain} "{role}"', "official_announcement")
    elif org and role:
        add(f'"{org}" "{role}" official announcement', "official_announcement")

    # 2. Opportunity title discovery
    if org and role:
        add(f'"{org}" "{role}"', "opportunity_title")
    elif role:
        add(f'"{role}" official', "opportunity_title")

    # 3. Organization identity verification
    if org:
        add(f'"{org}" official website careers', "organization_identity")

    # 4. Application URL / domain investigation
    if app_url:
        host = extract_registrable_domain_hint(urlsplit(app_url).hostname or "")
        if host:
            if org:
                add(f'"{host}" "{org}"', "application_url")
            else:
                add(f'"{host}"', "application_url")

    # 5. Independent risk / scam reports
    if org and role:
        add(f'"{org}" "{role}" scam OR fake OR fee OR warning', "risk_reports")
    elif org:
        add(f'"{org}" internship scam OR fake OR fee', "risk_reports")

    # Fallback when very little structured info was extracted
    if not queries and fallback_text.strip():
        add(fallback_text.strip()[:120], "opportunity_title")

    return queries[:max_queries]
