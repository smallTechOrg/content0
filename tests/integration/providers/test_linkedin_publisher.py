"""P4-L: the LinkedIn page publisher through the tenant's own LinkedIn app lent by Zer0 (fake Zer0, fake LinkedIn).

Asserts the exact request shapes LinkedIn's REST API needs; no live LinkedIn call is made."""

from __future__ import annotations

import asyncio
import datetime as dt

import pytest
from sqlalchemy import select

from content0.clock import utc_now
from content0.contracts.api import ChannelPack
from content0.db import models
from content0.db.session import tenant_session
from content0.jobs.schedule import tick_tenant
from content0.providers.base import PublishRequest
from content0.providers.zer0.linkedin import LinkedInPagePublisher, commentary
from tests.fakes.fake_figma import install_apis
from tests.fakes.fake_linkedin import FakeLinkedIn
from tests.unit.posts.helpers import make_brand, seed_post

URN = "urn:li:organization:4242"
CAPTION = "Ship faster (really). 42% of teams did #DevTools #AI"


@pytest.fixture(autouse=True)
def _linkedin_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The publisher is dormant by default (A221); these tests switch it on before the wiring is built."""
    monkeypatch.setenv("CONTENT0_PUBLISHER", "linkedin")


@pytest.fixture
def linkedin(monkeypatch: pytest.MonkeyPatch, zer0) -> FakeLinkedIn:  # noqa: ANN001
    fake = FakeLinkedIn()
    install_apis(monkeypatch, fake)
    return fake


@pytest.fixture
def connected(zer0, person):  # noqa: ANN001, ANN201
    editor = person("priya@smalltech.in", role="admin")
    zer0.linkedin_org[editor.tenant] = "4242"
    zer0.connect("linkedin", {"linkedin:post", "linkedin:read"}, tenant=editor.tenant)
    return editor


def _post(ctx, wiring, kind: str = "image", channels=("linkedin",)) -> str:  # noqa: ANN001
    brand_id = make_brand(ctx, wiring)
    captions = {channel: CAPTION for channel in channels}
    return seed_post(ctx, wiring, brand_id, kind=kind, status="approved", channels=channels, captions=captions).id


def _publication(ctx, post_id: str, channel: str = "linkedin") -> models.Publication:  # noqa: ANN001
    with tenant_session(ctx) as session:
        row = session.scalar(select(models.Publication).where(models.Publication.post_id == post_id,
                                                              models.Publication.channel == channel))
        session.expunge(row)
        return row


def test_commentary_escapes_little_text_and_keeps_hashtags() -> None:
    assert commentary("Ship (fast) #AI @team [x] a_b") == r"Ship \(fast\) {hashtag|\#|AI} \@team \[x\] a\_b"
    assert commentary("No tags, 42%.") == "No tags, 42%."


def test_not_connected_is_an_honest_state_and_publish_now_is_refused(zer0, person, wiring, api, linkedin):  # noqa: ANN001
    editor = person("priya@smalltech.in", role="admin")
    post_id = _post(editor, wiring)
    state = api(editor).get(f"/api/posts/{post_id}/publishing").json()["data"]
    assert state["publisher"]["state"] == "not_connected" and "LinkedIn" in state["publisher"]["reason"]
    assert state["publisher_channels"] == ["linkedin"]
    refused = api(editor).post(f"/api/posts/{post_id}/publications/linkedin/publish")
    assert refused.status_code == 409 and "LinkedIn" in refused.json()["error"]["message"]
    assert linkedin.requests == []


def test_publish_now_posts_an_image_with_the_exact_request_shapes(connected, wiring, api, linkedin):  # noqa: ANN001
    post_id = _post(connected, wiring)
    state = api(connected).get(f"/api/posts/{post_id}/publishing").json()["data"]
    assert state["publisher"]["state"] == "connected"

    done = api(connected).post(f"/api/posts/{post_id}/publications/linkedin/publish")

    assert done.status_code == 200, done.text
    assert done.json()["data"]["post_status"] == "published"
    init, = linkedin.calls("/rest/images")
    assert init["method"] == "POST" and init["query"] == {"action": "initializeUpload"}
    assert init["json"] == {"initializeUploadRequest": {"owner": URN}}
    for entry in (init, *linkedin.calls("/rest/posts")):
        assert entry["headers"]["linkedin-version"] == "202511"
        assert entry["headers"]["x-restli-protocol-version"] == "2.0.0"
        assert entry["headers"]["authorization"].startswith("Bearer linkedin-token-for-")
    pack_file = api(connected).get(f"/api/posts/{post_id}/pack").json()["data"]["channels"][0]["files"][0]
    assert list(linkedin.uploaded.values()) == [api(connected).get(pack_file["file"]["url"]).content]
    body = linkedin.posts[0]
    assert body["author"] == URN and body["lifecycleState"] == "PUBLISHED" and body["visibility"] == "PUBLIC"
    assert body["commentary"] == r"Ship faster \(really\). 42% of teams did {hashtag|\#|DevTools} {hashtag|\#|AI}"
    assert body["content"]["media"]["id"].startswith("urn:li:image:")
    row = _publication(connected, post_id)
    assert row.status == "published" and row.url.startswith("https://www.linkedin.com/feed/update/urn:li:share:")
    assert row.published_by == "publisher" and row.mode == "publisher"


def test_a_carousel_goes_as_a_pdf_document(connected, wiring, api, linkedin):  # noqa: ANN001
    post_id = _post(connected, wiring, kind="carousel")
    assert api(connected).post(f"/api/posts/{post_id}/publications/linkedin/publish").status_code == 200
    assert len(linkedin.calls("/rest/documents")) == 1 and linkedin.calls("/rest/images") == []
    assert list(linkedin.uploaded.values())[0][:4] == b"%PDF"
    assert linkedin.posts[0]["content"]["media"]["id"].startswith("urn:li:document:")


def test_a_video_is_uploaded_in_parts_and_finalized_with_their_etags(connected, wiring, api, linkedin):  # noqa: ANN001
    linkedin.video_part_size = 7
    post_id = _post(connected, wiring, kind="video")
    assert api(connected).post(f"/api/posts/{post_id}/publications/linkedin/publish").status_code == 200
    init, final = linkedin.calls("/rest/videos")
    size = init["json"]["initializeUploadRequest"]["fileSizeBytes"]
    assert init["json"]["initializeUploadRequest"]["owner"] == URN and size > 7
    parts = [entry for entry in linkedin.requests if entry["host"] == "uploads.linkedin.example"]
    assert len(parts) == -(-size // 7)
    assert final["query"] == {"action": "finalizeUpload"}
    assert final["json"]["finalizeUploadRequest"]["uploadedPartIds"] == [f"etag-{i}" for i in range(1, len(parts) + 1)]
    assert b"".join(linkedin.uploaded.values()).__len__() == size


def test_text_only_posts_carry_no_content(connected, wiring, linkedin):  # noqa: ANN001
    pack = ChannelPack(channel="linkedin", label="LinkedIn company page", caption="Just words.", hashtags=[], chars=11,
                       limit=3000, size_key="none", width=0, height=0, files=[], notes=[], zip_url="")
    result = asyncio.run(LinkedInPagePublisher(wiring.settings).publish(connected, PublishRequest(
        publication_id="pub_x", post_id="po_x", account=None, pack=pack, idempotency_key="pub_x:1")))
    assert result.status == "published" and "content" not in linkedin.posts[0]


def test_an_expired_connection_says_reconnect_and_a_rate_limit_is_retried(connected, wiring, api, linkedin):  # noqa: ANN001
    linkedin.status_for_posts = 401
    post_id = _post(connected, wiring)
    state = api(connected).post(f"/api/posts/{post_id}/publications/linkedin/publish").json()["data"]
    failed = state["publications"][0]
    assert failed["status"] == "failed" and "Reconnect the LinkedIn page in Zer0" in failed["error"]["message"]

    linkedin.status_for_posts = 429
    other = _post(connected, wiring)
    client = api(connected)
    client.get("/api/session")                  # the person has used content0: the tick can act for them
    client.put(f"/api/brands/{_brand_of(connected, other)}/channel-accounts/linkedin", json={"mode": "publisher"})
    client.put(f"/api/posts/{other}/schedule", json={"at": (utc_now() - dt.timedelta(minutes=1)).isoformat()})
    tick_tenant(connected.tenant, utc_now())
    row = _publication(connected, other)
    assert row.status == "scheduled" and row.attempts == 1 and row.error["code"] == "linkedin_rate_limited"
    linkedin.status_for_posts = None
    tick_tenant(connected.tenant, utc_now() + dt.timedelta(minutes=5))
    assert _publication(connected, other).status == "published"


def _brand_of(ctx, post_id: str) -> str:  # noqa: ANN001
    with tenant_session(ctx) as session:
        return session.get(models.Post, post_id).brand_id


def test_scheduled_publishing_at_the_slot_time_and_other_channels_stay_by_hand(connected, wiring, api, linkedin):  # noqa: ANN001
    post_id = _post(connected, wiring, channels=("linkedin", "x"))
    client = api(connected)
    client.get("/api/session")                  # the person has used content0: the tick can act for them
    brand_id = _brand_of(connected, post_id)
    for channel in ("linkedin", "x"):
        client.put(f"/api/brands/{brand_id}/channel-accounts/{channel}", json={"mode": "publisher"})
    at = utc_now() + dt.timedelta(minutes=30)
    client.put(f"/api/posts/{post_id}/schedule", json={"at": at.isoformat()})

    tick_tenant(connected.tenant, at - dt.timedelta(minutes=1))
    assert linkedin.posts == []
    tick_tenant(connected.tenant, at + dt.timedelta(minutes=1))

    assert len(linkedin.posts) == 1
    assert _publication(connected, post_id, "linkedin").status == "published"
    assert _publication(connected, post_id, "x").status == "ready_to_post"     # X: from the pack, by hand


def test_the_pages_recent_posts_become_property_history(connected, wiring, api, linkedin):  # noqa: ANN001
    linkedin.page_posts = [
        {"id": "urn:li:share:1", "commentary": r"Our 2026 survey: 68% \(of 420\) {hashtag|\#|AI}",
         "publishedAt": 1766400000000},
        {"id": "urn:li:share:2", "commentary": "Second post."},
    ]
    brand_id = make_brand(connected, wiring)
    client = api(connected)
    prop = client.post("/api/properties", json={"brand_id": brand_id, "kind": "linkedin",
                                                "url": "https://www.linkedin.com/company/example"})
    assert prop.status_code in (200, 201), prop.text
    prop_id = prop.json()["data"]["id"]

    result = client.post(f"/api/properties/{prop_id}/read-linkedin").json()["data"]

    assert result["imported"] == 2
    read, = linkedin.calls("/rest/posts")
    assert read["method"] == "GET" and read["query"]["q"] == "author" and read["query"]["author"] == URN
    items = client.get(f"/api/properties/{prop_id}/items").json()["data"]["items"]
    texts = {item["title"] for item in items}
    assert any("68% (of 420) #AI" in text for text in texts), texts
    assert client.post(f"/api/properties/{prop_id}/read-linkedin").json()["data"]["skipped_duplicates"] == 2
