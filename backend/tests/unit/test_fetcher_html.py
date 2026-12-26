"""Expanded offline tests for SafeURLFetcher and HTML extraction."""

import httpx
import pytest

from app.core.security import SSRFValidationError
from app.services.extraction.html import extract_html_content
from app.services.ingestion.fetcher import SafeURLFetcher


def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def test_fetch_follows_safe_redirect_records_hops_and_downgrade() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://example.org/start":
            return httpx.Response(301, headers={"Location": "http://example.org/final?utm_source=test"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html><head><title>AI Intern</title><meta http-equiv='refresh' content='5;url=/alt'></head><body><script>evil()</script><p>Stipend: INR 20,000</p><a href='/apply'>Apply</a></body></html>",
        )

    page = SafeURLFetcher(
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    ).fetch("https://example.org/start")

    assert page.is_success is True
    assert page.https_downgraded is True
    assert page.redirect_hops[0].status_code == 301
    assert page.redirect_hops[0].downgraded_https_to_http is True
    assert page.canonical_url == "http://example.org/final"

    extracted = extract_html_content(page.body_bytes, base_url=page.final_url, charset=page.charset)
    assert extracted.title == "AI Intern"
    assert "AI Intern" not in extracted.text
    assert "evil()" not in extracted.text
    assert extracted.meta_refresh_url == "http://example.org/alt"
    assert "https://example.org/apply" not in extracted.links
    assert "http://example.org/apply" in extracted.links


def test_fetch_blocks_protocol_relative_ssrf_redirect() -> None:
    fetcher = SafeURLFetcher(
        resolver=_public_resolver,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(302, headers={"Location": "//169.254.169.254/latest/meta-data/"})
        ),
    )
    with pytest.raises(SSRFValidationError) as exc_info:
        fetcher.fetch("https://example.org/bounce")
    assert exc_info.value.code == "BLOCKED_IP"


def test_fetch_blocks_missing_location_and_too_many_redirects() -> None:
    missing_loc = SafeURLFetcher(
        resolver=_public_resolver,
        transport=httpx.MockTransport(lambda _r: httpx.Response(302)),
    )
    with pytest.raises(SSRFValidationError) as exc_info:
        missing_loc.fetch("https://example.org/no-loc")
    assert exc_info.value.code == "INVALID_REDIRECT"

    too_many = SafeURLFetcher(
        max_redirects=2,
        resolver=_public_resolver,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(302, headers={"Location": f"/step-{int(r.url.path.split('-')[-1]) + 1}"})
        ),
    )
    with pytest.raises(SSRFValidationError) as exc_info:
        too_many.fetch("https://example.org/step-0")
    assert exc_info.value.code == "TOO_MANY_REDIRECTS"


def test_fetch_blocks_missing_content_type_and_enforces_byte_cap() -> None:
    no_ct = SafeURLFetcher(
        resolver=_public_resolver,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=b"hello")),
    )
    with pytest.raises(SSRFValidationError) as exc_info:
        no_ct.fetch("https://example.org/no-ct")
    assert exc_info.value.code == "MISSING_CONTENT_TYPE"

    big = SafeURLFetcher(
        max_bytes=100,
        resolver=_public_resolver,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, headers={"content-type": "text/plain"}, content=b"A" * 500)
        ),
    ).fetch("https://example.org/big")
    assert len(big.body_bytes) == 100
    assert big.truncated is True


def test_html_charset_and_max_links() -> None:
    body = "<html><head><meta charset='iso-8859-1'></head><body><p>caf\xe9</p><a href='/1'>1</a><a href='/2'>2</a><a href='/3'>3</a></body></html>".encode("iso-8859-1")
    extracted = extract_html_content(body, base_url="https://example.org", max_links=2)
    assert "café" in extracted.text
    assert len(extracted.links) == 2
