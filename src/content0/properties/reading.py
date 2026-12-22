"""Reading a website or blog property (A47): its RSS or Atom feed, its sitemap, or pages given by hand.

Every request goes through ``brands.textio.safe_fetch`` (http and https only, each redirect re-checked, private
and local addresses refused, 15 s, 5 MB), so a property can never make content0 read its own network. Static
content only: no script runs, and no network's API is ever called. Parsing is pure and tested on fixtures.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

from content0.agent.batching import gather_limited
from content0.brands import textio
from content0.brands.website import site_key
from content0.providers.base import SourceError

MAX_ITEMS = 200                     # per property (A47)
MAX_CHILD_SITEMAPS = 5
FETCH_PARALLEL = 4
FULL_TEXT_BELOW = 1_000             # a feed entry shorter than this is read from its page when that page is new
NO_SOURCE = ("No feed or sitemap was found at this address.",
             "Give the feed address, or add the pages by hand.")

_FEED_LINK = re.compile(r"(?is)<link\b[^>]*>")
_CDATA = re.compile(rb"(?s)<!\[CDATA\[.*?\]\]>")
_ATTR = r"(?is)\b{name}\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))"


@dataclass
class Entry:
    """One item as read: what the property's item row is made from."""

    url: str | None
    title: str
    published_at: dt.datetime | None
    text: str
    origin: str                                       # feed | sitemap | link
    categories: list[str] = field(default_factory=list)


@dataclass
class ReadOutcome:
    entries: list[Entry]
    unchanged_urls: list[str] = field(default_factory=list)   # known pages the sitemap says did not change
    skipped: int = 0                                           # pages that could not be read (left out)
    source: str = ""                                           # what was read: "feed", "sitemap", "links"


# --- pure parsing ------------------------------------------------------------------------------------------

def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _xml_root(body: bytes) -> ET.Element | None:
    """The root element, or None when the body is not XML. Documents with a DTD are refused (no entity
    expansion is ever needed for a feed or a sitemap). The whole body is scanned, outside CDATA sections (a
    post's HTML may carry its own doctype there), so a long comment or whitespace prolog cannot hide one."""
    outside_cdata = _CDATA.sub(b"", body).lower()
    if b"<!doctype" in outside_cdata or b"<!entity" in outside_cdata:
        return None
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        return None


def parse_date(value: str | None) -> dt.datetime | None:
    """RFC 822 (RSS) or ISO 8601 (Atom, sitemaps) as an aware UTC instant; a bare date is midnight UTC."""
    if not value or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        try:
            parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = dt.datetime.combine(dt.date.fromisoformat(text[:10]), dt.time())
            except ValueError:
                return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _child(element: ET.Element, *names: str) -> ET.Element | None:
    for child in element:
        if _local(child.tag) in names:
            return child
    return None


