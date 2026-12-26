"""SSRF-hardened HTTP fetcher with manual per-hop redirect validation and size caps."""

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.security import (
    HostResolver,
    SSRFValidationError,
    default_dns_resolver,
    validate_safe_url,
)
from app.services.normalization.text import canonicalize_url, extract_registrable_domain_hint

ALLOWED_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "text/html",
        "text/plain",
        "application/xhtml+xml",
    }
)
REDIRECT_STATUS_CODES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


@dataclass(frozen=True, slots=True)
class RedirectHop:
    """Detailed record for a single HTTP redirect step."""

    from_url: str
    status_code: int
    to_url: str
    downgraded_https_to_http: bool = False


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """Result of safely retrieving an external webpage."""

    requested_url: str
    final_url: str
    canonical_url: str
    domain: str
    http_status: int
    content_type: str
    charset: str | None
    body_bytes: bytes
    redirect_chain: tuple[str, ...]
    redirect_hops: tuple[RedirectHop, ...]
    resolved_ips: tuple[str, ...]
    truncated: bool = False
    https_downgraded: bool = False

    @property
    def is_success(self) -> bool:
        return 200 <= self.http_status < 300


def _parse_content_type(header_value: str) -> tuple[str, str | None]:
    parts = [p.strip() for p in header_value.split(";") if p.strip()]
    media_type = parts[0].lower() if parts else ""
    charset: str | None = None
    for part in parts[1:]:
        if "=" in part:
            key, value = part.split("=", 1)
            if key.strip().lower() == "charset":
                charset = value.strip().strip('"').strip("'") or None
                break
    return media_type, charset


class SafeURLFetcher:
    """Fetches external web pages with per-hop SSRF validation and resource limits.

    Note: To completely eliminate TOCTOU DNS rebinding against hostile TTL=0 DNS
    servers in production, pair this fetcher with a custom socket/proxy egress
    policy that pins resolved IPs or blocks RFC1918/metadata at the network layer.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_redirects: int = 5,
        max_bytes: int = 2 * 1024 * 1024,
        allow_missing_content_type: bool = False,
        user_agent: str = "TrustTraceBot/0.1 (+https://github.com/trusttrace)",
        allowed_content_types: frozenset[str] = ALLOWED_CONTENT_TYPES,
        resolver: HostResolver = default_dns_resolver,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._timeout = httpx.Timeout(
            connect=min(5.0, timeout_seconds),
            read=timeout_seconds,
            write=min(5.0, timeout_seconds),
            pool=min(5.0, timeout_seconds),
        )
        self._max_redirects = max_redirects
        self._max_bytes = max_bytes
        self._allow_missing_content_type = allow_missing_content_type
        self._user_agent = user_agent
        self._allowed_content_types = allowed_content_types
        self._resolver = resolver
        self._transport = transport

    def fetch(self, raw_url: str) -> FetchedPage:
        current_url = raw_url.strip()
        redirect_chain: list[str] = []
        redirect_hops: list[RedirectHop] = []
        visited: set[str] = set()
        https_downgraded = False

        with httpx.Client(
            follow_redirects=False,
            timeout=self._timeout,
            headers={
                "User-Agent": self._user_agent,
                "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1",
            },
            transport=self._transport,
        ) as client:
            for hop in range(self._max_redirects + 1):
                validated = validate_safe_url(current_url, resolver=self._resolver)
                if validated.url in visited:
                    raise SSRFValidationError(
                        "REDIRECT_LOOP",
                        f"Detected redirect loop at '{validated.url}'.",
                    )
                visited.add(validated.url)

                with client.stream("GET", validated.url) as response:
                    status_code = response.status_code

                    if status_code in REDIRECT_STATUS_CODES:
                        location = response.headers.get("location")
                        if not location:
                            raise SSRFValidationError(
                                "INVALID_REDIRECT",
                                f"Redirect response ({status_code}) missing Location header.",
                            )
                        if hop >= self._max_redirects:
                            raise SSRFValidationError(
                                "TOO_MANY_REDIRECTS",
                                f"Exceeded maximum redirect limit of {self._max_redirects}.",
                            )
                        next_url = urljoin(validated.url, location.strip())
                        next_scheme = urlsplit(next_url).scheme.lower()
                        downgraded = validated.scheme == "https" and next_scheme == "http"
                        if downgraded:
                            https_downgraded = True

                        redirect_chain.append(validated.url)
                        redirect_hops.append(
                            RedirectHop(
                                from_url=validated.url,
                                status_code=status_code,
                                to_url=next_url,
                                downgraded_https_to_http=downgraded,
                            )
                        )
                        current_url = next_url
                        continue

                    media_type, charset = _parse_content_type(
                        response.headers.get("content-type", "")
                    )
                    if not media_type:
                        if not self._allow_missing_content_type:
                            raise SSRFValidationError(
                                "MISSING_CONTENT_TYPE",
                                "Response is missing a Content-Type header.",
                            )
                    elif media_type not in self._allowed_content_types:
                        raise SSRFValidationError(
                            "UNSUPPORTED_CONTENT_TYPE",
                            f"Content type '{media_type}' is not supported for web extraction.",
                        )

                    chunks: list[bytes] = []
                    total_bytes = 0
                    truncated = False
                    for chunk in response.iter_bytes():
                        if not chunk:
                            continue
                        remaining = self._max_bytes - total_bytes
                        if len(chunk) > remaining:
                            chunks.append(chunk[:remaining])
                            total_bytes = self._max_bytes
                            truncated = True
                            break
                        chunks.append(chunk)
                        total_bytes += len(chunk)

                    final_url = validated.url
                    domain = extract_registrable_domain_hint(validated.hostname)
                    return FetchedPage(
                        requested_url=raw_url.strip(),
                        final_url=final_url,
                        canonical_url=canonicalize_url(final_url),
                        domain=domain,
                        http_status=status_code,
                        content_type=media_type or "unknown",
                        charset=charset,
                        body_bytes=b"".join(chunks),
                        redirect_chain=tuple(redirect_chain),
                        redirect_hops=tuple(redirect_hops),
                        resolved_ips=validated.resolved_ips,
                        truncated=truncated,
                        https_downgraded=https_downgraded,
                    )

        raise SSRFValidationError(
            "TOO_MANY_REDIRECTS",
            f"Exceeded maximum redirect limit of {self._max_redirects}.",
        )
