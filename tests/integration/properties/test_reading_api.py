"""Properties by API: adding a blog by its feed, sitemaps, pages by hand, a failed read, SSRF refusals."""

from __future__ import annotations

import datetime as dt

import pytest

from content0 import clock
from content0.db import models
from content0.db.session import tenant_session
from content0.jobs import schedule
from tests.integration.properties.conftest import BLOG, FEED, Desk, fixture_bytes

ARTICLE_HTML = ("<html><head><title>{title}</title></head><body><main><h1>{title}</h1><p>{body}</p></main>"
                "</body></html>")


def _page(desk: Desk, url: str, title: str, words: int = 60) -> None:
    body = " ".join(f"{title.split()[0].lower()}word{index}" for index in range(words))
    desk.web.html(url, ARTICLE_HTML.format(title=title, body=body))


def test_adding_a_blog_by_its_feed_address_lists_its_items_with_titles_dates_and_links(desk: Desk) -> None:
    desk.feed()
    created = desk.add(url=FEED, name="Engineering blog")
    assert created["job_id"] and created["kind"] == "blog" and created["name"] == "Engineering blog"
    job = desk.job(created["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"] == {"property_id": created["id"], "added": 3, "updated": 0, "unchanged": 0}
    assert [step["key"] for step in job["steps"]] == ["fetch", "extract", "index"]
    assert job["subject"] == {"type": "property", "id": created["id"]}

    prop = desk.prop(created["id"])
    assert prop["status"] == "ready" and prop["error"] is None and prop["item_count"] == 3
    assert prop["last_good_read_at"] and prop["last_good_read_at"].endswith("Z")
    listed = desk.items(created["id"])
    assert listed["total"] == 3
    assert [(item["title"], item["published_at"], item["url"]) for item in listed["items"]] == [
        ("How we cut our release cycle from 14 days to 3", "2026-12-01T09:00:00Z",
         "https://northwind.example/blog/release-cycle"),
        ("Accessibility is everyone's job", "2026-11-16T08:30:00Z", "https://northwind.example/blog/accessibility"),
        ("What our on-call rotation taught us", "2026-10-30T16:00:00Z", "https://northwind.example/blog/on-call"),
    ]
    first = listed["items"][0]
    assert first["origin"] == "feed" and first["topics"] == ["Delivery"] and first["pillar"] == "Delivery"
    assert first["post_ids"] == [] and first["candidate_count"] == 0 and "14 days" in first["preview"]
    assert "<p>" not in first["preview"]
    detail = desk.call("GET", f"/api/properties/{created['id']}/items/{first['id']}")["data"]
    assert detail["text"].startswith("Two years ago") and detail["chars"] == len(detail["text"])
    assert desk.items(created["id"], q="ON-CALL")["total"] == 1

    # reading again changes nothing; the indexed chunks exist once per item
    again = desk.call("POST", f"/api/properties/{created['id']}/read", expect=202)["data"]["job_id"]
    assert desk.job(again)["result"] == {"property_id": created["id"], "added": 0, "updated": 0, "unchanged": 3}
    with tenant_session(desk.ctx) as session:
        chunks = session.query(models.PropertyItemChunk).count()
    assert chunks == 3


def test_a_blog_address_that_announces_its_feed_and_an_atom_feed_are_read(desk: Desk) -> None:
    desk.web.html(BLOG, '<html><head><link rel="alternate" type="application/atom+xml" href="/news.atom">'
                        "</head><body>Blog</body></html>")
    desk.web.pages["https://northwind.example/news.atom"] = (200, {"content-type": "application/atom+xml"},
                                                             fixture_bytes("atom.xml"))
    created = desk.add(url=BLOG)
    assert desk.job(created["job_id"])["status"] == "succeeded"
    items = desk.items(created["id"])["items"]
    assert [(item["title"], item["url"], item["published_at"]) for item in items] == [
        ("Northwind opens a Berlin office", "https://northwind.example/news/berlin", "2026-12-10T12:00:00Z"),
        ("Shipping notes for November", "https://northwind.example/news/november", "2026-11-30T17:00:00Z"),
    ]


def test_a_website_is_read_from_its_sitemap_same_site_pages_only_and_pages_by_hand(desk: Desk) -> None:
    desk.web.html("https://acme.example/", "<html><body>Home</body></html>")
    desk.web.pages["https://acme.example/sitemap.xml"] = (200, {"content-type": "application/xml"},
                                                          fixture_bytes("sitemap.xml"))
    _page(desk, "https://acme.example/about", "About Acme")
    _page(desk, "https://acme.example/services", "Services of Acme")
    _page(desk, "https://elsewhere.example/not-ours", "Elsewhere page")
    created = desk.add(kind="website", url="https://acme.example/")
    assert created["name"] == "acme.example"
    job = desk.job(created["job_id"])
    assert job["status"] == "succeeded" and job["result"]["added"] == 2
    items = desk.items(created["id"])["items"]
    assert [item["title"] for item in items] == ["Services of Acme", "About Acme"]
    assert {item["origin"] for item in items} == {"sitemap"}
    assert ("elsewhere.example", "/not-ours") not in desk.web.requests

    _page(desk, "https://acme.example/careers", "Careers at Acme")
    job_id = desk.call("POST", f"/api/properties/{created['id']}/links",
                       json={"urls": ["https://acme.example/careers"]}, expect=202)["data"]["job_id"]
    assert desk.job(job_id)["result"]["added"] == 1
    careers = [item for item in desk.items(created["id"])["items"] if item["title"] == "Careers at Acme"]
    assert careers and careers[0]["origin"] == "link"
    other = desk.call("POST", f"/api/properties/{created['id']}/links",
                      json={"urls": ["https://elsewhere.example/x"]}, expect=422)
    assert other["error"]["code"] == "validation_error"


def test_an_unreachable_site_keeps_earlier_items_and_shows_the_reason_and_the_last_good_read(desk: Desk) -> None:
    desk.feed()
    created = desk.add(url=FEED)
    first = desk.prop(created["id"])
    assert first["item_count"] == 3
    desk.web.pages[FEED] = (503, {"content-type": "text/plain"}, b"down")
    job_id = desk.call("POST", f"/api/properties/{created['id']}/read", expect=202)["data"]["job_id"]
    job = desk.job(job_id)
    assert job["status"] == "failed" and job["error"]["code"] == "fetch_failed"
    after = desk.prop(created["id"])
    assert after["status"] == "failed" and after["error"] == "The page answered with HTTP 503."
    assert after["last_good_read_at"] == first["last_good_read_at"]
    assert after["last_read_at"] >= first["last_read_at"] and after["item_count"] == 3 and after.get("job_id") is None
    assert desk.items(created["id"])["total"] == 3

    del desk.web.pages[FEED]
    desk.web.hosts["northwind.example"] = []                    # the name no longer resolves
    job = desk.job(desk.call("POST", f"/api/properties/{created['id']}/read", expect=202)["data"]["job_id"])
    assert job["status"] == "failed"
    assert desk.prop(created["id"])["error"] == "The address northwind.example could not be found."
    assert desk.items(created["id"])["total"] == 3


def test_private_addresses_are_refused_when_added_and_when_a_feed_redirects_there(desk: Desk) -> None:
    for url in ("http://127.0.0.1/feed", "http://localhost/blog", "http://10.0.0.8/", "http://[::1]/feed",
                "http://intranet.local/blog"):
        error = desk.add(url=url, expect=422)
        assert error["code"] == "source_blocked", url
    assert desk.add(url="ftp://northwind.example/feed", expect=422)["code"] == "validation_error"
    assert desk.call("GET", "/api/properties", params={"brand_id": desk.brand_id})["data"]["total"] == 0

    desk.web.redirect(FEED, "http://169.254.169.254/latest/meta-data")
    created = desk.add(url=FEED)
    job = desk.job(created["job_id"])
    assert job["status"] == "failed" and job["error"]["code"] == "source_blocked"
    assert desk.prop(created["id"])["status"] == "failed"
    assert all(target != "169.254.169.254" for target in desk.web.targets)

    desk.web.hosts["sneaky.example"] = ["192.168.1.20"]           # a public name that resolves to a private address
    sneaky = desk.add(url="https://sneaky.example/feed.xml")
    assert desk.job(sneaky["job_id"])["error"]["code"] == "source_blocked"
    assert "192.168.1.20" not in desk.web.targets


def test_social_accounts_are_never_read_and_addresses_are_unique_per_brand(desk: Desk) -> None:
    social = desk.add(kind="linkedin", url="https://www.linkedin.com/company/northwind")
    assert social["name"] == "northwind" and social["status"] == "ready" and social.get("job_id") is None
    refused = desk.call("POST", f"/api/properties/{social['id']}/read", expect=409)["error"]
    assert refused == {"code": "conflict", "message": "Social accounts are not read. Import their history instead."}
    desk.call("POST", f"/api/properties/{social['id']}/links", json={"urls": ["https://www.linkedin.com/x"]},
              expect=409)
    assert desk.web.requests == []
    duplicate = desk.add(kind="linkedin", url="https://www.linkedin.com/company/northwind", expect=409)
    assert duplicate["code"] == "conflict"

    renamed = desk.call("PATCH", f"/api/properties/{social['id']}", json={"name": "Northwind on LinkedIn"})["data"]
    assert renamed["name"] == "Northwind on LinkedIn"
    assert desk.call("DELETE", f"/api/properties/{social['id']}")["data"] == {"deleted": True}
    desk.call("GET", f"/api/properties/{social['id']}", expect=404)


def test_the_daily_tick_reads_a_stale_blog_once(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.feed()
    created = desk.add(url=FEED)
    desk.add(kind="x", url="https://x.com/northwind")
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=25)
    monkeypatch.setattr(clock, "utc_now", lambda: later)
    first = schedule.tick_tenant(desk.ctx.tenant, later)
    assert len(first.property_reads) == 1 and first.errors == 0 and not first.not_built
    assert desk.job(first.property_reads[0])["result"]["unchanged"] == 3
    assert schedule.tick_tenant(desk.ctx.tenant, later + dt.timedelta(minutes=5)).property_reads == []
    assert desk.prop(created["id"])["status"] == "ready"


def test_the_read_and_repurpose_jobs_run_their_database_calls_off_the_event_loop(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``tenant_session`` the property jobs open is opened in a worker thread, never on the thread that
    runs the event loop (which fetches pages and calls the model)."""
    import threading

    from content0.properties import jobs as property_jobs
    from content0.properties import reading, repurpose
    from tests.fakes.replies_properties import atomise_reply

    loop_threads: set[int] = set()
    session_threads: list[int] = []
    real_session, real_read, real_atomise = property_jobs.tenant_session, reading.read_property, repurpose.atomise

    def recording_session(ctx):  # type: ignore[no-untyped-def]
        session_threads.append(threading.get_ident())
        return real_session(ctx)

    async def recording_read(*args, **kwargs):  # type: ignore[no-untyped-def]
        loop_threads.add(threading.get_ident())
        return await real_read(*args, **kwargs)

    async def recording_atomise(*args, **kwargs):  # type: ignore[no-untyped-def]
        loop_threads.add(threading.get_ident())
        return await real_atomise(*args, **kwargs)

    monkeypatch.setattr(property_jobs, "tenant_session", recording_session)
    monkeypatch.setattr(reading, "read_property", recording_read)
    monkeypatch.setattr(repurpose, "atomise", recording_atomise)
    desk.feed()
    created = desk.add(url=FEED)
    assert desk.job(created["job_id"])["status"] == "succeeded"
    item = desk.items(created["id"])["items"][0]
    desk.llm.replies["atomise"] = atomise_reply()
    started = desk.call("POST", f"/api/properties/{created['id']}/items/{item['id']}/repurpose", json={},
                        expect=202)["data"]
    assert desk.job(started["job_id"])["status"] == "succeeded"

    assert loop_threads and len(session_threads) >= 4
    assert loop_threads.isdisjoint(session_threads)
