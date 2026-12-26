"""Expanded unit tests for URL safety and SSRF protection (pure stdlib)."""

import pytest

from app.core.security import (
    SSRFValidationError,
    is_blocked_ip,
    normalize_hostname,
    parse_noncanonical_ipv4,
    validate_safe_url,
    validate_url_syntax,
)


def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "ip_value",
    [
        "127.0.0.1",
        "::1",
        "0.0.0.0",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "100.64.0.1",
        "198.18.0.1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "fe80::1",
        "fd00:ec2::254",
        "224.0.0.1",
        "not-an-ip",
    ],
)
def test_blocked_ips(ip_value: str) -> None:
    assert is_blocked_ip(ip_value) is True


@pytest.mark.parametrize("ip_value", ["93.184.216.34", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"])
def test_public_ips_allowed(ip_value: str) -> None:
    assert is_blocked_ip(ip_value) is False


def test_normalize_hostname_punycode() -> None:
    assert normalize_hostname("Example.ORG.") == "example.org"
    assert normalize_hostname("bücher.example") == "xn--bcher-kva.example"


def test_parse_noncanonical_ipv4() -> None:
    assert str(parse_noncanonical_ipv4("127.1")) == "127.0.0.1"
    assert str(parse_noncanonical_ipv4("2130706433")) == "127.0.0.1"
    assert str(parse_noncanonical_ipv4("0x7f000001")) == "127.0.0.1"
    assert str(parse_noncanonical_ipv4("0177.0.0.1")) == "127.0.0.1"
    assert parse_noncanonical_ipv4("example.org") is None


@pytest.mark.parametrize(
    ("bad_url", "expected_code"),
    [
        ("", "EMPTY_URL"),
        ("http://example.org/a\r\nX-Injected: 1", "INVALID_URL_CHARACTERS"),
        ("http://example.org/a\tpath", "INVALID_URL_CHARACTERS"),
        ("ftp://example.org/file", "DISALLOWED_SCHEME"),
        ("javascript:alert(1)", "DISALLOWED_SCHEME"),
        ("https://user:pass@example.org", "EMBEDDED_CREDENTIALS"),
        ("http://example.org:8080/admin", "DISALLOWED_PORT"),
        ("http://localhost/health", "BLOCKED_HOST"),
        ("http://sub.localhost/test", "BLOCKED_HOST"),
        ("http://metadata.google.internal/computeMetadata/v1/", "BLOCKED_HOST"),
        ("http://127.0.0.1/", "BLOCKED_IP"),
        ("http://127.1/", "BLOCKED_IP"),
        ("http://2130706433/", "BLOCKED_IP"),
        ("http://0x7f000001/", "BLOCKED_IP"),
        ("http://[::1]/", "BLOCKED_IP"),
        ("http://169.254.169.254/latest/meta-data/", "BLOCKED_IP"),
        ("http://[::ffff:127.0.0.1]/", "BLOCKED_IP"),
    ],
)
def test_validate_url_syntax_rejects_unsafe(bad_url: str, expected_code: str) -> None:
    with pytest.raises(SSRFValidationError) as exc_info:
        validate_url_syntax(bad_url)
    assert exc_info.value.code == expected_code


def test_validate_safe_url_blocks_mixed_dns_and_errors() -> None:
    with pytest.raises(SSRFValidationError) as exc_info:
        validate_safe_url("https://example.org/", resolver=lambda _h, _p: ["93.184.216.34", "10.0.0.2"])
    assert exc_info.value.code == "BLOCKED_IP"

    with pytest.raises(SSRFValidationError) as exc_info:
        validate_safe_url("https://example.org/", resolver=lambda _h, _p: [])
    assert exc_info.value.code == "DNS_NO_RECORDS"

    def fail_dns(_h: str, _p: int) -> list[str]:
        raise OSError("nxdomain")

    with pytest.raises(SSRFValidationError) as exc_info:
        validate_safe_url("https://example.org/", resolver=fail_dns)
    assert exc_info.value.code == "DNS_RESOLUTION_FAILED"


def test_validate_safe_url_accepts_public_host() -> None:
    result = validate_safe_url("https://example.org/internship", resolver=_public_resolver)
    assert result.hostname == "example.org"
    assert result.port == 443
    assert result.resolved_ips == ("93.184.216.34",)
