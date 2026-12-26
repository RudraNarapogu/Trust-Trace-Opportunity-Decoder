"""Deterministic rule-based claim extraction and normalization (M5).

Designed to stay fast and lightweight on CPU-only / 8 GB RAM hardware.
All outputs are *extracted claims*, never verified facts.
"""

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any

from app.schemas.enums import ClaimType
from app.services.normalization.text import normalize_text

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_CURRENCY_MAP: dict[str, str] = {
    "₹": "INR",
    "inr": "INR",
    "rs": "INR",
    "rs.": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}

_ORG_LINE_RE = re.compile(
    r"(?im)^\s*(?:company|organization|organisation|hosted\s+by|organizer|organiser|offered\s+by|provider)\s*[:\-]\s*(.+?)\s*$"
)
_ROLE_LINE_RE = re.compile(
    r"(?im)^\s*(?:role|position|program|programme|opportunity|title|track)\s*[:\-]\s*(.+?)\s*$"
)
_LOCATION_LINE_RE = re.compile(r"(?im)^\s*location\s*[:\-]\s*(.+?)\s*$")
_ELIGIBILITY_LINE_RE = re.compile(r"(?im)^\s*eligibility\s*[:\-]\s*(.+?)\s*$")

_STIPEND_LINE_RE = re.compile(
    r"(?im)(?:monthly\s+stipend|stipend|salary|compensation|scholarship\s+amount|prize\s+pool)\s*[:\-]?\s*([^\n]+)"
)
_MONEY_RE = re.compile(
    r"(?i)(₹|inr|rs\.?|\$|usd|€|eur|£|gbp)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:/\s*(month|mo|year|yr|week|wk)|per\s+(month|year|week))?"
)
_UNPAID_RE = re.compile(r"(?i)\bunpaid\b")

_FEE_LINE_RE = re.compile(
    r"(?im)(?:registration\s+fee|application\s+fee|processing\s+fee|training\s+fee|security\s+deposit|entry\s+fee|fee)\s*[:\-]?\s*([^\n]+)"
)
_FREE_FEE_RE = re.compile(r"(?i)\b(?:none|free|nil|no\s+(?:registration\s+|application\s+)?fee|waived|0)\b")

_DURATION_RE = re.compile(
    r"(?i)(?:duration\s*[:\-]?\s*)?(\d+(?:\.\d+)?)\s*(month|months|week|weeks|year|years)\b"
)

_DEADLINE_LINE_RE = re.compile(
    r"(?im)(?:deadline|last\s+date(?:\s+to\s+apply)?|apply\s+by|closing\s+date|closes\s+on)\s*[:\-]?\s*([^\n]+)"
)
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY_SLASH_RE = re.compile(r"\b(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})\b")
_DMY_WORD_RE = re.compile(
    r"(?i)\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})\b"
)
_MDY_WORD_RE = re.compile(
    r"(?i)\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b"
)

_APP_URL_LINE_RE = re.compile(
    r"(?im)^\s*(?:application(?:\s+link|\s+url)?|apply(?:\s+at|\s+here|\s+now)?|link|url|portal)\s*[:\-]\s*(\S+)\s*$"
)
_ANY_URL_RE = re.compile(r"(?i)\bhttps?://[^\s<>\"')]+")
_BARE_DOMAIN_RE = re.compile(r"(?i)^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]+)+(?:/\S*)?$")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

_OPPORTUNITY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("internship", "internship"),
    ("intern", "internship"),
    ("hackathon", "hackathon"),
    ("competition", "hackathon"),
    ("scholarship", "scholarship"),
    ("fellowship", "fellowship"),
    ("ambassador", "ambassador"),
    ("certification", "certification"),
    ("training", "training"),
    ("job", "job"),
    ("hiring", "job"),
)


