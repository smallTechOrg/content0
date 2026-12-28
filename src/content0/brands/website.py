"""Same-site crawl with a colour and font-family harvest (A17). Static HTML and CSS only: no scripts run."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from collections import Counter
from typing import Any
from urllib.parse import unquote_plus, urldefrag, urljoin, urlsplit

from content0.brands import textio
from content0.clock import utc_now
from content0.providers.base import SourceContent, SourceError

MAX_STYLESHEETS = 6
MAX_HARVEST_COLORS = 24
MAX_HARVEST_FAMILIES = 12
_SKIPPED_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".json", ".xml", ".zip", ".mp4",
    ".mp3", ".mov", ".woff", ".woff2", ".ttf", ".otf", ".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
)
_GENERIC_FAMILIES = frozenset({
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif",
    "ui-monospace", "ui-rounded", "inherit", "initial", "unset", "revert", "emoji", "math", "fangsong",
    "-apple-system", "blinkmacsystemfont",
})

_LINK = re.compile(r"(?is)<a\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))")
_STYLE_BLOCK = re.compile(r"(?is)<style\b[^>]*>(.*?)</style\s*>")
_STYLE_ATTR = re.compile(r"(?is)\bstyle\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_LINK_TAG = re.compile(r"(?is)<link\b[^>]*>")
_ATTR = r"(?is)\b{name}\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))"
_DECLARATION = re.compile(r"(?is)([a-z-]+)\s*:\s*([^;{}]+)")
_HEX = re.compile(r"#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![0-9a-zA-Z_-])")
_CSS_COMMENT = re.compile(r"(?s)/\*.*?\*/")


def _attr(tag: str, name: str) -> str:
    match = re.search(_ATTR.format(name=name), tag)
    if not match:
        return ""
    return html_lib.unescape(next(group for group in match.groups() if group is not None)).strip()


def site_key(url: str) -> str:
    """Host without a leading ``www.``: what "same site" compares."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host.removeprefix("www.")


def same_site_links(page_url: str, html: str) -> list[str]:
    """Links of a page that stay on the same site, in document order, without fragments or duplicates."""
    site = site_key(page_url)
    found: dict[str, None] = {}
    for match in _LINK.finditer(html):
        href = html_lib.unescape(next(group for group in match.groups() if group is not None)).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        absolute, _fragment = urldefrag(urljoin(page_url, href))
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https") or site_key(absolute) != site:
            continue
        if parts.path.lower().endswith(_SKIPPED_EXTENSIONS):
            continue
        found.setdefault(absolute)
    return list(found)


def _normal_hex(raw: str) -> str:
    digits = raw.upper()
    if len(digits) in (3, 4):
        digits = "".join(ch * 2 for ch in digits[:3])
    return "#" + digits[:6]


class Harvest:
    """Counts colours (with the CSS property they were used in) and font families across pages."""

    def __init__(self) -> None:
        self.colors: Counter[str] = Counter()
        self.where: dict[str, Counter[str]] = {}
        self.families: Counter[str] = Counter()

    def add_css(self, css: str) -> None:
        css = _CSS_COMMENT.sub(" ", css)
        for prop, value in _DECLARATION.findall(css):
            prop = prop.lower()
            for raw in _HEX.findall(value):
                color = _normal_hex(raw)
                self.colors[color] += 1
                self.where.setdefault(color, Counter())[prop] += 1
            if prop == "font-family" or prop == "font":
                self._add_family(value, shorthand=prop == "font")

    def _add_family(self, value: str, *, shorthand: bool) -> None:
        if shorthand:
            # font: [style] [weight] size[/line-height] family[, family]
            match = re.search(r"(?:^|\s)\d[\d.]*(?:px|pt|pc|em|rem|ex|ch|%|vw|vh|vmin|vmax|cm|mm|in)"
                              r"(?:\s*/\s*[\w.%]+)?\s+(.+)$", value.strip(), re.I)
            if not match:
                return
            value = match.group(1)
        for part in value.split(","):
            name = re.sub(r"\s*!important\s*$", "", part.strip(), flags=re.I).strip().strip("\"'").strip()
            if not name or name.lower() in _GENERIC_FAMILIES or "(" in name or len(name) > 80:
                continue
            self.families[name] += 1
            return                                   # the first real family is the one in use

    def add_html(self, html: str) -> None:
        for block in _STYLE_BLOCK.findall(html):
            self.add_css(block)
        for double, single in _STYLE_ATTR.findall(html):
            self.add_css(html_lib.unescape(double or single))
        for tag in _LINK_TAG.findall(html):
            href = _attr(tag, "href")
            if "family=" in href:                    # hosted font style sheets name families in the address
                for family in re.findall(r"family=([^&:]+)", href):
                    for name in unquote_plus(family).split("|"):
                        if name.strip():
                            self.families[name.strip()] += 1

    def result(self, pages: list[str]) -> dict[str, Any]:
        colors = [
            {"hex": color, "count": count, "where": self.where[color].most_common(1)[0][0]}
            for color, count in self.colors.most_common(MAX_HARVEST_COLORS)
        ]
        families = [{"family": family, "count": count}
                    for family, count in self.families.most_common(MAX_HARVEST_FAMILIES)]
        return {"colors": colors, "font_families": families, "pages": pages}