def _text_of(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return "".join(element.itertext()).strip()


def _readable(raw: str) -> str:
    """Feed content is HTML (escaped or not): its readable text."""
    if "<" in raw and ">" in raw:
        return textio.html_to_text(raw)
    return re.sub(r"[ \t]+", " ", raw).strip()[: textio.MAX_TEXT_CHARS]


def is_feed(body: bytes) -> bool:
    root = _xml_root(body)
    return root is not None and _local(root.tag) in ("rss", "feed", "rdf")


def parse_feed(body: bytes, base_url: str) -> list[Entry]:
    """The entries of an RSS 2.0, RSS 1.0 or Atom feed, in feed order. Raises ``SourceError`` when the body
    is not a feed."""
    root = _xml_root(body)
    if root is None or _local(root.tag) not in ("rss", "feed", "rdf"):
        raise SourceError("fetch_failed", "The feed address does not hold an RSS or Atom feed.")
    entries: list[Entry] = []
    for node in root.iter():
        name = _local(node.tag)
        if name == "item":
            link = _text_of(_child(node, "link")) or _text_of(_child(node, "guid"))
            raw = _text_of(_child(node, "encoded")) or _text_of(_child(node, "description"))
            date = _text_of(_child(node, "pubdate")) or _text_of(_child(node, "date"))
            categories = [_text_of(child) for child in node if _local(child.tag) in ("category", "subject")]
        elif name == "entry":
            link = ""
            for child in node:
                if _local(child.tag) == "link" and child.get("rel", "alternate") == "alternate" and child.get("href"):
                    link = child.get("href", "")
                    break
            raw = _text_of(_child(node, "content")) or _text_of(_child(node, "summary"))
            date = _text_of(_child(node, "published")) or _text_of(_child(node, "updated"))
            categories = [child.get("term", "") or _text_of(child) for child in node if _local(child.tag) == "category"]
        else:
            continue
        url = urljoin(base_url, link.strip()) if link.strip() else None
        if url and urlsplit(url).scheme not in ("http", "https"):
            url = None
        title = " ".join(_text_of(_child(node, "title")).split())[:300]
        text = _readable(raw)
        if not (title or text):
            continue
        entries.append(Entry(url=url, title=title or (url or "Untitled"), published_at=parse_date(date), text=text,
                             origin="feed", categories=[c for c in categories if c]))
    return entries


@dataclass
class Sitemap:
    pages: list[tuple[str, dt.datetime | None]]       # (url, lastmod)
    children: list[str]                                # nested sitemaps (a sitemap index)


def parse_sitemap(body: bytes) -> Sitemap:
    """The pages (with ``lastmod``) of a sitemap, or the child sitemaps of a sitemap index. Raises
    ``SourceError`` when the body is not a sitemap."""
    root = _xml_root(body)
    if root is None or _local(root.tag) not in ("urlset", "sitemapindex"):
        raise SourceError("fetch_failed", "The sitemap could not be read.")
    pages: list[tuple[str, dt.datetime | None]] = []
    children: list[str] = []
    for node in root:
        name = _local(node.tag)
        location = _text_of(_child(node, "loc"))
        if not location:
            continue
        if name == "url":
            pages.append((location, parse_date(_text_of(_child(node, "lastmod")))))
        elif name == "sitemap":
            children.append(location)
    return Sitemap(pages=pages, children=children)


def _attr(tag: str, name: str) -> str:
    match = re.search(_ATTR.format(name=name), tag)
    if not match:
        return ""
    return next(group for group in match.groups() if group is not None).strip()


def discover_feed(html: str, page_url: str) -> str | None:
    """The address of the RSS or Atom feed a page announces (``<link rel="alternate" type="…rss+xml">``)."""
    for tag in _FEED_LINK.findall(html):
        if "alternate" not in _attr(tag, "rel").lower():
            continue
        kind = _attr(tag, "type").lower()
        href = _attr(tag, "href")
        if href and kind in ("application/rss+xml", "application/atom+xml", "application/rdf+xml"):
            return urljoin(page_url, href)
    return None


def sitemap_address(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/sitemap.xml", "", ""))


def same_site(url: str, other: str) -> bool:
    return site_key(url) == site_key(other)


# --- fetching ----------------------------------------------------------------------------------------------

async def _page(url: str, origin: str) -> Entry:
    final, body, content_type = await textio.safe_fetch(url)
    title, text = textio.body_to_text(final, body, content_type)
    return Entry(url=final, title=title or final, published_at=None, text=text, origin=origin)


async def _pages(urls: Iterable[tuple[str, dt.datetime | None]], origin: str) -> tuple[list[Entry], int, str]:
    """Read pages (bounded concurrency); (entries in order, how many failed, the first failure's message)."""
    listed = list(urls)
    failures: list[str] = []

    async def one(url: str, lastmod: dt.datetime | None) -> Entry | None:
        try:
            entry = await _page(url, origin)
        except SourceError as exc:
            failures.append(exc.message)
            return None
        entry.published_at = lastmod
        return entry

    found = await gather_limited([lambda url=url, lastmod=lastmod: one(url, lastmod)  # type: ignore[misc]
                                  for url, lastmod in listed], FETCH_PARALLEL)
    return [entry for entry in found if entry is not None], len(failures), (failures[0] if failures else "")


async def _from_feed(feed_url: str, known: dict[str, dt.datetime | None]) -> ReadOutcome:
    final, body, _type = await textio.safe_fetch(feed_url)
    entries = parse_feed(body, final)[:MAX_ITEMS]
    short = [entry for entry in entries
             if entry.url and len(entry.text) < FULL_TEXT_BELOW and entry.url not in known
             and same_site(entry.url, final)]

    async def fuller(entry: Entry) -> None:
        try:
            page = await _page(entry.url or "", "feed")
        except SourceError:
            return                                    # the feed's own text stays
        if len(page.text) > len(entry.text):
            entry.text = page.text

    await gather_limited([lambda entry=entry: fuller(entry) for entry in short], FETCH_PARALLEL)  # type: ignore[misc]
    return ReadOutcome(entries=entries, source="feed")


async def _from_sitemap(start: str, known: dict[str, dt.datetime | None]) -> ReadOutcome:
    final, body, _type = await textio.safe_fetch(start)
    sitemap = parse_sitemap(body)
    pages = list(sitemap.pages)
    for child in sitemap.children[:MAX_CHILD_SITEMAPS]:
        if not same_site(child, final):
            continue
        try:
            _child_final, child_body, _t = await textio.safe_fetch(child)
            pages.extend(parse_sitemap(child_body).pages)
        except SourceError:
            continue
    seen: dict[str, dt.datetime | None] = {}
    for url, lastmod in pages:
        if same_site(url, final) and urlsplit(url).scheme in ("http", "https"):
            seen.setdefault(url, lastmod)
    newest = sorted(seen.items(), key=lambda pair: pair[1] or dt.datetime.min.replace(tzinfo=dt.UTC),
                    reverse=True)[:MAX_ITEMS]
    unchanged = [url for url, lastmod in newest
                 if url in known and (lastmod is None or (known[url] is not None and lastmod <= known[url]))]
    wanted = [(url, lastmod) for url, lastmod in newest if url not in unchanged]
    entries, failed, first_failure = await _pages(wanted, "sitemap")
    if wanted and not entries and not unchanged:
        raise SourceError("fetch_failed", first_failure or "None of the sitemap's pages could be read.")
    return ReadOutcome(entries=entries, unchanged_urls=unchanged, skipped=failed, source="sitemap")


async def read_links(urls: list[str]) -> ReadOutcome:
    """Exactly these pages (origin ``link``). Raises ``SourceError`` when none of them can be read."""
    entries, failed, first_failure = await _pages([(url, None) for url in urls[:MAX_ITEMS]], "link")
    if not entries:
        raise SourceError("fetch_failed", first_failure or "None of the pages could be read.")
    return ReadOutcome(entries=entries, skipped=failed, source="links")


async def read_property(kind: str, url: str, feed_url: str | None,
                        known: dict[str, dt.datetime | None]) -> ReadOutcome:
    """Read a website or blog: its feed (given, the address itself, or announced by the page) or its sitemap
    (a blog tries the feed first, a website the sitemap first). ``known``: the URLs already stored, with the
    time each was last changed. Raises ``SourceError`` (``source_blocked``, ``fetch_failed``) when nothing
    could be read."""
    if feed_url:
        return await _from_feed(feed_url, known)
    final, body, content_type = await textio.safe_fetch(url)
    if is_feed(body):
        return await _from_feed(final, known)
    announced = None
    if content_type in ("", "text/html", "application/xhtml+xml"):
        announced = discover_feed(textio.decode_text(body), final)

    async def by_feed() -> ReadOutcome | None:
        if not announced:
            return None
        try:
            return await _from_feed(announced, known)
        except SourceError:
            return None

    async def by_sitemap() -> ReadOutcome | None:
        try:
            return await _from_sitemap(sitemap_address(final), known)
        except SourceError:
            return None

    order = (by_feed, by_sitemap) if kind == "blog" else (by_sitemap, by_feed)
    for attempt in order:
        outcome = await attempt()
        if outcome is not None and (outcome.entries or outcome.unchanged_urls):
            return outcome
    raise SourceError("fetch_failed", NO_SOURCE[0], hint=NO_SOURCE[1])
