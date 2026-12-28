from __future__ import annotations

import pytest

from content0.brands import website
from content0.providers.base import SourceError
from tests.unit.brands.helpers import FakeWeb, long_text

SITE = "https://acme.example.com"

pytestmark = pytest.mark.anyio



def page(title: str, body: str, head: str = "") -> str:
    return f"<html><head><title>{title}</title>{head}</head><body><main>{body}</main></body></html>"


def site(web: FakeWeb) -> None:
    head = ('<link rel="stylesheet" href="/site.css">'
            '<link href="https://fonts.example.net/css2?family=Brand+Grotesk:wght@400;800&display=swap" '
            'rel="stylesheet">'
            "<style>body{background:#0a1b2c;color:#FFF} h1{font-family:'Brand Grotesk', sans-serif}</style>")
    web.html(f"{SITE}/", page("Acme home", f"<p>{long_text('home')}</p>"
                              '<a href="/about">About</a> <a href="pricing#plans">Pricing</a>'
                              '<a href="https://other.example.org/x">Elsewhere</a>'
                              '<a href="mailto:hi@acme.example.com">Mail</a><a href="/brochure.pdf">PDF</a>'
                              '<a href="/about#team">Team</a>'
                              '<p style="color:#0A1B2C">inline</p>', head))
    web.html(f"{SITE}/about", page("About Acme", f"<p>{long_text('about')}</p><a href='/team'>Team</a>"))
    web.html(f"{SITE}/pricing", page("Pricing", f"<p>{long_text('price')}</p>"))
    web.html(f"{SITE}/team", page("Team", f"<p>{long_text('team')}</p>"))
    web.html(f"{SITE}/site.css", "/* #ABCDEF in a comment */ .btn{background-color:#ff6600;border:1px solid #f60}"
             ".a{color:#0a1b2c} p{font:italic 400 16px/1.4 \"Body Serif\", serif} "
             "code{font-family:monospace} .v{font-family:var(--x)}", content_type="text/css")
    web.html("https://other.example.org/x", page("Other", "<p>elsewhere</p>"))


async def test_crawl_reads_the_start_page_and_same_site_links_only(web: FakeWeb) -> None:
    site(web)
    content = await website.crawl_website(f"{SITE}/", max_pages=8)
    assert content.harvest["pages"] == [f"{SITE}/", f"{SITE}/about", f"{SITE}/pricing", f"{SITE}/team"]
    assert all(host != "other.example.org" for host, _ in web.requests)
    assert ("acme.example.com", "/brochure.pdf") not in web.requests
    assert [path for _, path in web.requests].count("/about") == 1          # the fragment link is the same page
    assert "home0 home1" in content.text and "about0" in content.text and "team0" in content.text
    assert content.title == "Acme home" and len(content.content_hash) == 64


async def test_crawl_stops_at_the_page_limit(web: FakeWeb) -> None:
    site(web)
    content = await website.crawl_website(f"{SITE}/", max_pages=2)
    assert content.harvest["pages"] == [f"{SITE}/", f"{SITE}/about"]
    assert "price0" not in content.text
    only_start = await website.crawl_website(f"{SITE}/", max_pages=1)
    assert only_start.harvest["pages"] == [f"{SITE}/"]


async def test_crawl_harvests_colours_by_frequency_with_where_and_font_families(web: FakeWeb) -> None:
    site(web)
    harvest = (await website.crawl_website(f"{SITE}/", max_pages=8)).harvest
    colours = {entry["hex"]: entry for entry in harvest["colors"]}
    assert colours["#0A1B2C"]["count"] == 3 and harvest["colors"][0]["hex"] == "#0A1B2C"
    assert colours["#FF6600"]["count"] == 2                                  # #f60 is the same colour
    assert colours["#FF6600"]["where"] in ("background-color", "border")
    assert colours["#FFFFFF"]["where"] == "color"
    assert "#ABCDEF" not in colours                                          # comments are not styles
    families = {entry["family"]: entry["count"] for entry in harvest["font_families"]}
    assert families["Brand Grotesk"] == 2 and families["Body Serif"] == 1
    assert not {"monospace", "sans-serif", "serif"} & set(families)


async def test_crawl_survives_broken_pages_and_missing_style_sheets(web: FakeWeb) -> None:
    site(web)
    del web.pages[f"{SITE}/about"]
    del web.pages[f"{SITE}/site.css"]
    content = await website.crawl_website(f"{SITE}/", max_pages=8)
    assert content.harvest["pages"] == [f"{SITE}/", f"{SITE}/pricing"]


async def test_crawl_does_not_follow_a_link_that_redirects_off_site_or_to_a_private_address(web: FakeWeb) -> None:
    web.html(f"{SITE}/", page("Home", f"<p>{long_text('home')}</p><a href='/out'>out</a><a href='/in'>in</a>"))
    web.redirect(f"{SITE}/out", "https://other.example.org/landing")
    web.html("https://other.example.org/landing", page("Other", f"<p>{long_text('other')}</p>"))
    web.redirect(f"{SITE}/in", "http://10.0.0.1/admin")
    content = await website.crawl_website(f"{SITE}/", max_pages=8)
    assert content.harvest["pages"] == [f"{SITE}/"] and "other0" not in content.text


async def test_an_unreachable_start_page_fails_with_a_plain_reason(web: FakeWeb) -> None:
    web.html(f"{SITE}/elsewhere", "x")
    with pytest.raises(SourceError, match="HTTP 404"):
        await website.crawl_website(f"{SITE}/", max_pages=8)
    with pytest.raises(SourceError) as error:
        await website.crawl_website("http://192.168.1.1/", max_pages=8)
    assert error.value.code == "source_blocked"


async def test_a_site_that_needs_scripts_fails_with_a_hint(web: FakeWeb) -> None:
    web.html(f"{SITE}/", "<html><body><div id='app'></div><script>boot()</script></body></html>")
    with pytest.raises(SourceError, match="JavaScript or a login"):
        await website.crawl_website(f"{SITE}/", max_pages=8)


def test_same_site_treats_www_as_the_same_site_and_drops_other_schemes() -> None:
    html = ('<a href="https://www.acme.example.com/a">a</a><a href=/b>b</a><a href="javascript:void(0)">j</a>'
            '<a href="//acme.example.com/c?x=1">c</a><a href="https://acme.example.com.evil.test/">e</a>')
    assert website.same_site_links(f"{SITE}/", html) == [
        "https://www.acme.example.com/a", f"{SITE}/b", f"{SITE}/c?x=1"]