def stylesheet_links(page_url: str, html: str) -> list[str]:
    links: dict[str, None] = {}
    for tag in _LINK_TAG.findall(html):
        if "stylesheet" not in _attr(tag, "rel").lower():
            continue
        href = _attr(tag, "href")
        if href:
            absolute = urljoin(page_url, href)
            if urlsplit(absolute).scheme in ("http", "https"):
                links.setdefault(absolute)
    return list(links)


def _is_html(content_type: str) -> bool:
    return content_type in ("", "text/html", "application/xhtml+xml")


async def crawl_website(url: str, *, max_pages: int) -> SourceContent:
    """Read the start page plus same-site links up to ``max_pages`` pages in all: text, and a harvest
    ``{"colors": [{hex, count, where}], "font_families": [{family, count}], "pages": [url]}``.

    Raises ``SourceError`` when the start page cannot be read; other pages that fail are left out."""
    max_pages = max(1, max_pages)
    start_url, body, content_type = await textio.safe_fetch(url)
    if not _is_html(content_type):
        raise SourceError("fetch_failed", "The start address is not a web page.")
    start_html = textio.decode_text(body)

    harvest = Harvest()
    queue: list[str] = same_site_links(start_url, start_html)
    seen: set[str] = {start_url.rstrip("/"), textio.check_url(url).rstrip("/")}
    pages: list[tuple[str, str, str]] = []           # (url, title, text)
    sheets: dict[str, None] = {}

    def take(page_url: str, html: str) -> None:
        harvest.add_html(html)
        for sheet in stylesheet_links(page_url, html):
            sheets.setdefault(sheet)
        text = textio.html_to_text(html)
        if text:
            pages.append((page_url, textio.html_title(html), text))

    take(start_url, start_html)
    fetched = 1
    while queue and fetched < max_pages:
        candidate = queue.pop(0)
        if candidate.rstrip("/") in seen:
            continue
        seen.add(candidate.rstrip("/"))
        try:
            final_url, page_body, page_type = await textio.safe_fetch(candidate)
        except SourceError:
            fetched += 1                              # a failed attempt still counts against the bound
            continue
        fetched += 1
        if site_key(final_url) != site_key(start_url) or not _is_html(page_type):
            continue
        if final_url.rstrip("/") != candidate.rstrip("/"):
            if final_url.rstrip("/") in seen:
                continue
            seen.add(final_url.rstrip("/"))
        page_html = textio.decode_text(page_body)
        take(final_url, page_html)
        for link in same_site_links(final_url, page_html):
            if link.rstrip("/") not in seen and link not in queue:
                queue.append(link)

    for sheet in list(sheets)[:MAX_STYLESHEETS]:
        try:
            _final, css_body, _type = await textio.safe_fetch(sheet)
        except SourceError:
            continue
        harvest.add_css(textio.decode_text(css_body))

    parts = [f"## {title or page_url}\n{page_url}\n\n{text}" for page_url, title, text in pages]
    text = "\n\n".join(parts)[: textio.MAX_TEXT_CHARS]
    if sum(len(page_text) for _u, _t, page_text in pages) < textio.MIN_PAGE_CHARS:
        raise SourceError("fetch_failed",
                          "The site had almost no readable text (it may need JavaScript or a login).")
    title = pages[0][1] or site_key(start_url)
    return SourceContent(title=title, text=text, content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                         harvest=harvest.result([page_url for page_url, _t, _x in pages]), fetched_at=utc_now())
