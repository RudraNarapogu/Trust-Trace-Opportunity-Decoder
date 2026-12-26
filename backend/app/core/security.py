"""URL safety and SSRF protection utilities.

Pure standard-library module so it can be reused by API handlers, background
workers, and CLI tools without importing FastAPI.
"""

from collections.abc import Callable
from dataclasses import dataclass
import ipaddress
import re
import socket
from urllib.parse import urlparse

DEFAULT_ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})
DEFAULT_ALLOWED_PORTS: frozenset[int] = frozenset({80, 443})

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
# Non-canonical IPv4 literals accepted by some OS resolvers (e.g. 127.1, 0x7f000001, 2130706433).
_NUMERIC_IPV4_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)$")

_BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_HOSTNAME_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".internal",
    ".home.arpa",
)
_EXTRA_BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),     # Carrier-grade NAT (RFC 6598)
    ipaddress.ip_network("198.18.0.0/15"),     # Benchmarking (RFC 2544)
    ipaddress.ip_network("169.254.0.0/16"),    # IPv4 link-local & cloud metadata
    ipaddress.ip_network("fe80::/10"),         # IPv6 link-local
    ipaddress.ip_network("fd00:ec2::/32"),     # AWS IPv6 metadata range
)

HostResolver = Callable[[str, int], list[str]]


