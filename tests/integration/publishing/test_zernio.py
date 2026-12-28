"""SMA-253 (A222-A229): posting to and reading pages through Zernio, against the fake Zernio (exact request shapes).

No live call: the fake sits behind ``content0.providers.posting.zernio.HTTP_FACTORY`` and the base points at it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json

import pytest
from sqlalchemy import select

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.jobs.schedule import tick_tenant
from content0.mcp.tools import BY_NAME
from content0.providers.posting.base import MediaRef, ServicePostRequest
from content0.providers.posting.zernio import ZernioService
from content0.publishing import handoff
from tests.fakes.fake_zernio import (
    API_KEY,
    BASE,
    IG_ID,
    ORG_URN,
    PAGE_ID,
    PERSONAL_ID,
    X_ID,
    FakeZernio,
    install,
    uninstall,
)
from tests.unit.posts.helpers import make_brand, seed_post

CAPTION = "Robots in small warehouses: what a year taught us. #Robotics #Ops"


@pytest.fixture
def fake(deps: Deps):  # noqa: ANN201
    zernio = FakeZernio()
    install(zernio)
    deps.settings = deps.settings.model_copy(update={"zernio_api_base": BASE, "publisher": "zernio",
                                                     "performance_source": "zernio"})
    yield zernio
    uninstall()


@pytest.fixture
def admin(make_ctx):  # noqa: ANN001, ANN201
    return make_ctx("alpha-co", "admin", "admin-1")


def _connect(api, ctx, brand_id: str, *channels_accounts: tuple[str, str]) -> None:  # noqa: ANN001
    client = api(ctx)
    saved = client.put("/api/posting-service", json={"api_key": API_KEY})
    assert saved.status_code == 200, saved.text
    for channel, account in channels_accounts:
        picked = client.put(f"/api/brands/{brand_id}/channel-accounts/{channel}/service-account",
                            json={"account_id": account})
        assert picked.status_code == 200, picked.text


def _post(ctx, deps, brand_id: str, kind: str = "image", channels=("linkedin",), slides: int | None = None) -> str:  # noqa: ANN001
    return seed_post(ctx, deps, brand_id, kind=kind, status="approved", channels=channels, slides=slides,
                     captions={channel: CAPTION for channel in channels}).id


def _row(ctx, post_id: str, channel: str = "linkedin") -> models.Publication:  # noqa: ANN001
    with tenant_session(ctx) as session:
        row = session.scalar(select(models.Publication).where(models.Publication.post_id == post_id,
                                                              models.Publication.channel == channel))
        session.expunge(row)
        return row


# --- the client: exact body shapes -------------------------------------------------------------------------------

def test_post_body_for_a_linkedin_carousel_names_the_page_and_the_document_title() -> None:
    body = ZernioService.post_body(ServicePostRequest(
        channel="linkedin", account_id=PAGE_ID, caption=CAPTION, key="pub_1:1", account_urn=ORG_URN,
        media=[MediaRef(type="document", url="https://cdn.test/c.pdf")], title="Lessons", document_title="Lessons",
        scheduled_for=dt.datetime(2027, 1, 5, 9, 0, tzinfo=dt.UTC), metadata={"content0_publication": "pub_1"}))
    assert body == {
        "content": CAPTION, "mediaItems": [{"type": "document", "url": "https://cdn.test/c.pdf"}],
        "platforms": [{"platform": "linkedin", "accountId": PAGE_ID,
                       "platformSpecificData": {"organizationUrn": ORG_URN, "documentTitle": "Lessons"}}],
        "externalId": "pub_1:1", "metadata": {"content0_publication": "pub_1"}, "title": "Lessons",
        "scheduledFor": "2027-01-05T09:00:00Z"}


def test_post_body_for_x_publish_now_uses_twitter_and_no_schedule() -> None:
    body = ZernioService.post_body(ServicePostRequest(
        channel="x", account_id=X_ID, caption="Hi", key="k", publish_now=True,
        media=[MediaRef(type="image", url="https://cdn.test/1.png")]))
    assert body["platforms"] == [{"platform": "twitter", "accountId": X_ID}]
    assert body["publishNow"] is True and "scheduledFor" not in body


def test_accounts_are_read_with_kind_urn_and_state(fake: FakeZernio) -> None:
    fake.set_needs_reconnect(IG_ID)
    accounts = {item.id: item for item in asyncio.run(ZernioService(API_KEY, BASE).list_accounts())}
    assert accounts[PAGE_ID].kind == "organization" and accounts[PAGE_ID].urn == ORG_URN
    assert accounts[PERSONAL_ID].kind == "personal" and accounts[X_ID].channel == "x"
    assert accounts[IG_ID].state == "needs_reconnect"


# --- the key and the accounts ------------------------------------------------------------------------------------

def test_a_bad_key_is_refused_and_a_good_one_is_kept_encrypted(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    client = client_as(admin)
    bad = client.put("/api/posting-service", json={"api_key": "zk_wrong_key"})
    assert bad.status_code == 422 and "key" in bad.json()["error"]["message"].lower()
    good = client.put("/api/posting-service", json={"api_key": API_KEY}).json()["data"]
    assert good["state"] == "connected" and good["source"] == "tenant" and good["key_hint"] == API_KEY[-4:]
    with tenant_session(admin) as session:
        row = session.scalar(select(models.PostingConnection))
        assert API_KEY not in row.key_enc and row.webhook_secret_enc
    editor = admin.__class__(tenant=admin.tenant, actor=admin.actor, role="editor", source="web")
    assert client_as(editor).put("/api/posting-service", json={"api_key": API_KEY}).status_code == 403


def test_accounts_listing_and_picking_rules(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    client = client_as(admin)
    client.put("/api/posting-service", json={"api_key": API_KEY})
    view = client.get(f"/api/brands/{brand_id}/posting").json()["data"]
    by_id = {item["id"]: item for item in view["accounts"]}
    assert by_id[PERSONAL_ID]["pickable"] is False and "personal" in by_id[PERSONAL_ID]["note"]
    assert by_id[PAGE_ID]["pickable"] is True
    assert {item["channel"]: item["state"] for item in view["channels"]} == {
        "linkedin": "not_connected", "x": "not_connected", "instagram": "not_connected"}
    personal = client.put(f"/api/brands/{brand_id}/channel-accounts/linkedin/service-account",
                          json={"account_id": PERSONAL_ID})
    assert personal.status_code == 422 and "company page" in personal.json()["error"]["message"]
    wrong = client.put(f"/api/brands/{brand_id}/channel-accounts/x/service-account", json={"account_id": PAGE_ID})
    assert wrong.status_code == 422
    accounts = client.put(f"/api/brands/{brand_id}/channel-accounts/linkedin/service-account",
                          json={"account_id": PAGE_ID}).json()["data"]
    linkedin = next(item for item in accounts if item["channel"] == "linkedin")
    assert linkedin["mode"] == "publisher" and linkedin["account_name"] == "Acme Robotics"
    link = client.post("/api/posting-service/connect-link", json={"brand_id": brand_id, "channel": "instagram"})
    assert link.status_code == 200 and "/fake-oauth/instagram" in link.json()["data"]["url"]
    assert fake.calls("GET", "/api/v1/connect/instagram")[0]["query"]["redirect_url"].endswith(
        "/connections?connected=instagram")


def test_an_account_that_needs_reconnecting_shows_it(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    fake.set_needs_reconnect(PAGE_ID)
    view = client_as(admin).get(f"/api/brands/{brand_id}/posting").json()["data"]
    assert next(item for item in view["channels"] if item["channel"] == "linkedin")["state"] == "needs_reconnect"


# --- publishing --------------------------------------------------------------------------------------------------

def test_publish_now_uploads_the_files_and_creates_one_post_with_the_key(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    state = client_as(admin).get(f"/api/posts/{post_id}/publishing").json()["data"]
    assert state["publisher"]["state"] == "connected" and state["publisher_channels"] == ["linkedin"]
    done = client_as(admin).post(f"/api/posts/{post_id}/publications/linkedin/publish")
    assert done.status_code == 200, done.text
    publication = done.json()["data"]["publications"][0]
    assert publication["status"] == "published" and publication["url"].startswith(
        "https://www.linkedin.com/feed/update/urn:li:share:")
    creates = fake.calls("POST", "/api/v1/posts")
    assert len(creates) == 1
    body, key = creates[0]["json"], creates[0]["headers"]["idempotency-key"]
    row = _row(admin, post_id)
    assert key == row.idempotency_key == body["externalId"]
    assert body["content"] == CAPTION and body["publishNow"] is True
    assert body["platforms"] == [{"platform": "linkedin", "accountId": PAGE_ID,
                                  "platformSpecificData": {"organizationUrn": ORG_URN}}]
    assert [item["type"] for item in body["mediaItems"]] == ["image"]
    assert fake.calls("POST", "/api/v1/media/presign")[0]["json"]["contentType"] == "image/png"
    assert any(item["path"].startswith("/fake-upload/") and item["bytes"] > 0 for item in fake.requests)
    assert row.external_id and row.service_post_id and row.service_state == "accepted"
    with tenant_session(admin) as session:
        assert session.get(models.Post, post_id).status == "published"


def test_a_carousel_goes_to_linkedin_as_its_pdf(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id, kind="carousel", slides=4)
    client_as(admin).post(f"/api/posts/{post_id}/publications/linkedin/publish")
    body = fake.calls("POST", "/api/v1/posts")[0]["json"]
    assert [item["type"] for item in body["mediaItems"]] == ["document"]
    assert body["platforms"][0]["platformSpecificData"]["documentTitle"]
    assert fake.calls("POST", "/api/v1/media/presign")[0]["json"]["contentType"] == "application/pdf"


def test_scheduling_hands_over_at_once_and_cancel_and_reschedule_reach_zernio(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    at = (utc_now() + dt.timedelta(days=2)).replace(microsecond=0)
    state = client_as(admin).put(f"/api/posts/{post_id}/schedule", json={"at": at.isoformat()}).json()["data"]
    publication = state["publications"][0]
    assert publication["status"] == "scheduled" and publication["handed_over"] is True
    assert publication["service"] == "zernio"
    creates = fake.calls("POST", "/api/v1/posts")
    assert len(creates) == 1 and creates[0]["json"]["scheduledFor"] == at.isoformat().replace("+00:00", "Z")
    tick_tenant(admin.tenant, utc_now() + dt.timedelta(minutes=10))       # nothing to do: Zernio holds it
    assert len(fake.calls("POST", "/api/v1/posts")) == 1
    upcoming = client_as(admin).get("/api/publishing/upcoming").json()["data"]
    assert [item["post_id"] for item in upcoming] == [post_id] and upcoming[0]["handed_over"] is True
    later = at + dt.timedelta(days=1)
    client_as(admin).put(f"/api/posts/{post_id}/schedule", json={"at": later.isoformat()})
    puts = [item for item in fake.requests if item["method"] == "PUT" and item["path"].startswith("/api/v1/posts/")]
    assert puts and puts[-1]["json"] == {"scheduledFor": later.isoformat().replace("+00:00", "Z")}
    assert len(fake.calls("POST", "/api/v1/posts")) == 1
    remote_id = _row(admin, post_id).service_post_id
    gone = client_as(admin).delete(f"/api/posts/{post_id}/schedule")
    assert gone.status_code == 200 and remote_id not in fake.posts
    row = _row(admin, post_id)
    assert row.status == "ready_to_post" and row.service_state == "none" and row.idempotency_key.endswith(":2")


def test_cancel_is_refused_inside_two_minutes(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    soon = utc_now() + dt.timedelta(seconds=60)
    client_as(admin).put(f"/api/posts/{post_id}/schedule", json={"at": soon.isoformat()})
    refused = client_as(admin).delete(f"/api/posts/{post_id}/schedule")
    assert refused.status_code == 409 and "2 minutes" in refused.json()["error"]["message"]


def test_an_approval_on_a_slot_is_handed_over_by_the_tick(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    from content0.contracts.publishing import ScheduleRequest
    from content0.publishing import service

    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    with tenant_session(admin) as session:                 # as on_approved leaves it: scheduled, not handed over
        post = session.get(models.Post, post_id)
        service._schedule_row(session, post, "linkedin", utc_now() + dt.timedelta(days=1))
    assert fake.calls("POST", "/api/v1/posts") == []
    tick_tenant(admin.tenant)
    assert len(fake.calls("POST", "/api/v1/posts")) == 1 and _row(admin, post_id).service_state == "accepted"
    tick_tenant(admin.tenant)
    assert len(fake.calls("POST", "/api/v1/posts")) == 1
    del ScheduleRequest


# --- never twice (A225) ------------------------------------------------------------------------------------------

def _scheduled_row(admin, deps, client_as) -> tuple[str, str]:  # noqa: ANN001
    from content0.publishing import service

    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    with tenant_session(admin) as session:
        post = session.get(models.Post, post_id)
        row = service._schedule_row(session, post, "linkedin", utc_now() + dt.timedelta(days=1))
        return post_id, row.id


def test_timeout_after_the_post_was_made_then_retry_adopts_it_and_posts_once(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    post_id, publication_id = _scheduled_row(admin, deps, client_as)
    fake.timeout_after.add(("POST", "/api/v1/posts"))
    assert handoff.submit(admin, publication_id) == "unknown"
    assert len(fake.posts) == 1                                   # Zernio made it; the answer was lost
    row = _row(admin, post_id)
    assert row.service_state == "unknown" and row.service_post_id is None
    later = utc_now() + dt.timedelta(minutes=30)                 # past the retry wait
    assert handoff.submit(admin, publication_id, now=later) == "accepted"
    assert len(fake.calls("POST", "/api/v1/posts")) == 1         # reconciled by externalId, never sent again
    assert fake.calls("GET", "/api/v1/posts")[0]["query"]["externalId"] == row.idempotency_key
    row = _row(admin, post_id)
    assert row.service_state == "accepted" and row.service_post_id == next(iter(fake.posts))
    tick_tenant(admin.tenant, later + dt.timedelta(minutes=5))
    assert len(fake.calls("POST", "/api/v1/posts")) == 1 and len(fake.posts) == 1


def test_timeout_before_anything_was_sent_then_retry_creates_it_once(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    post_id, publication_id = _scheduled_row(admin, deps, client_as)
    fake.timeout_before.add(("POST", "/api/v1/posts"))
    assert handoff.submit(admin, publication_id) in ("retry", "unknown")
    assert fake.posts == {}
    tick_tenant(admin.tenant, utc_now() + dt.timedelta(minutes=30))
    assert len(fake.posts) == 1 and _row(admin, post_id).service_state == "accepted"
    keys = {item["headers"].get("idempotency-key") for item in fake.calls("POST", "/api/v1/posts")}
    assert keys == {_row(admin, post_id).idempotency_key}


def test_a_5xx_on_create_is_unclear_and_the_same_key_is_reused(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    post_id, publication_id = _scheduled_row(admin, deps, client_as)
    fake.fail_next[("POST", "/api/v1/posts")] = 503
    assert handoff.submit(admin, publication_id) == "unknown"
    assert handoff.submit(admin, publication_id, now=utc_now() + dt.timedelta(minutes=30)) == "accepted"
    calls = fake.calls("POST", "/api/v1/posts")
    assert len(calls) == 2 and len(fake.posts) == 1
    assert calls[0]["headers"]["idempotency-key"] == calls[1]["headers"]["idempotency-key"]


def test_zernios_idempotency_returns_the_original_post_for_the_same_key(fake: FakeZernio) -> None:
    service = ZernioService(API_KEY, BASE)
    request = ServicePostRequest(channel="linkedin", account_id=PAGE_ID, caption="x", media=[], key="pub_z:1",
                                 scheduled_for=utc_now() + dt.timedelta(days=3))
    first = asyncio.run(service.create_post(request))
    second = asyncio.run(service.create_post(request))
    assert first.id == second.id and len(fake.posts) == 1


def test_a_refusal_fails_with_the_reason_and_the_pack_stays(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    fake.set_needs_reconnect(PAGE_ID)
    state = client_as(admin).post(f"/api/posts/{post_id}/publications/linkedin/publish").json()["data"]
    publication = state["publications"][0]
    assert publication["status"] == "failed" and publication["error"]["code"] == "needs_reconnect"
    with tenant_session(admin) as session:
        account = session.scalar(select(models.ChannelAccount).where(models.ChannelAccount.channel == "linkedin"))
        assert account.account_state == "needs_reconnect"
    assert client_as(admin).get(f"/api/posts/{post_id}/pack").status_code == 200
    by_hand = client_as(admin).post(f"/api/publications/{publication['id']}/by-hand").json()["data"]
    assert by_hand["publications"][0]["status"] == "ready_to_post"


def test_without_a_key_scheduling_stays_on_the_pack(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    post_id = _post(admin, deps, brand_id)
    state = client_as(admin).get(f"/api/posts/{post_id}/publishing").json()["data"]
    assert state["publisher"]["state"] == "not_connected" and "Zernio" in state["publisher"]["reason"]
    at = utc_now() + dt.timedelta(minutes=1)
    client_as(admin).put(f"/api/posts/{post_id}/schedule", json={"at": at.isoformat()})
    tick_tenant(admin.tenant, at + dt.timedelta(minutes=1))
    assert _row(admin, post_id).status == "ready_to_post" and fake.requests == []


def test_editing_an_approved_scheduled_post_deletes_zernios_copy(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    from content0.publishing.service import cancel_pending

    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    client_as(admin).put(f"/api/posts/{post_id}/schedule",
                         json={"at": (utc_now() + dt.timedelta(days=1)).isoformat()})
    assert len(fake.posts) == 1
    with tenant_session(admin) as session:
        cancel_pending(session, admin, post_id)
    tick_tenant(admin.tenant)
    assert fake.posts == {} and _row(admin, post_id).service_state == "none"


# --- webhooks (A226) ---------------------------------------------------------------------------------------------

def _hook(admin, fake, client_as, deps):  # noqa: ANN001, ANN202
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    client_as(admin).put(f"/api/posts/{post_id}/schedule",
                         json={"at": (utc_now() + dt.timedelta(days=1)).isoformat()})
    with tenant_session(admin) as session:
        connection = session.scalar(select(models.PostingConnection))
        connection_id = connection.id
    from content0.publishing import posting

    secret = posting.webhook_secret(admin, connection_id)
    remote_id = _row(admin, post_id).service_post_id
    return post_id, connection_id, secret, remote_id


def test_a_signed_webhook_marks_the_post_published_with_its_link(fake, admin, deps, client_as, client) -> None:  # noqa: ANN001
    post_id, connection_id, secret, remote_id = _hook(admin, fake, client_as, deps)
    fake.publish(remote_id)
    payload = fake.webhook_payload(remote_id)
    body = json.dumps(payload).encode()
    url = f"/hooks/zernio/{admin.tenant}/{connection_id}"
    headers = {"X-Zernio-Event": "post.published", "X-Zernio-Event-Id": payload["id"],
               "X-Zernio-Signature": fake.sign(body, secret), "Content-Type": "application/json"}
    assert client.post(url, content=body, headers={**headers, "X-Zernio-Signature": "0" * 64}).status_code == 401
    assert _row(admin, post_id).status == "scheduled"
    answer = client.post(url, content=body, headers=headers)
    assert answer.status_code == 200 and answer.json()["result"] == "published"
    row = _row(admin, post_id)
    assert row.status == "published" and row.url == fake.posts[remote_id]["platforms"][0]["platformPostUrl"]
    again = client.post(url, content=body, headers=headers)
    assert again.status_code == 200 and again.json()["result"] == "duplicate"


def test_a_webhook_for_an_unknown_tenant_is_404_and_creates_nothing(fake, client) -> None:  # noqa: ANN001
    from content0.db.system import list_tenants

    before = list_tenants()
    answer = client.post("/hooks/zernio/nobody-here/pc_x", content=b"{}", headers={"X-Zernio-Signature": "ab"})
    assert answer.status_code == 404 and list_tenants() == before


def test_polling_is_the_fallback_when_no_webhook_arrives(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    post_id, _, _, remote_id = _hook(admin, fake, client_as, deps)
    row = _row(admin, post_id)
    fake.publish(remote_id)
    tick_tenant(admin.tenant, row.scheduled_at + dt.timedelta(minutes=1))
    assert _row(admin, post_id).status == "published"


# --- reading the page (A227) -------------------------------------------------------------------------------------

def test_page_posts_are_read_into_the_property_with_numbers_and_history(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    client = client_as(admin)
    # picking the page on Connections is enough: its property is there, ready to read (no adding it by hand)
    listed = client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
    linkedin = [item for item in listed if item["kind"] == "linkedin"]
    assert len(linkedin) == 1 and linkedin[0]["service_account"] == "Acme Robotics"
    property_id = linkedin[0]["id"]
    again_listed = client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
    assert len([item for item in again_listed if item["kind"] == "linkedin"]) == 1   # listing twice adds nothing
    first = client.post(f"/api/properties/{property_id}/read-service").json()["data"]
    assert first["imported"] == 3 and first["updated"] == 0
    items = client.get(f"/api/properties/{property_id}/items").json()["data"]["items"]
    assert {item["origin"] for item in items} == {"service"}
    sorted_items = sorted(items, key=lambda item: -(item["metrics"] or {}).get("impressions", 0))
    assert sorted_items[0]["metrics"]["impressions"] == 39 and sorted_items[0]["metrics"]["reactions"] == 3
    again = client.post(f"/api/properties/{property_id}/read-service").json()["data"]
    assert again["imported"] == 0 and again["updated"] == 3
    with tenant_session(admin) as session:
        assert len(session.scalars(select(models.ItemMetric)).all()) == 3        # unchanged numbers: no new rows
    fake.external[0]["analytics"]["impressions"] = 50
    client.post(f"/api/properties/{property_id}/read-service")
    with tenant_session(admin) as session:
        assert len(session.scalars(select(models.ItemMetric)).all()) == 4


def test_a_date_set_by_hand_shows_as_known_and_survives_the_next_read(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    """A239: LinkedIn's export does not have the newest posts yet, so a person says when one went out."""
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    client = client_as(admin)
    property_id = next(item["id"] for item in client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
                       if item["kind"] == "linkedin")
    client.post(f"/api/properties/{property_id}/read-service")
    item = client.get(f"/api/properties/{property_id}/items").json()["data"]["items"][0]
    path = f"/api/properties/{property_id}/items/{item['id']}"
    right = utc_now().replace(microsecond=0) - dt.timedelta(days=2)
    later = (utc_now() + dt.timedelta(days=1)).isoformat()
    assert client.patch(path, json={"published_at": later}).status_code == 422
    assert client.patch(path, json={"published_at": right.isoformat()}).status_code == 200

    def shown() -> dict:
        start, end = (right - dt.timedelta(days=2)).date(), (right + dt.timedelta(days=2)).date()
        found = client.get(f"/api/calendar/entries?brand_id={brand_id}&from={start}&to={end}").json()["data"]
        return next(entry for entry in found["published"] if entry["item_id"] == item["id"])

    assert dt.datetime.fromisoformat(shown()["published_at"]) == right and not shown().get("date_unconfirmed")
    client.post(f"/api/properties/{property_id}/read-service")
    assert dt.datetime.fromisoformat(shown()["published_at"]) == right and not shown().get("date_unconfirmed")