@dataclass(frozen=True, slots=True)
class ExtractedClaim:
    """Single structured claim extracted from submitted text."""

    claim_type: ClaimType
    claim_value: str
    structured_value: dict[str, Any] = field(default_factory=dict)
    extraction_method: str = "rule_based_v1"
    extraction_confidence: float = 0.8


def _parse_currency(token: str) -> str:
    return _CURRENCY_MAP.get(token.lower().strip(), token.upper())


def _parse_number(raw_num: str) -> float:
    return float(raw_num.replace(",", ""))


def _parse_money(text: str, *, default_period: str | None = None) -> dict[str, Any] | None:
    match = _MONEY_RE.search(text)
    if not match:
        return None
    currency = _parse_currency(match.group(1))
    amount = _parse_number(match.group(2))
    period_raw = (match.group(3) or match.group(4) or default_period or "").lower()
    period_map = {"mo": "month", "month": "month", "yr": "year", "year": "year", "wk": "week", "week": "week"}
    period = period_map.get(period_raw) or None
    normalized_amount: int | float = int(amount) if amount.is_integer() else amount
    result: dict[str, Any] = {"amount": normalized_amount, "currency": currency}
    if period:
        result["period"] = period
    return result


def parse_iso_date(text: str) -> str | None:
    """Parse common date formats into ISO YYYY-MM-DD."""
    m = _ISO_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None

    m = _DMY_WORD_RE.search(text)
    if m:
        month = _MONTHS.get(m.group(2).lower())
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1))).isoformat()
            except ValueError:
                return None

    m = _MDY_WORD_RE.search(text)
    if m:
        month = _MONTHS.get(m.group(1).lower())
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(2))).isoformat()
            except ValueError:
                return None

    m = _DMY_SLASH_RE.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            return None

    return None


def _clean_trailing_punctuation(url: str) -> str:
    return url.rstrip(".,;:)")