class SSRFValidationError(ValueError):
    """Raised when a URL fails SSRF or syntax validation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ValidatedURL:
    """Result of validating a URL prior to network fetch."""

    url: str
    scheme: str
    hostname: str
    port: int
    resolved_ips: tuple[str, ...]


def normalize_hostname(hostname: str) -> str:
    """Lowercase, strip brackets/trailing dot, and convert IDN to ASCII punycode."""
    cleaned = hostname.strip().strip("[]").rstrip(".").lower()
    if not cleaned:
        raise SSRFValidationError("EMPTY_HOST", "URL must include a hostname.")
    try:
        ipaddress.ip_address(cleaned)
        return cleaned
    except ValueError:
        pass
    try:
        return cleaned.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise SSRFValidationError("INVALID_HOST", f"Invalid hostname: {hostname!r}") from exc


def parse_noncanonical_ipv4(hostname: str) -> ipaddress.IPv4Address | None:
    """Parse shorthand/decimal/octal/hex IPv4 forms (e.g. `127.1`, `2130706433`, `0x7f000001`)."""
    parts = hostname.split(".")
    if not (1 <= len(parts) <= 4):
        return None
    if not all(_NUMERIC_IPV4_PART_RE.match(part) for part in parts):
        return None

    values: list[int] = []
    for part in parts:
        try:
            if part.lower().startswith("0x"):
                val = int(part, 16)
            elif len(part) > 1 and part.startswith("0"):
                val = int(part, 8)
            else:
                val = int(part, 10)
        except ValueError:
            return None
        if val < 0:
            return None
        values.append(val)

    # inet_aton semantics: last part fills remaining octets.
    for val in values[:-1]:
        if val > 255:
            return None

    remaining_bits = (5 - len(values)) * 8
    max_last = (1 << remaining_bits) - 1
    if values[-1] > max_last:
        return None

    addr_int = 0
    for val in values[:-1]:
        addr_int = (addr_int << 8) | val
    addr_int = (addr_int << remaining_bits) | values[-1]
    return ipaddress.IPv4Address(addr_int)


def is_blocked_ip(ip_value: str) -> bool:
    """Return True if an IP address is non-public or targets internal/metadata space."""
    try:
        ip_obj = ipaddress.ip_address(ip_value)
    except ValueError:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    ):
        return True

    return any(ip_obj in network for network in _EXTRA_BLOCKED_NETWORKS)


def _is_blocked_hostname(hostname: str) -> bool:
    if hostname in _BLOCKED_HOSTNAMES:
        return True
    return any(hostname.endswith(suffix) for suffix in _BLOCKED_HOSTNAME_SUFFIXES)


def default_dns_resolver(hostname: str, port: int) -> list[str]:
    """Resolve a hostname to unique IP strings via the OS resolver."""
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        ip_str = str(info[4][0])
        if ip_str not in seen:
            seen.add(ip_str)
            ips.append(ip_str)
    return ips


def validate_url_syntax(
    raw_url: str,
    *,
    allowed_schemes: frozenset[str] = DEFAULT_ALLOWED_SCHEMES,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
) -> tuple[str, str, str, int]:
    """Validate URL scheme, control chars, credentials, host, port, and IP literals.

    Does NOT perform DNS lookup, so it is safe to run synchronously in HTTP
    submission endpoints.
    """
    if _CONTROL_CHAR_RE.search(raw_url):
        raise SSRFValidationError(
            "INVALID_URL_CHARACTERS",
            "URL must not contain control characters (e.g. CR/LF/TAB).",
        )

    cleaned = raw_url.strip()
    if not cleaned:
        raise SSRFValidationError("EMPTY_URL", "URL must not be empty.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in allowed_schemes:
        raise SSRFValidationError(
            "DISALLOWED_SCHEME",
            f"URL scheme '{scheme or '(none)'}' is not allowed.",
        )

    if parsed.username is not None or parsed.password is not None:
        raise SSRFValidationError(
            "EMBEDDED_CREDENTIALS",
            "URLs containing embedded credentials are not allowed.",
        )

    if not parsed.hostname:
        raise SSRFValidationError("EMPTY_HOST", "URL must include a hostname.")

    hostname = normalize_hostname(parsed.hostname)
    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise SSRFValidationError("INVALID_PORT", "URL contains an invalid port.") from exc

    port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
    if port not in allowed_ports:
        raise SSRFValidationError(
            "DISALLOWED_PORT",
            f"Port {port} is not allowed.",
        )

    if _is_blocked_hostname(hostname):
        raise SSRFValidationError(
            "BLOCKED_HOST",
            f"Host '{hostname}' is not permitted.",
        )

    # Check canonical IPv4/IPv6 literals.
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        # Also catch shorthand, decimal, octal, and hex IPv4 representations.
        noncanonical_ip = parse_noncanonical_ipv4(hostname)
        if noncanonical_ip is not None:
            if is_blocked_ip(str(noncanonical_ip)):
                raise SSRFValidationError(
                    "BLOCKED_IP",
                    f"IP address '{noncanonical_ip}' is not permitted.",
                )
    else:
        if is_blocked_ip(hostname):
            raise SSRFValidationError(
                "BLOCKED_IP",
                f"IP address '{hostname}' is not permitted.",
            )

    return cleaned, scheme, hostname, port


def validate_safe_url(
    raw_url: str,
    *,
    allowed_schemes: frozenset[str] = DEFAULT_ALLOWED_SCHEMES,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
    resolver: HostResolver = default_dns_resolver,
) -> ValidatedURL:
    """Validate URL syntax AND confirm every resolved DNS address is public."""
    cleaned, scheme, hostname, port = validate_url_syntax(
        raw_url,
        allowed_schemes=allowed_schemes,
        allowed_ports=allowed_ports,
    )

    noncanonical_ip = parse_noncanonical_ipv4(hostname)
    try:
        ipaddress.ip_address(hostname)
        resolved = [hostname]
    except ValueError:
        if noncanonical_ip is not None:
            resolved = [str(noncanonical_ip)]
        else:
            try:
                resolved = resolver(hostname, port)
            except OSError as exc:
                raise SSRFValidationError(
                    "DNS_RESOLUTION_FAILED",
                    f"Could not resolve hostname '{hostname}'.",
                ) from exc

    if not resolved:
        raise SSRFValidationError(
            "DNS_NO_RECORDS",
            f"No IP records found for hostname '{hostname}'.",
        )

    for ip_str in resolved:
        if is_blocked_ip(ip_str):
            raise SSRFValidationError(
                "BLOCKED_IP",
                f"Host '{hostname}' resolved to a blocked IP address.",
            )

    return ValidatedURL(
        url=cleaned,
        scheme=scheme,
        hostname=hostname,
        port=port,
        resolved_ips=tuple(resolved),
    )
