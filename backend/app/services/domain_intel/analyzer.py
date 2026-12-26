"""Pure-Python domain intelligence analyzer (no live WHOIS required).

Missing RDAP/registration-age data is explicitly represented as `None` (unknown),
never treated as evidence of fraud.
"""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.services.normalization.text import extract_registrable_domain_hint
from app.services.source_registry.registry import SourceRegistry

URL_SHORTENERS: frozenset[str] = frozenset(
    {
        "bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd",
        "rb.gy", "cutt.ly", "shorturl.at", "forms.gle",
    }
)
FREE_EMAIL_PROVIDERS: frozenset[str] = frozenset(
    {
        "gmail.com", "yahoo.com", "yahoo.in", "outlook.com", "hotmail.com",
        "proton.me", "protonmail.com", "rediffmail.com", "icloud.com",
    }
)
SUSPICIOUS_HOST_KEYWORDS: tuple[str, ...] = (
    "careers", "jobs", "intern", "internship", "apply", "portal",
    "recruitment", "hiring", "register", "registration", "verify",
)


@dataclass(frozen=True, slots=True)
class DomainObservationResult:
    """Structured domain intelligence summary."""

    url: str
    hostname: str
    registrable_domain: str
    matches_official_domain: bool | None
    is_subdomain_spoof: bool = False
    is_typosquat_candidate: bool = False
    is_lookalike_keyword_domain: bool = False
    is_punycode_idn: bool = False
    is_shortener: bool = False
    is_plain_http: bool = False
    https_downgraded: bool = False
    domain_age_days: int | None = None  # None == unknown (never suspicious by itself)
    matched_official_domain: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i] + [0] * len(b)
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def analyze_domain(
    url: str,
    *,
    claimed_org: str | None = None,
    registry: SourceRegistry | None = None,
    https_downgraded: bool = False,
    domain_age_days: int | None = None,
) -> DomainObservationResult:
    """Inspect an application URL against known official domains and spoofing heuristics."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    raw_host = (parts.hostname or "").lower().rstrip(".")
    try:
        ascii_host = raw_host.encode("idna").decode("ascii") if raw_host else ""
    except UnicodeError:
        ascii_host = raw_host

    reg_domain = extract_registrable_domain_hint(ascii_host)
    is_punycode = "xn--" in ascii_host
    is_shortener = reg_domain in URL_SHORTENERS
    is_plain_http = scheme == "http"

    matches_official: bool | None = None
    is_subdomain_spoof = False
    is_typosquat = False
    is_lookalike = False
    matched_official: str | None = None
    notes: list[str] = []

    if is_punycode:
        notes.append("Hostname uses punycode/IDN encoding; inspect for homoglyphs.")
    if is_shortener:
        notes.append("Application URL uses a URL shortener or indirect form domain.")
    if is_plain_http:
        notes.append("Application URL uses unencrypted HTTP instead of HTTPS.")
    if https_downgraded:
        notes.append("Redirect chain downgraded HTTPS to HTTP.")

    org = registry.find_by_name(claimed_org) if (registry and claimed_org) else None
    if org is not None:
        official_domains = [extract_registrable_domain_hint(d) for d in org.official_domains]
        if reg_domain in official_domains:
            matches_official = True
            matched_official = reg_domain
        else:
            matches_official = False
            matched_official = official_domains[0] if official_domains else None
            candidate_label = reg_domain.split(".", 1)[0]
            for official in official_domains:
                official_label = official.split(".", 1)[0]
                if official in ascii_host and reg_domain != official:
                    is_subdomain_spoof = True
                    notes.append(
                        f"Hostname embeds official domain '{official}' inside unrelated domain '{reg_domain}'."
                    )
                    break
                if candidate_label != official_label and _levenshtein(candidate_label, official_label) <= 2:
                    is_typosquat = True
                    notes.append(
                        f"Domain '{reg_domain}' is visually similar to official domain '{official}'."
                    )
                    break
                if (
                    official_label
                    and official_label in candidate_label
                    and any(kw in candidate_label for kw in SUSPICIOUS_HOST_KEYWORDS)
                ):
                    is_lookalike = True
                    notes.append(
                        f"Domain '{reg_domain}' combines org name '{official_label}' with recruiting keywords."
                    )
                    break

    return DomainObservationResult(
        url=url,
        hostname=ascii_host,
        registrable_domain=reg_domain,
        matches_official_domain=matches_official,
        is_subdomain_spoof=is_subdomain_spoof,
        is_typosquat_candidate=is_typosquat,
        is_lookalike_keyword_domain=is_lookalike,
        is_punycode_idn=is_punycode,
        is_shortener=is_shortener,
        is_plain_http=is_plain_http,
        https_downgraded=https_downgraded,
        domain_age_days=domain_age_days,
        matched_official_domain=matched_official,
        notes=tuple(notes),
    )


def is_free_email_for_org(
    email: str,
    *,
    claimed_org: str | None = None,
    registry: SourceRegistry | None = None,
) -> bool:
    """Flag personal free email addresses used on behalf of a known organization."""
    if "@" not in email:
        return False
    domain = email.rsplit("@", 1)[1].lower().strip()
    if domain not in FREE_EMAIL_PROVIDERS:
        return False
    if registry and claimed_org and registry.find_by_name(claimed_org) is not None:
        return True
    return False
