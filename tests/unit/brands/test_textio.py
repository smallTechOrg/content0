from __future__ import annotations

import httpx
import pytest

from content0.brands import textio
from content0.errors import AppError
from content0.providers.base import SourceError
from tests.unit.brands.helpers import PUBLIC_IP, FakeWeb, long_text, make_pdf

pytestmark = pytest.mark.anyio



def test_html_to_text_drops_scripts_styles_and_page_chrome_and_keeps_the_content() -> None:
    html = ("<html><head><title> About &amp; us </title><style>p{color:red}</style></head><body>"
            "<nav>Menu</nav><script>alert('x')</script><h1>Heading</h1><p>First &lt;b&gt; para.</p>"
            "<p>Second<br>line</p><footer>Legal</footer></body></html>")
    text = textio.html_to_text(html)
    assert "Heading" in text and "First <b> para." in text and "Second\nline" in text
    assert "alert" not in text and "Menu" not in text and "Legal" not in text and "color" not in text
    assert textio.html_title(html) == "About & us"


def test_html_to_text_of_nothing_is_empty() -> None:
    assert textio.html_to_text("") == ""
    assert textio.html_title("<p>no title</p>") == ""


def test_file_to_text_reads_txt_md_and_pdf() -> None:
    assert textio.file_to_text("notes.TXT", "héllo\n".encode()) == "héllo"
    assert textio.file_to_text("guide.md", b"\xef\xbb\xbf# Title\n\nBody") == "# Title\n\nBody"
    assert "Brand colour is navy" in textio.file_to_text("guide.pdf", make_pdf("Brand colour is navy"))


@pytest.mark.parametrize("name,data", [("logo.png", b"\x89PNG"), ("doc.docx", b"PK"), ("noext", b"text"),
                                       ("fake.pdf", b"this is not a pdf"), ("binary.txt", b"\x00\x01\x02abc")])
def test_file_to_text_refuses_other_types_with_415(name: str, data: bytes) -> None:
    with pytest.raises(AppError) as error:
        textio.file_to_text(name, data)
    assert (error.value.code, error.value.status) == ("unsupported_file", 415)


def test_file_to_text_says_plainly_when_there_is_no_text() -> None:
    with pytest.raises(ValueError, match="empty"):
        textio.file_to_text("empty.txt", b"   \n")
    with pytest.raises(ValueError, match="could not be read"):
        textio.file_to_text("broken.pdf", b"%PDF-1.4\nnothing useful here")


def test_file_to_text_caps_the_text_at_the_source_limit() -> None:
    assert len(textio.file_to_text("big.txt", b"a" * (textio.MAX_TEXT_CHARS + 50))) == textio.MAX_TEXT_CHARS


@pytest.mark.parametrize("address,public", [
    ("93.184.216.34", True), ("127.0.0.1", False), ("10.0.0.5", False), ("192.168.1.1", False),
    ("172.16.0.1", False), ("169.254.169.254", False), ("0.0.0.0", False), ("::1", False), ("fe80::1", False),
    ("fd00::1", False), ("::ffff:127.0.0.1", False), ("224.0.0.1", False), ("not-an-ip", False),
])
def test_only_public_addresses_count_as_public(address: str, public: bool) -> None:
    assert textio.is_public_address(address) is public


@pytest.mark.parametrize("url", ["http://localhost/x", "http://127.0.0.1:8000/", "https://10.1.2.3/",
                                 "http://[::1]/", "http://169.254.169.254/latest/meta-data",
                                 "http://printer.local/", "http://user:pw@example.com/"])
def test_check_url_blocks_local_and_private_addresses(url: str) -> None:
    with pytest.raises(SourceError) as error:
        textio.check_url(url)
    assert error.value.code == "source_blocked"


@pytest.mark.parametrize("url", ["ftp://example.com/a", "file:///etc/passwd", "javascript:alert(1)", "example.com",
                                 "http://"])
def test_check_url_refuses_what_is_not_a_web_address(url: str) -> None:
    with pytest.raises(SourceError) as error:
        textio.check_url(url)
    assert error.value.code == "validation_error"


async def test_safe_fetch_returns_the_body_and_connects_to_the_checked_address(web: FakeWeb) -> None:
    web.html("https://example.com/about", "<p>hello</p>")
    final, body, content_type = await textio.safe_fetch("https://example.com/about")
    assert (final, body, content_type) == ("https://example.com/about", b"<p>hello</p>", "text/html")
    assert web.targets == [PUBLIC_IP]                      # pinned: no second name lookup can change the target
    assert web.requests == [("example.com", "/about")]


async def test_safe_fetch_follows_redirects_and_reports_the_final_url(web: FakeWeb) -> None:
    web.redirect("http://example.com/old", "/new")
    web.redirect("http://example.com/new", "https://www.example.com/final")
    web.html("https://www.example.com/final", "<p>moved</p>")
    final, body, _ = await textio.safe_fetch("http://example.com/old")
    assert final == "https://www.example.com/final" and body == b"<p>moved</p>"


