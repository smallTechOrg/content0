"""Feed, sitemap and date parsing on fixtures (no network)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from content0.properties import reading
from content0.providers.base import SourceError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "properties"


def test_an_rss_feed_gives_titles_dates_links_categories_and_readable_text() -> None:
    entries = reading.parse_feed((FIXTURES / "feed.xml").read_bytes(), "https://northwind.example/feed.xml")
    assert [(e.title, e.url, e.published_at) for e in entries] == [
        ("How we cut our release cycle from 14 days to 3", "https://northwind.example/blog/release-cycle",
         dt.datetime(2026, 12, 1, 9, tzinfo=dt.UTC)),
        ("Accessibility is everyone's job", "https://northwind.example/blog/accessibility",
         dt.datetime(2026, 11, 16, 8, 30, tzinfo=dt.UTC)),
        ("What our on-call rotation taught us", "https://northwind.example/blog/on-call",
         dt.datetime(2026, 10, 30, 16, tzinfo=dt.UTC)),
    ]
    assert entries[0].categories == ["Delivery"] and entries[0].origin == "feed"
    assert "<p>" not in entries[0].text and "86 percent" in entries[0].text
    assert entries[1].text.startswith("Our testers now lead")


def test_an_atom_feed_resolves_relative_links_and_falls_back_to_updated() -> None:
    entries = reading.parse_feed((FIXTURES / "atom.xml").read_bytes(), "https://northwind.example/news.atom")
    assert [(e.title, e.url, e.published_at, e.categories) for e in entries] == [
        ("Northwind opens a Berlin office", "https://northwind.example/news/berlin",
         dt.datetime(2026, 12, 10, 12, tzinfo=dt.UTC), ["Company"]),
        ("Shipping notes for November", "https://northwind.example/news/november",
         dt.datetime(2026, 11, 30, 17, tzinfo=dt.UTC), []),
    ]


def test_a_sitemap_and_a_sitemap_index_and_feed_discovery() -> None:
    sitemap = reading.parse_sitemap((FIXTURES / "sitemap.xml").read_bytes())
    assert sitemap.pages[0] == ("https://acme.example/about", dt.datetime(2026, 11, 1, tzinfo=dt.UTC))
    assert len(sitemap.pages) == 3 and sitemap.children == []
    index = reading.parse_sitemap(b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                  b"<sitemap><loc>https://acme.example/posts.xml</loc></sitemap></sitemapindex>")
    assert index.children == ["https://acme.example/posts.xml"] and index.pages == []
    html = '<head><link rel="alternate" type="application/rss+xml" title="Blog" href="/rss"></head>'
    assert reading.discover_feed(html, "https://acme.example/blog/") == "https://acme.example/rss"
    assert reading.discover_feed('<link rel="stylesheet" href="/a.css">', "https://acme.example/") is None
    assert reading.sitemap_address("https://acme.example/blog?x=1") == "https://acme.example/sitemap.xml"


@pytest.mark.parametrize("body", [
    b"<html><body>Not a feed</body></html>",
    b"not xml at all",
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><rss><channel><item><title>&lol;</title></item>'
    b"</channel></rss>",
])
def test_what_is_not_a_feed_or_carries_a_dtd_is_refused(body: bytes) -> None:
    assert reading.is_feed(body) is False
    with pytest.raises(SourceError) as raised:
        reading.parse_feed(body, "https://acme.example/feed")
    assert raised.value.code == "fetch_failed"
    with pytest.raises(SourceError):
        reading.parse_sitemap(body)


def test_a_dtd_after_a_long_prolog_is_still_refused() -> None:
    padding = b"<!-- " + b"x" * 200_000 + b" -->"
    body = (b'<?xml version="1.0"?>' + padding + b'<!DOCTYPE lolz [<!ENTITY lol "lol">]>'
            b"<rss><channel><item><title>&lol;</title></item></channel></rss>")
    assert reading.is_feed(body) is False
    with pytest.raises(SourceError):
        reading.parse_feed(body, "https://acme.example/feed")


def test_a_doctype_inside_a_cdata_post_body_is_not_a_dtd() -> None:
    body = (b'<?xml version="1.0"?><rss><channel><item><title>Post</title><link>https://acme.example/p</link>'
            b"<description><![CDATA[<!DOCTYPE html><p>Hello there</p>]]></description></item></channel></rss>")
    entries = reading.parse_feed(body, "https://acme.example/feed")
    assert [e.title for e in entries] == ["Post"]


@pytest.mark.parametrize(("raw", "expected"), [
    ("Tue, 01 Dec 2026 09:00:00 GMT", dt.datetime(2026, 12, 1, 9, tzinfo=dt.UTC)),
    ("2026-11-30T18:00:00+01:00", dt.datetime(2026, 11, 30, 17, tzinfo=dt.UTC)),
    ("2026-11-30T18:00:00Z", dt.datetime(2026, 11, 30, 18, tzinfo=dt.UTC)),
    ("2026-11-30", dt.datetime(2026, 11, 30, tzinfo=dt.UTC)),
    ("someday", None),
    ("", None),
])
def test_dates_of_feeds_and_sitemaps(raw: str, expected: dt.datetime | None) -> None:
    assert reading.parse_date(raw) == expected
