"""Phase 4 publishing: approve → (scheduled from the slot) → due → ready to post → mark as published; the hand-off
to a connected publisher through the one interface; "due today"; roles and tenants."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.jobs.schedule import tick_tenant
from content0.publishing import service as publishing
from tests.fakes.fake_publisher import FakePublisher
from tests.unit.posts.helpers import make_brand, seed_post

LINK = "https://www.linkedin.com/feed/update/urn:li:activity:1"


def _approve(api, post_id: str):
    response = api.post(f"/api/posts/{post_id}/status", json={"status": "approved"})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _slot(ctx, brand_id: str, at: dt.datetime, channel: str = "linkedin") -> str:
    with tenant_session(ctx) as session:
        slot = models.CalendarSlot(brand_id=brand_id, starts_at=at, channel=channel, status="produced")
        session.add(slot)
        session.flush()
        return slot.id


def _link_slot(ctx, post_id: str, slot_id: str) -> None:
    with tenant_session(ctx) as session:
        session.get(models.Post, post_id).slot_id = slot_id


def _publications(ctx, post_id: str) -> dict[str, models.Publication]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.Publication).where(models.Publication.post_id == post_id)).all()
        session.expunge_all()
        return {row.channel: row for row in rows}


def _status(ctx, post_id: str) -> str:
    with tenant_session(ctx) as session:
        return session.get(models.Post, post_id).status


def test_approving_a_slot_post_schedules_it_at_the_slot_and_the_tick_makes_it_ready(alpha, wiring, jobs,
                                                                                    client_as):
    brand_id = make_brand(alpha, wiring)
    at = utc_now() + dt.timedelta(hours=2)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review")
    _link_slot(alpha, seeded.id, _slot(alpha, brand_id, at))
    api = client_as(alpha)

    assert _approve(api, seeded.id)["status"] == "scheduled"
    state = api.get(f"/api/posts/{seeded.id}/publishing").json()["data"]
    assert state["post_status"] == "scheduled" and state["publisher"]["state"] == "not_connected"
    assert {(p["channel"], p["status"]) for p in state["publications"]} == {("linkedin", "scheduled"),
                                                                            ("x", "scheduled")}
    assert all(p["scheduled_at"] == state["suggested_at"] for p in state["publications"])

    assert tick_tenant(alpha.tenant, at - dt.timedelta(minutes=1)).publications["ready"] == 0
    assert tick_tenant(alpha.tenant, at + dt.timedelta(minutes=1)).publications["ready"] == 2
    assert {row.status for row in _publications(alpha, seeded.id).values()} == {"ready_to_post"}
    assert tick_tenant(alpha.tenant, at + dt.timedelta(minutes=2)).publications["ready"] == 0   # idempotent
    # the pack stays available while scheduled
    assert api.get(f"/api/posts/{seeded.id}/pack").status_code == 200


def test_marking_every_channel_published_publishes_the_post_and_records_the_link_on_the_slot(alpha, wiring,
                                                                                             jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review")
    slot_id = _slot(alpha, brand_id, utc_now() - dt.timedelta(minutes=5))
    _link_slot(alpha, seeded.id, slot_id)
    api = client_as(alpha)
    _approve(api, seeded.id)

    bad = api.post(f"/api/posts/{seeded.id}/publications/linkedin/published", json={"url": "javascript:alert(1)"})
    assert bad.status_code == 422
    first = api.post(f"/api/posts/{seeded.id}/publications/linkedin/published", json={"url": LINK})
    assert first.status_code == 200, first.text
    assert first.json()["data"]["post_status"] == "scheduled"
    with tenant_session(alpha) as session:
        slot = session.get(models.CalendarSlot, slot_id)
        assert (slot.status, slot.published_url) == ("published", LINK)
    second = api.post(f"/api/posts/{seeded.id}/publications/x/published", json={"url": "https://x.com/a/status/2"})
    assert second.json()["data"]["post_status"] == "published"
    rows = _publications(alpha, seeded.id)
    assert rows["linkedin"].url == LINK and rows["linkedin"].published_by == alpha.actor.sub
    assert rows["linkedin"].published_at is not None
    assert _status(alpha, seeded.id) == "published"
    # A193: a published post is read-only; the pack still answers
    edit = api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "changed"})
    assert edit.status_code == 409
    assert api.get(f"/api/posts/{seeded.id}/pack").status_code == 200
    # undo one channel: back to scheduled-or-approved, the slot forgets the link
    undo = api.delete(f"/api/posts/{seeded.id}/publications/linkedin/published")
    assert undo.json()["data"]["post_status"] in ("approved", "scheduled")
    with tenant_session(alpha) as session:
        assert session.get(models.CalendarSlot, slot_id).published_url is None


def test_an_approved_post_without_a_slot_can_be_published_straight_from_the_pack(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("linkedin",))
    api = client_as(alpha)

    state = api.get(f"/api/posts/{seeded.id}/publishing").json()["data"]
    assert state["publications"] == [] and state["suggested_at"] is None
    done = api.post(f"/api/posts/{seeded.id}/publications/linkedin/published", json={"url": LINK})
    assert done.json()["data"]["post_status"] == "published"
    assert api.get("/api/posts?status=published").json()["data"]["total"] == 1


def test_scheduling_by_hand_unscheduling_and_refusals(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    draft = seed_post(alpha, wiring, brand_id)
    approved = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)
    at = (utc_now() + dt.timedelta(days=1)).isoformat()

    assert api.put(f"/api/posts/{draft.id}/schedule", json={"at": at}).status_code == 409
    assert api.post(f"/api/posts/{draft.id}/publications/x/published", json={"url": LINK}).status_code == 409
    assert api.post(f"/api/posts/{approved.id}/publications/instagram/published",
                    json={"url": LINK}).status_code == 422
    scheduled = api.put(f"/api/posts/{approved.id}/schedule", json={"at": at}).json()["data"]
    assert scheduled["post_status"] == "scheduled" and len(scheduled["publications"]) == 2
    back = api.delete(f"/api/posts/{approved.id}/schedule").json()["data"]
    assert back["post_status"] == "approved"
    assert {p["status"] for p in back["publications"]} == {"ready_to_post"}


def test_editing_a_scheduled_post_returns_it_to_draft_and_cancels_its_publications(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)
    api.put(f"/api/posts/{seeded.id}/schedule", json={"at": (utc_now() + dt.timedelta(hours=3)).isoformat()})

    response = api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "A new caption"})

    assert response.status_code == 200, response.text
    assert _status(alpha, seeded.id) == "draft"
    assert {row.status for row in _publications(alpha, seeded.id).values()} == {"cancelled"}
    assert api.get(f"/api/posts/{seeded.id}/publishing").json()["data"]["publications"] == []


def test_due_today_lists_what_to_post_now_earliest_first(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    early = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",), title="Early")
    later = seed_post(alpha, wiring, brand_id, status="approved", channels=("linkedin",), title="Later")
    seed_post(alpha, wiring, brand_id, status="approved", channels=("x",), title="No time")
    tomorrow = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",), title="Tomorrow")
    api = client_as(alpha)
    now = utc_now()
    api.put(f"/api/posts/{later.id}/schedule", json={"at": (now - dt.timedelta(minutes=1)).isoformat()})
    api.put(f"/api/posts/{early.id}/schedule", json={"at": (now - dt.timedelta(minutes=30)).isoformat()})
    api.put(f"/api/posts/{tomorrow.id}/schedule", json={"at": (now + dt.timedelta(days=2)).isoformat()})

    due = api.get("/api/publishing/due").json()["data"]

    assert [item["title"] for item in due["items"]] == ["Early", "Later"]
    assert due["items"][0]["channel"] == "x" and due["items"][0]["thumbnail"]["url"].startswith("/api/files/")
    assert due["unscheduled"] == 1


def test_a_connected_publisher_gets_the_pack_once_with_one_key_across_retries(alpha, wiring, jobs, client_as):
    publisher = FakePublisher(script=["retry", "retry", "ok"])
    wiring.providers.publisher = publisher
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)
    assert api.put(f"/api/brands/{brand_id}/channel-accounts/x",
                   json={"handle": "@example", "mode": "publisher"}).status_code == 200
    at = utc_now() - dt.timedelta(minutes=1)
    api.put(f"/api/posts/{seeded.id}/schedule", json={"at": at.isoformat()})

    now = utc_now()
    tick_tenant(alpha.tenant, now)                                       # x: retry 1; linkedin: by hand
    rows = _publications(alpha, seeded.id)
    assert (rows["linkedin"].status, rows["x"].status) == ("ready_to_post", "scheduled")
    tick_tenant(alpha.tenant, now + dt.timedelta(minutes=1))             # not yet: waiting 2 minutes
    assert len(publisher.requests) == 1
    tick_tenant(alpha.tenant, now + dt.timedelta(minutes=3))             # retry 2
    tick_tenant(alpha.tenant, now + dt.timedelta(minutes=10))            # published
    tick_tenant(alpha.tenant, now + dt.timedelta(minutes=30))            # nothing more

    assert len(publisher.requests) == 3
    assert {request.idempotency_key for request in publisher.requests} == {rows["x"].idempotency_key}
    request = publisher.requests[0]
    assert request.pack.channel == "x" and request.account == "@example"
    assert request.pack.caption == seeded_caption(alpha, seeded.id, "x")
    rows = _publications(alpha, seeded.id)
    assert rows["x"].status == "published" and rows["x"].url.startswith("https://social.example/x/")


def seeded_caption(ctx, post_id: str, channel: str) -> str:
    with tenant_session(ctx) as session:
        return session.scalar(select(models.PostCaption.text).where(models.PostCaption.post_id == post_id,
                                                                    models.PostCaption.channel == channel))


def test_a_permanent_failure_ends_failed_and_can_be_posted_by_hand(alpha, wiring, jobs, client_as):
    publisher = FakePublisher(script=["fail"])
    wiring.providers.publisher = publisher
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    api.put(f"/api/brands/{brand_id}/channel-accounts/x", json={"mode": "publisher"})
    api.put(f"/api/posts/{seeded.id}/schedule", json={"at": (utc_now() - dt.timedelta(minutes=1)).isoformat()})

    tick_tenant(alpha.tenant, utc_now())
    row = _publications(alpha, seeded.id)["x"]
    assert row.status == "failed" and row.error["code"] == "stand_in_failure"
    moved = api.post(f"/api/publications/{row.id}/by-hand").json()["data"]
    assert moved["publications"][0]["status"] == "ready_to_post"
    tick_tenant(alpha.tenant, utc_now())
    assert len(publisher.requests) == 1


def test_a_connected_publisher_is_not_called_for_a_channel_posted_by_hand_or_far_too_late(alpha, wiring, jobs,
                                                                                          client_as):
    publisher = FakePublisher()
    wiring.providers.publisher = publisher
    brand_id = make_brand(alpha, wiring)
    by_hand = seed_post(alpha, wiring, brand_id, status="approved", channels=("linkedin",))
    late = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    api.put(f"/api/brands/{brand_id}/channel-accounts/x", json={"mode": "publisher"})
    api.put(f"/api/posts/{by_hand.id}/schedule", json={"at": (utc_now() - dt.timedelta(minutes=1)).isoformat()})
    api.put(f"/api/posts/{late.id}/schedule", json={"at": (utc_now() - dt.timedelta(hours=30)).isoformat()})

    tick_tenant(alpha.tenant, utc_now())

    assert publisher.requests == []
    assert _publications(alpha, late.id)["x"].status == "ready_to_post"


def test_with_no_publisher_the_stand_in_is_never_called(alpha, wiring, jobs, client_as):
    publisher = FakePublisher(connected=False)
    wiring.providers.publisher = publisher
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    api.put(f"/api/brands/{brand_id}/channel-accounts/x", json={"mode": "publisher"})
    api.put(f"/api/posts/{seeded.id}/schedule", json={"at": (utc_now() - dt.timedelta(minutes=1)).isoformat()})

    publishing.process_due(alpha, utc_now())

    assert publisher.requests == [] and _publications(alpha, seeded.id)["x"].status == "ready_to_post"


def test_roles_and_tenants(alpha, beta, make_ctx, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    viewer = make_ctx(alpha.tenant, role="viewer", sub="viewer-1")
    editor = make_ctx(alpha.tenant, role="editor", sub="editor-1")
    at = (utc_now() + dt.timedelta(hours=1)).isoformat()

    assert client_as(viewer).put(f"/api/posts/{seeded.id}/schedule", json={"at": at}).status_code == 403
    assert client_as(viewer).post(f"/api/posts/{seeded.id}/publications/x/published",
                                  json={"url": LINK}).status_code == 403
    assert client_as(editor).put(f"/api/brands/{brand_id}/channel-accounts/x",
                                 json={"mode": "publisher"}).status_code == 403
    assert client_as(viewer).get(f"/api/posts/{seeded.id}/publishing").status_code == 200
    other = client_as(beta)
    assert other.get(f"/api/posts/{seeded.id}/publishing").status_code == 404
    assert other.post(f"/api/posts/{seeded.id}/publications/x/published", json={"url": LINK}).status_code == 404
    assert other.get(f"/api/brands/{brand_id}/channel-accounts").status_code == 404
    assert other.get("/api/publishing/due").json()["data"]["unscheduled"] == 0
