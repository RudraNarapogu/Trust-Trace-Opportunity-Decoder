"""Pure standard-library normalization helpers for text and URLs."""

import ipaddress
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Zero-width characters & BOM often used to evade string matching.
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\u2060\ufeff]")
_HORIZONTAL_WS_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SLASH_RE = re.compile(r"/{2,}")

_TRACKING_PARAM_PREFIXES: tuple[str, ...] = ("utm_", "ga_", "mc_")
_TRACKING_PARAM_EXACT: frozenset[str] = frozenset(
    {"fbclid", "gclid", "dclid", "msclkid", "msockid", "igshid"}
)

# Common multi-part public suffixes relevant to student/academic/company sites.
_MULTIPART_SUFFIXES: frozenset[str] = frozenset(
    {
        "ac.in", "co.in", "edu.in", "gov.in", "net.in", "org.in", "res.in", "nic.in",
        "ac.uk", "co.uk", "gov.uk", "org.uk", "me.uk",
        "com.au", "edu.au", "gov.au", "net.au", "org.au",
        "co.jp", "ac.jp", "or.jp", "go.jp",
        "com.br", "co.nz", "co.za", "com.sg", "edu.sg",
    }
)

# Shared hosting / user-content suffixes where full subdomain matters for identity.
_SHARED_HOSTING_SUFFIXES: frozenset[str] = frozenset(
    {
        "github.io", "gitlab.io", "pages.dev", "vercel.app", "netlify.app",
        "blogspot.com", "wordpress.com", "notion.site", "wixsite.com",
        "webflow.io", "carrd.co", "sites.google.com", "forms.gle",
    }
)


def normalize_text(raw: str) -> str:
    """Normalize extracted text while preserving meaningful symbols and line breaks."""
    if not raw:
        return ""
    text = unicodedata.normalize("NFKC", raw)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    cleaned_chars = [
        ch for ch in text if ch in {"\n", "\t"} or unicodedata.category(ch) != "Cc"
    ]
    text = "".join(cleaned_chars)

    lines = [_HORIZONTAL_WS_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def _normalize_host_ascii(hostname: str) -> str:
    cleaned = hostname.strip().strip("[]").rstrip(".").lower()
    if not cleaned:
        return ""
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        pass
    try:
        return cleaned.encode("idna").decode("ascii")
    except UnicodeError:
        return cleaned


def canonicalize_url(
    raw_url: str,
    *,
    strip_tracking_params: bool = True,
    extra_strip_params: frozenset[str] = frozenset(),
) -> str:
    """Produce a deterministic canonical URL with punycode hosts and sorted query params."""
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme.lower()
    host = _normalize_host_ascii(parts.hostname or "")
    if not host:
        return raw_url.strip()

    try:
        port = parts.port
    except ValueError:
        port = None

    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    netloc = host
    if port is not None and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"

    path = _MULTI_SLASH_RE.sub("/", parts.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    strip_exact = (_TRACKING_PARAM_EXACT if strip_tracking_params else frozenset()) | extra_strip_params
    kept_params = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if key.lower() not in strip_exact
        and (not strip_tracking_params or not key.lower().startswith(_TRACKING_PARAM_PREFIXES))
    ]
    kept_params.sort()
    query = urlencode(kept_params, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


def extract_registrable_domain_hint(hostname: str) -> str:
    """Return a best-effort eTLD+1 domain (preserves IPs and shared-host subdomains).

    Examples:
      - `93.184.216.34` -> `93.184.216.34`
      - `careers.iitb.ac.in` -> `iitb.ac.in`
      - `company.com.evil.in` -> `evil.in`
      - `scam1.github.io` -> `scam1.github.io`
      - `www.example.org` -> `example.org`
    """
    cleaned = _normalize_host_ascii(hostname)
    if not cleaned:
        return ""
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        pass

    labels = cleaned.split(".")
    if len(labels) <= 2:
        return cleaned
    last_two = ".".join(labels[-2:])
    last_three = ".".join(labels[-3:]) if len(labels) >= 3 else cleaned

    if last_two in _SHARED_HOSTING_SUFFIXES:
        return last_three
    if last_three in _SHARED_HOSTING_SUFFIXES and len(labels) >= 4:
        return ".".join(labels[-4:])
    if last_two in _MULTIPART_SUFFIXES and len(labels) >= 3:
        return last_three
    return last_two
