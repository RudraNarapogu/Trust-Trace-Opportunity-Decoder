"""Expanded unit tests for text normalization, URL canonicalization, and domain hints."""

from app.services.normalization.text import (
    canonicalize_url,
    extract_registrable_domain_hint,
    normalize_text,
)


def test_normalize_text_strips_zero_width_and_collapses_whitespace() -> None:
    raw = "  Stipend:\u200b  ₹30,000/month\r\n\r\n\r\n\r\nDeadline:   31 Jan 2027\ufeff  "
    assert normalize_text(raw) == "Stipend: ₹30,000/month\n\nDeadline: 31 Jan 2027"
    assert normalize_text("   \t\n  ") == ""


def test_canonicalize_url_punycode_slashes_and_tracking() -> None:
    url = "HTTPS://Example.ORG:443//internships//ai/?utm_source=wa&b=2&a=1&fbclid=xyz#apply"
    assert canonicalize_url(url) == "https://example.org/internships/ai?a=1&b=2"
    assert canonicalize_url("https://bücher.example/a") == canonicalize_url("https://xn--bcher-kva.example/a")


def test_registrable_domain_hint_ips_cctlds_and_shared_hosts() -> None:
    assert extract_registrable_domain_hint("93.184.216.34") == "93.184.216.34"
    assert extract_registrable_domain_hint("::1") == "::1"
    assert extract_registrable_domain_hint("careers.iitb.ac.in") == "iitb.ac.in"
    assert extract_registrable_domain_hint("internships.gov.in") == "internships.gov.in"
    assert extract_registrable_domain_hint("company.com.evil.in") == "evil.in"
    assert extract_registrable_domain_hint("scam1.github.io") == "scam1.github.io"
    assert extract_registrable_domain_hint("www.example.org") == "example.org"