async def test_safe_fetch_refuses_a_host_that_resolves_to_a_private_address(web: FakeWeb) -> None:
    web.html("http://intranet.example.com/", "<p>secret</p>")
    web.hosts["intranet.example.com"] = ["10.0.0.7"]
    with pytest.raises(SourceError) as error:
        await textio.safe_fetch("http://intranet.example.com/")
    assert error.value.code == "source_blocked" and web.requests == []


async def test_safe_fetch_refuses_when_any_resolved_address_is_private(web: FakeWeb) -> None:
    web.html("http://mixed.example.com/", "<p>x</p>")
    web.hosts["mixed.example.com"] = [PUBLIC_IP, "127.0.0.1"]
    with pytest.raises(SourceError) as error:
        await textio.safe_fetch("http://mixed.example.com/")
    assert error.value.code == "source_blocked" and web.requests == []


async def test_safe_fetch_rechecks_every_redirect_hop(web: FakeWeb) -> None:
    web.redirect("http://example.com/a", "http://169.254.169.254/latest/meta-data/")
    with pytest.raises(SourceError) as error:
        await textio.safe_fetch("http://example.com/a")
    assert error.value.code == "source_blocked"
    assert web.requests == [("example.com", "/a")]         # the private hop was never requested

    web.redirect("http://example.com/b", "http://inside.example.com/")
    web.html("http://inside.example.com/", "<p>secret</p>")
    web.hosts["inside.example.com"] = ["192.168.0.10"]
    with pytest.raises(SourceError) as error:
        await textio.safe_fetch("http://example.com/b")
    assert error.value.code == "source_blocked" and ("inside.example.com", "/") not in web.requests


async def test_safe_fetch_stops_after_five_redirects(web: FakeWeb) -> None:
    for index in range(7):
        web.redirect(f"http://example.com/r{index}", f"/r{index + 1}")
    with pytest.raises(SourceError, match="too many"):
        await textio.safe_fetch("http://example.com/r0")
    assert len(web.requests) == 6                          # the first request plus five redirects


async def test_safe_fetch_refuses_a_redirect_to_another_scheme(web: FakeWeb) -> None:
    web.redirect("http://example.com/a", "file:///etc/passwd")
    with pytest.raises(SourceError) as error:
        await textio.safe_fetch("http://example.com/a")
    assert error.value.code == "fetch_failed"


async def test_safe_fetch_enforces_the_size_cap_declared_or_not(web: FakeWeb, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(textio, "FETCH_MAX_BYTES", 1000)
    web.pages["http://example.com/big"] = (200, {"content-type": "text/html"}, b"x" * 1001)
    with pytest.raises(SourceError, match="larger"):
        await textio.safe_fetch("http://example.com/big")

    def chunked(request: httpx.Request) -> httpx.Response:
        async def stream():  # type: ignore[no-untyped-def]
            for _ in range(30):
                yield b"y" * 100
        return httpx.Response(200, headers={"content-type": "text/html"}, content=stream())

    web.pages["http://example.com/stream"] = chunked
    with pytest.raises(SourceError, match="larger"):
        await textio.safe_fetch("http://example.com/stream")
    web.pages["http://example.com/fits"] = (200, {"content-type": "text/html"}, b"z" * 1000)
    assert len((await textio.safe_fetch("http://example.com/fits"))[1]) == 1000


async def test_safe_fetch_turns_http_errors_timeouts_and_unknown_hosts_into_plain_reasons(web: FakeWeb) -> None:
    web.html("http://example.com/x", "x")
    with pytest.raises(SourceError, match="HTTP 404"):
        await textio.safe_fetch("http://example.com/missing")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    web.pages["http://example.com/slow"] = slow
    with pytest.raises(SourceError, match="15 seconds"):
        await textio.safe_fetch("http://example.com/slow")
    with pytest.raises(SourceError, match="could not be found"):
        await textio.safe_fetch("http://no-such-host.example.org/")


def test_body_to_text_reads_pages_and_pdfs_and_refuses_thin_pages() -> None:
    title, text = textio.body_to_text("https://example.com/a", f"<title>T</title><p>{long_text('w')}</p>".encode(),
                                      "text/html")
    assert title == "T" and text.startswith("w0 w1")
    title, text = textio.body_to_text("https://example.com/files/guide.pdf", make_pdf(long_text("p", 30)),
                                      "application/pdf")
    assert title == "guide.pdf" and "p0 p1" in text
    with pytest.raises(SourceError, match="almost no readable text"):
        textio.body_to_text("https://example.com/app", b"<div id=root></div><script>x()</script>", "text/html")
    with pytest.raises(SourceError, match="image/png"):
        textio.body_to_text("https://example.com/a.png", b"\x89PNG", "image/png")
