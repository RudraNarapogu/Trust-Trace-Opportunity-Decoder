"""Untrusted HTML parsing and readable text extraction.

Uses BeautifulSoup when available and falls back to Python's stdlib HTMLParser.
Never executes JavaScript or external resources.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
from urllib.parse import urljoin

from app.services.normalization.text import normalize_text

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - optional fallback for minimal installs
    BeautifulSoup = None  # type: ignore[assignment]

_STRIP_TAGS: frozenset[str] = frozenset(
    {"script", "style", "noscript", "svg", "iframe", "template", "object", "embed", "head"}
)
_META_CHARSET_RE = re.compile(rb"charset=['\"]?\s*([a-zA-Z0-9._-]+)", re.IGNORECASE)
_META_REFRESH_URL_RE = re.compile(r"url\s*=\s*['\"]?([^'\";\s]+)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ExtractedHTML:
    """Structured content extracted from a fetched HTML document."""

    title: str | None
    description: str | None
    canonical_url: str | None
    text: str
    links: tuple[str, ...] = field(default_factory=tuple)
    meta_refresh_url: str | None = None


def _decode_html(html_bytes: bytes | str, declared_charset: str | None) -> str:
    if isinstance(html_bytes, str):
        return html_bytes

    candidates: list[str] = []
    if declared_charset:
        candidates.append(declared_charset)
    match = _META_CHARSET_RE.search(html_bytes[:4096])
    if match:
        candidates.append(match.group(1).decode("ascii", errors="ignore"))
    candidates.append("utf-8")

    for encoding in candidates:
        try:
            return html_bytes.decode(encoding, errors="replace")
        except LookupError:
            continue
    return html_bytes.decode("utf-8", errors="replace")


def _compact_lines(text: str) -> str:
    """Collapse empty gaps between individual extracted HTML blocks cleanly."""
    lines = [line.strip() for line in normalize_text(text).split("\n") if line.strip()]
    return "\n".join(lines)


class _StdlibHTMLExtractor(HTMLParser):
    """Lightweight stdlib HTML text/metadata extractor fallback."""

    def __init__(self, base_url: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self._base_url = base_url
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._text_parts: list[str] = []
        self.description: str | None = None
        self.canonical_url: str | None = None
        self.meta_refresh_url: str | None = None
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if lower == "head":
            self._skip_depth += 1
            return
        if lower == "title":
            self._in_title = True
            return
        if lower == "meta":
            name = attr_map.get("name", "").lower()
            http_equiv = attr_map.get("http-equiv", "").lower()
            content = attr_map.get("content", "").strip()
            if name == "description" and content and not self.description:
                self.description = content
            elif http_equiv == "refresh" and content and not self.meta_refresh_url:
                match = _META_REFRESH_URL_RE.search(content)
                if match:
                    target = match.group(1)
                    self.meta_refresh_url = urljoin(self._base_url, target) if self._base_url else target
            return
        if lower == "link" and "canonical" in attr_map.get("rel", "").lower():
            href = attr_map.get("href", "").strip()
            if href and not self.canonical_url:
                self.canonical_url = urljoin(self._base_url, href) if self._base_url else href
            return
        if lower in _STRIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if lower == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("javascript:", "mailto:", "tel:", "#")):
                resolved = urljoin(self._base_url, href) if self._base_url else href
                self.links.append(resolved)
        elif lower in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "title":
            self._in_title = False
            return
        if lower in _STRIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if lower in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        self._text_parts.append(data)

    @property
    def title(self) -> str | None:
        cleaned = normalize_text(" ".join(self._title_parts))
        return cleaned or None

    @property
    def text(self) -> str:
        return _compact_lines("".join(self._text_parts))


def extract_html_content(
    html_bytes: bytes | str,
    *,
    base_url: str | None = None,
    charset: str | None = None,
    max_links: int = 100,
) -> ExtractedHTML:
    """Extract normalized readable text, metadata, and links from untrusted HTML."""
    raw_html = _decode_html(html_bytes, charset)

    if BeautifulSoup is None:
        parser = _StdlibHTMLExtractor(base_url)
        parser.feed(raw_html)
        parser.close()
        deduped_links = tuple(dict.fromkeys(parser.links))[:max_links]
        return ExtractedHTML(
            title=parser.title,
            description=normalize_text(parser.description) if parser.description else None,
            canonical_url=parser.canonical_url,
            text=parser.text,
            links=deduped_links,
            meta_refresh_url=parser.meta_refresh_url,
        )

    soup = BeautifulSoup(raw_html, "html.parser")

    title_text = normalize_text(soup.title.get_text(" ", strip=True)) if soup.title else ""

    description: str | None = None
    meta_desc = soup.find(
        "meta",
        attrs={"name": lambda v: isinstance(v, str) and v.lower() == "description"},
    )
    if meta_desc and meta_desc.get("content"):
        cleaned_desc = normalize_text(str(meta_desc["content"]))
        description = cleaned_desc or None

    meta_refresh_url: str | None = None
    meta_refresh = soup.find(
        "meta",
        attrs={"http-equiv": lambda v: isinstance(v, str) and v.lower() == "refresh"},
    )
    if meta_refresh and meta_refresh.get("content"):
        match = _META_REFRESH_URL_RE.search(str(meta_refresh["content"]))
        if match:
            target = match.group(1)
            meta_refresh_url = urljoin(base_url, target) if base_url else target

    canonical_url: str | None = None
    canon_tag = soup.find(
        "link",
        attrs={
            "rel": lambda v: v
            and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]
        },
    )
    if canon_tag and canon_tag.get("href"):
        href = str(canon_tag["href"]).strip()
        canonical_url = urljoin(base_url, href) if base_url else href

    for tag in soup(list(_STRIP_TAGS)):
        tag.decompose()

    links: list[str] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        resolved = urljoin(base_url, href) if base_url else href
        if resolved not in seen_links:
            seen_links.add(resolved)
            links.append(resolved)
        if len(links) >= max_links:
            break

    text = _compact_lines(soup.get_text("\n"))
    return ExtractedHTML(
        title=title_text or None,
        description=description,
        canonical_url=canonical_url,
        text=text,
        links=tuple(links),
        meta_refresh_url=meta_refresh_url,
    )