def extract_claims(raw_text: str) -> list[ExtractedClaim]:
    """Extract normalized opportunity claims from raw announcement text."""
    text = normalize_text(raw_text)
    if not text:
        return []

    claims: list[ExtractedClaim] = []

    # 1. Organization
    org_match = _ORG_LINE_RE.search(text)
    if org_match:
        org_name = org_match.group(1).strip()
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.ORGANIZATION,
                claim_value=org_name,
                structured_value={"name": org_name},
                extraction_confidence=0.92,
            )
        )

    # 2. Role / Program
    role_match = _ROLE_LINE_RE.search(text)
    if role_match:
        role_val = role_match.group(1).strip()
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.ROLE,
                claim_value=role_val,
                structured_value={"title": role_val},
                extraction_confidence=0.9,
            )
        )

    # 3. Opportunity type
    lower_text = text.lower()
    for keyword, opp_type in _OPPORTUNITY_KEYWORDS:
        if re.search(rf"\b{re.escape(keyword)}\b", lower_text):
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.OPPORTUNITY_TYPE,
                    claim_value=opp_type,
                    structured_value={"category": opp_type},
                    extraction_confidence=0.85,
                )
            )
            break

    # 4. Stipend
    stipend_match = _STIPEND_LINE_RE.search(text)
    if stipend_match:
        segment = stipend_match.group(1).strip()
        default_period = "month" if "monthly" in stipend_match.group(0).lower() else None
        money = _parse_money(segment, default_period=default_period)
        if money:
            period_suffix = f"/{money['period']}" if "period" in money else ""
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.STIPEND,
                    claim_value=f"{money['amount']} {money['currency']}{period_suffix}",
                    structured_value=money,
                    extraction_confidence=0.92,
                )
            )
        elif _UNPAID_RE.search(segment):
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.STIPEND,
                    claim_value="unpaid",
                    structured_value={"amount": 0, "currency": None, "unpaid": True},
                    extraction_confidence=0.9,
                )
            )

    # 5. Registration / Application fee
    fee_match = _FEE_LINE_RE.search(text)
    if fee_match:
        segment = fee_match.group(1).strip()
        money = _parse_money(segment)
        if money:
            is_free = money["amount"] == 0
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.REGISTRATION_FEE,
                    claim_value="0 (free)" if is_free else f"{money['amount']} {money['currency']}",
                    structured_value={
                        "amount": money["amount"],
                        "currency": money["currency"],
                        "is_free": is_free,
                    },
                    extraction_confidence=0.94,
                )
            )
        elif _FREE_FEE_RE.search(segment):
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.REGISTRATION_FEE,
                    claim_value="0 (free)",
                    structured_value={"amount": 0, "currency": None, "is_free": True},
                    extraction_confidence=0.9,
                )
            )

    # 6. Duration
    dur_match = _DURATION_RE.search(text)
    if dur_match:
        qty = float(dur_match.group(1))
        unit = dur_match.group(2).lower()
        if unit.startswith("week"):
            months = round(qty / 4.33, 1)
        elif unit.startswith("year"):
            months = round(qty * 12, 1)
        else:
            months = qty
        months_val: int | float = int(months) if float(months).is_integer() else months
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.DURATION,
                claim_value=f"{dur_match.group(1)} {unit}",
                structured_value={"months": months_val, "raw_quantity": qty, "unit": unit},
                extraction_confidence=0.88,
            )
        )

    # 7. Deadline
    dl_match = _DEADLINE_LINE_RE.search(text)
    if dl_match:
        raw_dl = dl_match.group(1).strip()
        iso = parse_iso_date(raw_dl)
        if iso:
            claims.append(
                ExtractedClaim(
                    claim_type=ClaimType.DEADLINE,
                    claim_value=iso,
                    structured_value={"date": iso, "raw": raw_dl},
                    extraction_confidence=0.93,
                )
            )

    # 8. Application URL
    app_url: str | None = None
    app_match = _APP_URL_LINE_RE.search(text)
    if app_match:
        candidate = _clean_trailing_punctuation(app_match.group(1).strip())
        if candidate.lower().startswith(("http://", "https://")):
            app_url = candidate
        elif _BARE_DOMAIN_RE.match(candidate):
            app_url = f"https://{candidate}"
    if not app_url:
        any_match = _ANY_URL_RE.search(text)
        if any_match:
            app_url = _clean_trailing_punctuation(any_match.group(0))

    if app_url:
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.APPLICATION_URL,
                claim_value=app_url,
                structured_value={"url": app_url},
                extraction_confidence=0.95 if app_match else 0.78,
            )
        )

    # 9. Contact email
    email_match = _EMAIL_RE.search(text)
    if email_match:
        email = email_match.group(0).lower()
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.CONTACT_EMAIL,
                claim_value=email,
                structured_value={"email": email, "domain": email.split("@", 1)[1]},
                extraction_confidence=0.95,
            )
        )

    # 10. Location & Eligibility (when labelled)
    loc_match = _LOCATION_LINE_RE.search(text)
    if loc_match:
        loc = loc_match.group(1).strip()
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.LOCATION,
                claim_value=loc,
                structured_value={"location": loc},
                extraction_confidence=0.85,
            )
        )

    elig_match = _ELIGIBILITY_LINE_RE.search(text)
    if elig_match:
        elig = elig_match.group(1).strip()
        claims.append(
            ExtractedClaim(
                claim_type=ClaimType.ELIGIBILITY,
                claim_value=elig,
                structured_value={"text": elig},
                extraction_confidence=0.82,
            )
        )

    return claims


def claims_by_type(claims: list[ExtractedClaim]) -> dict[ClaimType, ExtractedClaim]:
    """Return the highest-confidence claim per ClaimType."""
    best: dict[ClaimType, ExtractedClaim] = {}
    for claim in claims:
        existing = best.get(claim.claim_type)
        if existing is None or claim.extraction_confidence > existing.extraction_confidence:
            best[claim.claim_type] = claim
    return best