def test_numbers_of_contents_own_posts_are_stored_as_source_readings(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    client_as(admin).post(f"/api/posts/{post_id}/publications/linkedin/publish")
    from content0.performance.service import refresh_from_source

    assert refresh_from_source(admin) == 1
    metrics = client_as(admin).get(f"/api/posts/{post_id}/metrics").json()["data"]
    latest = metrics["channels"][0]["latest"]
    assert latest["origin"] == "source" and latest["impressions"] == 120 and latest["follows"] == 1


def test_the_tick_reads_social_properties_daily(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))              # picking the page adds its property
    tick_tenant(admin.tenant)
    with tenant_session(admin) as session:
        assert len(session.scalars(select(models.PropertyItem)).all()) == 3
    calls = len(fake.calls("GET", "/api/v1/analytics"))
    tick_tenant(admin.tenant)
    assert len(fake.calls("GET", "/api/v1/analytics")) == calls               # read at most once a day


# --- the Calendar (A230) -----------------------------------------------------------------------------------------

def _range() -> tuple[str, str]:
    today = utc_now().date()
    return (today - dt.timedelta(days=30)).isoformat(), (today + dt.timedelta(days=10)).isoformat()


def test_page_posts_and_zernio_scheduled_posts_show_on_the_calendar(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    client = client_as(admin)
    published_id = _post(admin, deps, brand_id)
    assert client.post(f"/api/posts/{published_id}/publications/linkedin/publish").status_code == 200
    scheduled_id = _post(admin, deps, brand_id)                       # content0's own hand-off: never "external"
    assert client.put(f"/api/posts/{scheduled_id}/schedule",
                      json={"at": (utc_now() + dt.timedelta(days=2)).isoformat()}).status_code == 200
    fake.schedule_external("Webinar on Thursday: robots for small warehouses.", utc_now() + dt.timedelta(days=3))
    fake.schedule_external("Already due", utc_now() - dt.timedelta(minutes=5))
    property_id = next(item["id"] for item in client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
                       if item["kind"] == "linkedin")
    read = client.post(f"/api/properties/{property_id}/read-service").json()["data"]
    assert read["scheduled"] == 1
    start, end = _range()
    body = client.get(f"/api/calendar/entries?brand_id={brand_id}&from={start}&to={end}").json()["data"]
    assert {"items", "total", "timezone", "published", "scheduled_external"} <= set(body)
    service = [entry for entry in body["published"] if not entry.get("post_id")]
    own = [entry for entry in body["published"] if entry.get("post_id")]
    assert len(service) == 3 and all(entry.get("item_id") and entry.get("url") for entry in service)
    top = max(service, key=lambda entry: entry["numbers"].get("impressions", 0))
    assert top["numbers"]["impressions"] == 39 and top["numbers"]["reactions"] == 3 and top["channel"] == "linkedin"
    assert top["text"].startswith("Robots that sort parcels")
    # content0's published post is on the page too: shown once, as content0's, with Zernio's numbers
    assert [entry["post_id"] for entry in own] == [published_id] and own[0]["numbers"]["impressions"] == 120
    assert [entry["text"] for entry in body["scheduled_external"]] == ["Webinar on Thursday: robots for small "
                                                                       "warehouses."]
    assert body["scheduled_external"][0]["service"] == "zernio"
    # a page post read before content0 knew it was its own: matched by live link, shown once
    with tenant_session(admin) as session:
        item = session.scalar(select(models.PropertyItem).where(models.PropertyItem.id == top["item_id"]))
        row = session.scalar(select(models.Publication).where(models.Publication.post_id == published_id))
        row.url = item.url + "?utm=x"
    again = client.get(f"/api/calendar/entries?brand_id={brand_id}&from={start}&to={end}").json()["data"]
    assert top["item_id"] not in {entry.get("item_id") for entry in again["published"]}
    # gone from Zernio (published or deleted there): gone from the Calendar at the next read
    for remote in [post for post in fake.posts.values() if post["externalId"] is None]:
        remote["status"] = "cancelled"
    assert client.post(f"/api/properties/{property_id}/read-service").json()["data"]["scheduled"] == 0
    final = client.get(f"/api/calendar/entries?brand_id={brand_id}&from={start}&to={end}").json()["data"]
    assert final["scheduled_external"] == []


def _export_csv(*rows: tuple[str, str, str]) -> dict:
    lines = ["Post title,Post link,Created date,Impressions"]
    lines += [f'"{title}",https://www.linkedin.com/feed/update/urn:li:activity:{number},{day},77'
              for title, number, day in rows]
    return {"file": ("export.csv", "\n".join(lines).encode(), "text/csv")}


def test_a_post_scheduled_on_linkedin_moves_to_the_day_it_went_live(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    """A231: Zernio dates a post by its creation (30 Nov); LinkedIn's activity id says it went live on 22 Dec."""
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    client = client_as(admin)
    fake._external_rows(PAGE_ID)
    row, other = fake.external[0], fake.external[1]
    for remote, number, when, text in ((row, "7533133382369771520", "2026-11-30T11:42:37.427Z",
                                        "Is your leadership team aligned on AI?\n\nOnly 1 in 4 say so."),
                                       (other, "7533133062461825024", "2026-11-30T11:41:21.171Z",
                                        "AI capability isn\u2019t plateauing.\n\nStanford says.")):
        remote["platformPostUrl"] = f"https://www.linkedin.com/feed/update/urn:li:share:{number}"
        remote["publishedAt"], remote["content"] = when, text
        for part in remote["platforms"]:
            part["platformPostUrl"] = remote["platformPostUrl"]
    property_id = next(item["id"] for item in client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
                       if item["kind"] == "linkedin")
    read = f"/api/properties/{property_id}/read-service"
    entries = f"/api/calendar/entries?brand_id={brand_id}&from=2026-11-25&to=2026-12-31"
    assert client.post(read).status_code == 200

    def shown(opening: str) -> list[dict]:
        found = client.get(entries).json()["data"]["published"]
        return [entry for entry in found if entry["text"].startswith(opening)]

    before = shown("Is your leadership")
    assert [entry["local_date"] for entry in before] == ["2026-11-30"] and before[0]["date_unconfirmed"] is True

    export = _export_csv(("Is your leadership team aligned on AI? Only 1 in", "7541087706014142465", "12/22/2026"),
                         ("A post Zernio does not list at all, made on LinkedIn", "7541450049931792384", "12/23/2026"))
    answer = client.post("/api/properties/linkedin-export", data={"property_id": property_id}, files=export)
    result = answer.json()["data"]
    assert (result["imported"], result["updated"], result["dates_fixed"]) == (1, 1, 1)
    after = shown("Is your leadership")
    assert [entry["local_date"] for entry in after] == ["2026-12-22"]              # moved, not added a second time
    assert not after[0].get("date_unconfirmed") and "Only 1 in 4 say so." in after[0]["text"]
    assert [entry["local_date"] for entry in shown("A post Zernio does not")] == ["2026-12-23"]
    assert shown("AI capability")[0]["date_unconfirmed"] is True                    # not in the file: still open

    assert client.post(read).status_code == 200                                     # a later read keeps the real date
    again = shown("Is your leadership")
    assert [entry["local_date"] for entry in again] == ["2026-12-22"] and not again[0].get("date_unconfirmed")
    second = client.post("/api/properties/linkedin-export", data={"property_id": property_id}, files=export)
    assert (second.json()["data"]["imported"], second.json()["data"]["dates_fixed"]) == (0, 0)


def test_a_post_the_export_brought_first_is_not_added_again_by_a_read(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    client = client_as(admin)
    fake._external_rows(PAGE_ID)
    row = fake.external[0]
    row["content"] = "Is your leadership team aligned on AI? Only 1 in 4."
    row["publishedAt"] = "2026-11-30T11:42:37.427Z"
    row["platformPostUrl"] = "https://www.linkedin.com/feed/update/urn:li:share:7533133382369771520"
    for part in row["platforms"]:
        part["platformPostUrl"] = row["platformPostUrl"]
    property_id = next(item["id"] for item in client.get(f"/api/properties?brand_id={brand_id}").json()["data"]["items"]
                       if item["kind"] == "linkedin")
    client.post("/api/properties/linkedin-export", data={"property_id": property_id}, files=_export_csv(
        ("Is your leadership team aligned on AI? Only 1", "7541087706014142465", "12/22/2026")))
    assert client.post(f"/api/properties/{property_id}/read-service").json()["data"]["imported"] == 2
    found = client.get(f"/api/calendar/entries?brand_id={brand_id}&from=2026-11-25&to=2026-12-31").json()["data"]
    mine = [entry for entry in found["published"] if entry["text"].startswith("Is your leadership")]
    assert [entry["local_date"] for entry in mine] == ["2026-12-22"] and "share" in mine[0]["url"]


def test_the_calendar_entries_of_another_tenants_brand_do_not_exist(fake, admin, deps, client_as, make_ctx) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    start, end = _range()
    other = make_ctx("beta-co", "admin", "admin-9")
    answer = client_as(other).get(f"/api/calendar/entries?brand_id={brand_id}&from={start}&to={end}")
    assert answer.status_code == 404


# --- MCP ---------------------------------------------------------------------------------------------------------

def test_publish_post_tool_needs_the_editor_role_and_publishes(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    tool = BY_NAME["publish_post"]
    assert tool.role == "editor" and tool.write is True
    brand_id = make_brand(admin, deps)
    _connect(client_as, admin, brand_id, ("linkedin", PAGE_ID))
    post_id = _post(admin, deps, brand_id)
    result = tool.run(admin, {"post_id": post_id})
    assert result["publishing"]["channels"][0]["status"] == "published"
    pack = BY_NAME["get_ready_to_post_pack"].run(admin, {"post_id": post_id})
    assert pack["publishing"]["channels"][0]["live_url"].startswith("https://www.linkedin.com/")
