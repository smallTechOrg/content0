"""A237: what is on the page is what a person last confirmed. Edits, moves, lost answers and deletes around a post
the posting service holds: one copy, at the time content0 shows, or an error that says otherwise."""
# ruff: noqa: F811 - fixtures imported from the Figma tests

from __future__ import annotations

import copy
import datetime as dt
import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from content0.clock import utc_now
from content0.contracts.api import PostPatch
from content0.contracts.publishing import ApproveAndSchedule, ScheduleRequest
from content0.db import models
from content0.db.session import tenant_session
from content0.jobs.schedule import tick_tenant
from content0.posts import upload
from content0.posts.service import update_post
from content0.properties.service_reader import read_from_service
from content0.providers.posting.zernio import ZernioService, post_of
from content0.publishing import handoff
from content0.publishing import service as publishing
from tests.fakes import fake_zernio as zernio
from tests.integration.figma.test_figma_posts import (  # noqa: F401 - some are fixtures
    CAPTION,
    _add,
    _data,
    _import,
    _pick,
    _published,
    _tomorrow,
    admin,
    fake,
    page,
    web,
)
from tests.unit.posts.helpers import make_brand

POSTS = "/api/v1/posts"
NEW_CAPTION = "The corrected caption, which is the one that must go out."


def _post(web, admin, deps) -> str:  # noqa: ANN001
    brand = make_brand(admin, deps)
    _pick(web, brand)
    return _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]


def _go(web, post_id: str, at: str) -> dict:  # noqa: ANN001
    return _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": at}))


def _edit(web, post_id: str) -> None:  # noqa: ANN001
    assert web.put(f"/api/posts/{post_id}/captions/linkedin", json={"text": NEW_CAPTION}).status_code == 200


def _row(admin) -> models.Publication:  # noqa: ANN001
    with tenant_session(admin) as session:
        return session.scalar(select(models.Publication))


def _ticks(admin, hours: float = 0.5) -> None:  # noqa: ANN001
    for step in range(3):
        tick_tenant(admin.tenant, utc_now() + dt.timedelta(hours=hours, minutes=10 * step))


def _only(page) -> dict:  # noqa: ANN001
    assert len(page.posts) == 1, [(post["content"][:20], post["scheduledFor"]) for post in page.posts.values()]
    return next(iter(page.posts.values()))


def test_an_edited_post_scheduled_again_replaces_the_old_version(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    later = _tomorrow(48)
    _go(web, post_id, _tomorrow(24))
    _edit(web, post_id)
    assert page.posts == {}                            # gone as soon as the edit is saved, not at the next tick
    _go(web, post_id, later)
    _ticks(admin)
    held = _only(page)
    assert held["content"] == NEW_CAPTION and held["scheduledFor"] == later


def test_while_the_old_version_cannot_be_removed_the_new_one_waits(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    later = _tomorrow(48)
    _go(web, post_id, _tomorrow(24))
    path = f"{POSTS}/{next(iter(page.posts))}"
    page.fail_next[("DELETE", path)] = 503
    _edit(web, post_id)
    page.fail_next[("DELETE", path)] = 503
    publication = _go(web, post_id, later)["publications"][0]
    assert publication["status"] == "scheduled" and not publication["handed_over"]
    assert publication["error"]["code"] == "still_held" and _only(page)["content"] == CAPTION
    _ticks(admin)
    held = _only(page)
    assert held["content"] == NEW_CAPTION and held["scheduledFor"] == later
    assert _row(admin).error is None


def test_an_old_version_that_went_out_first_is_what_content0_says(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    remote = next(iter(page.posts))
    page.publish(remote)                               # and content0 has not heard of it
    _edit(web, post_id)
    row = _row(admin)
    assert row.status == "published" and row.url and len(page.posts) == 1
    notice = _data(web.get(f"/api/posts/{post_id}/publishing"))["notices"][0]
    assert "went out before it could be replaced" in notice["message"] and notice["url"] == row.url
    answer = web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow(48)})
    assert answer.status_code == 409 and "already gone out" in answer.json()["error"]["message"]
    _ticks(admin)
    assert len(page.posts) == 1                        # never a second one


def test_a_lost_answer_is_looked_up_before_an_edit_or_a_cancel_counts(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    page.timeout_after.add(("POST", POSTS))
    _go(web, post_id, _tomorrow(24))
    assert _row(admin).service_state == "unknown" and len(page.posts) == 1
    _edit(web, post_id)
    assert page.posts == {}
    page.timeout_after.add(("POST", POSTS))
    _go(web, post_id, _tomorrow(48))
    assert _only(page)["content"] == NEW_CAPTION
    state = _data(web.delete(f"/api/posts/{post_id}/schedule"))
    assert state["publications"][0]["status"] == "ready_to_post" and page.posts == {}
    _ticks(admin)
    assert page.posts == {}


def test_an_edit_while_zernio_answers_withdraws_the_post(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    from content0.publishing.service import cancel_pending

    post_id = _post(web, admin, deps)
    create = ZernioService.create_post

    async def slow(self, request):  # noqa: ANN001, ANN202
        answer = await create(self, request)
        with tenant_session(admin) as session:              # someone edits before the answer is stored
            cancel_pending(session, admin, post_id)
        return answer

    monkeypatch.setattr(ZernioService, "create_post", slow)
    _go(web, post_id, _tomorrow(24))
    assert page.posts == {} and (_row(admin).status, _row(admin).service_state) == ("cancelled", "none")


def test_a_cancel_is_refused_while_the_answer_may_still_come(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    page.timeout_before.add(("POST", POSTS))
    _go(web, post_id, _tomorrow(24))
    assert _row(admin).service_state == "unknown" and page.posts == {}
    answer = web.delete(f"/api/posts/{post_id}/schedule")
    assert answer.status_code == 409 and "may still go out" in answer.json()["error"]["message"]
    assert handoff.cancel_remote(admin, _row(admin).id, now=utc_now() + dt.timedelta(minutes=5)) == "gone"


def test_a_post_being_published_cannot_be_scheduled_as_well(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))
    page.timeout_after.add(("POST", POSTS))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))
    assert web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(24)}).status_code == 409
    _ticks(admin)
    assert len(page.posts) == 1 and _row(admin).status == "published"


def test_a_move_zernio_did_not_make_changes_nothing(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    first, later = _tomorrow(24), _tomorrow(72)
    _go(web, post_id, first)
    page.fail_next[("PUT", f"{POSTS}/{next(iter(page.posts))}")] = 503
    body = {"at": later, "channels": ["linkedin"]}
    answer = web.put(f"/api/posts/{post_id}/schedule", json=body)
    assert answer.status_code == 409 and "not moved" in answer.json()["error"]["message"]
    state = _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]
    assert state["scheduled_at"] == first == _only(page)["scheduledFor"]
    assert _data(web.get(f"/api/posts/{post_id}"))["publish_at"] == first
    assert _data(web.put(f"/api/posts/{post_id}/schedule", json=body))["publications"][0]["scheduled_at"] == later
    assert _only(page)["scheduledFor"] == later and _data(web.get(f"/api/posts/{post_id}"))["publish_at"] == later


def test_a_move_without_the_connection_is_refused(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    first = _tomorrow(24)
    _go(web, post_id, first)
    with tenant_session(admin) as session:
        for connection in session.scalars(select(models.PostingConnection)):
            session.delete(connection)
    answer = web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(72), "channels": ["linkedin"]})
    assert answer.status_code == 409 and "not connected any more" in answer.json()["error"]["message"]
    answer = web.delete(f"/api/posts/{post_id}/schedule")
    assert answer.status_code == 409 and "not connected any more" in answer.json()["error"]["message"]
    assert _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]["scheduled_at"] == first


def test_a_post_moved_while_its_answer_was_lost_goes_out_at_the_new_time(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    later = _tomorrow(72)
    page.timeout_after.add(("POST", POSTS))
    _go(web, post_id, _tomorrow(24))
    state = _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": later, "channels": ["linkedin"]}))
    assert state["publications"][0]["scheduled_at"] == later and state["publications"][0]["handed_over"]
    assert _only(page)["scheduledFor"] == later


def test_zernios_word_about_the_old_version_leaves_the_new_one_alone(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    old = copy.deepcopy(_only(page))
    _edit(web, post_id)
    _go(web, post_id, _tomorrow(48))
    raw = {"id": old["_id"], "status": "cancelled", "metadata": {"content0_publication": _row(admin).id}}
    with tenant_session(admin) as session:
        assert handoff._apply_event(session, admin, "post.cancelled", {"post": raw}, post_of) == "unmatched"
    row = _row(admin)
    assert row.status == "scheduled" and row.service_post_id == _only(page)["_id"]


def test_a_slots_post_keeps_the_day_it_was_moved_to(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand = make_brand(admin, deps)
    _pick(web, brand)
    day = (utc_now() + dt.timedelta(days=2)).date().isoformat()
    slot = _data(web.post("/api/calendar/slots", json={"brand_id": brand, "channel": "linkedin", "date": day,
                                                       "time": "10:00", "format": "image"}), 201)
    out = io.BytesIO()
    Image.new("RGB", (1080, 1350), "red").save(out, "PNG")
    post_id = upload.create_post(admin, brand_id=brand, caption="A post on a slot", slot_id=slot["id"],
                                 files=[upload.Incoming("a.png", out.getvalue(), "image/png")])
    moved = _tomorrow(24 * 9)
    _go(web, post_id, moved)
    _edit(web, post_id)
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))
    assert _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]["scheduled_at"] == moved


def test_a_post_to_be_posted_by_hand_is_not_sent_once_an_account_is_picked(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand = make_brand(admin, deps)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    at = _tomorrow(24)
    _go(web, post_id, at)
    _pick(web, brand)
    _ticks(admin)
    assert page.posts == {} and _row(admin).status == "scheduled"
    tick_tenant(admin.tenant, dt.datetime.fromisoformat(at) + dt.timedelta(minutes=5))
    assert page.posts == {} and _row(admin).status == "ready_to_post"
    _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(48)}))    # confirmed again, for Zernio
    assert _only(page)["content"] == CAPTION


def test_a_deleted_post_leaves_nothing_at_zernio(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    page.fail_next[("DELETE", f"{POSTS}/{next(iter(page.posts))}")] = 503
    assert web.delete(f"/api/posts/{post_id}").status_code == 409 and len(page.posts) == 1
    assert web.delete(f"/api/posts/{post_id}").status_code == 200 and page.posts == {}


def test_a_post_deleted_while_zernio_answers_leaves_nothing(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    from content0.providers.posting.base import ServiceError

    create = ZernioService.create_post
    for refused in (False, True):
        post_id = _post(web, admin, deps)

        async def slow(self, request, gone=post_id, refused=refused):  # noqa: ANN001, ANN202
            answer = None if refused else await create(self, request)
            with tenant_session(admin) as session:
                session.delete(session.get(models.Post, gone))
            if refused:
                raise ServiceError("bad_request", "No.")
            return answer

        monkeypatch.setattr(ZernioService, "create_post", slow)
        web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow(24)})
        assert page.posts == {} and _row(admin) is None
        monkeypatch.setattr(ZernioService, "create_post", create)


def test_a_withdrawn_version_that_went_out_without_a_link_yet_is_followed(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    from content0.providers.posting.base import ServicePost

    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    with tenant_session(admin) as session:
        row = session.scalar(select(models.Publication))
        row.status, row.service_state = "cancelled", "cancel_pending"
        handoff.apply_remote(session, admin, row, ServicePost(id=row.service_post_id, status="published"))
        assert (row.status, row.error["code"]) == ("publishing", "old_no_link")  # asked again until it is there
        link = "https://www.linkedin.com/feed/update/urn:li:share:7300000000000000999"
        handoff.apply_remote(session, admin, row, ServicePost(id=row.service_post_id, status="published", url=link))
        assert (row.status, row.url) == ("published", link)


def test_a_refused_post_can_be_posted_by_hand(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    with tenant_session(admin) as session:
        session.scalar(select(models.Publication)).status = "failed"
    publication_id = _row(admin).id
    _data(web.post(f"/api/publications/{publication_id}/by-hand"))
    link = "https://www.linkedin.com/feed/update/urn:li:share:7300000000000000999"
    state = _data(web.post(f"/api/posts/{post_id}/publications/linkedin/published", json={"url": link}))
    assert state["publications"][0]["status"] == "published" and page.posts == {}


# --- a person and the tick at the same time -----------------------------------------------------------------------

def _drop_connection(admin) -> None:  # noqa: ANN001
    with tenant_session(admin) as session:
        for connection in session.scalars(select(models.PostingConnection)):
            session.delete(connection)


def _approve(web, post_id: str) -> None:  # noqa: ANN001
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))


def _state(web, post_id: str, channel: str = "linkedin") -> dict:  # noqa: ANN001
    rows = _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"]
    return next(row for row in rows if row["channel"] == channel)


def _problems(web, brand: str) -> list[str]:  # noqa: ANN001
    return [item["message"] for item in _data(web.get("/api/calendar/lineup", params={"brand_id": brand}))["problems"]]


@pytest.mark.parametrize("change", ["unschedule", "by_hand", "edit"])
def test_a_post_taken_back_while_the_tick_sends_another_stays_back(web, page, fake, admin, deps, monkeypatch, change) -> None:  # noqa: ANN001, E501
    brand = make_brand(admin, deps)
    _pick(web, brand)
    ids = [row["post_id"] for row in _import(
        web, _add(web, brand), {"node_ids": ["2:1"], "publish_at": _tomorrow(24), "caption": "first post"},
        {"node_ids": ["2:2"], "publish_at": _tomorrow(48), "caption": "second post"})]
    for post_id in ids:
        _approve(web, post_id)
    create, taken = ZernioService.create_post, []

    async def slow(self, request):  # noqa: ANN001, ANN202
        answer = await create(self, request)
        if not taken:
            taken.append(ids[1] if "first" in request.caption else ids[0])
            if change == "unschedule":
                publishing.unschedule(admin, taken[0])
            elif change == "by_hand":
                with tenant_session(admin) as session:
                    found = session.scalar(select(models.Publication.id).where(
                        models.Publication.post_id == taken[0]))
                publishing.by_hand(admin, found)
            else:
                update_post(admin, taken[0], PostPatch(title="Changed"))
                with tenant_session(admin) as session:
                    publishing.cancel_pending(session, admin, taken[0])
        return answer

    monkeypatch.setattr(ZernioService, "create_post", slow)
    _ticks(admin)
    assert len(page.posts) == 1


def test_unscheduling_two_channels_with_a_tick_in_between(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    post_id = _two_channels(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    delete, calls = ZernioService.delete_post, []

    async def slow(self, remote_id):  # noqa: ANN001, ANN202
        calls.append(remote_id)
        if len(calls) == 2:
            tick_tenant(admin.tenant, utc_now())
        return await delete(self, remote_id)

    monkeypatch.setattr(ZernioService, "delete_post", slow)
    _data(web.delete(f"/api/posts/{post_id}/schedule"))
    _ticks(admin)
    assert page.posts == {}


def _two_channels(web, admin, deps) -> str:  # noqa: ANN001
    brand = make_brand(admin, deps)
    _pick(web, brand)
    _data(web.put(f"/api/brands/{brand}/channel-accounts/x/service-account", json={"account_id": zernio.X_ID}))
    return _import(web, _add(web, brand), {"node_ids": ["2:1"], "channels": ["linkedin", "x"]})[0]["post_id"]


def test_a_move_during_the_hand_over_wins(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    later = _tomorrow(72)
    upload, moved = ZernioService.upload, []

    async def slow(self, *args):  # noqa: ANN001, ANN002, ANN202
        if not moved:
            moved.append(True)
            body = ScheduleRequest(at=dt.datetime.fromisoformat(later), channels=["linkedin"])
            assert publishing.schedule(admin, post_id, body).publications[0].handed_over is False
        return await upload(self, *args)

    monkeypatch.setattr(ZernioService, "upload", slow)
    _go(web, post_id, _tomorrow(24))
    assert _only(page)["scheduledFor"] == later == _state(web, post_id)["scheduled_at"]


def test_a_slow_cancel_of_the_old_version_leaves_the_new_one_alone(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001, E501
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    page.fail_next[("DELETE", f"{POSTS}/{next(iter(page.posts))}")] = 503
    _edit(web, post_id)
    delete, once = ZernioService.delete_post, []

    async def slow(self, remote_id):  # noqa: ANN001, ANN202
        if not once:
            once.append(True)
            publishing.approve_and_schedule(admin, post_id, ApproveAndSchedule(at=utc_now() + dt.timedelta(hours=48)))
        return await delete(self, remote_id)

    monkeypatch.setattr(ZernioService, "delete_post", slow)
    _ticks(admin)
    assert _only(page)["content"] == NEW_CAPTION and _row(admin).service_post_id == _only(page)["_id"]


def test_news_about_the_old_version_during_the_new_upload(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    old = copy.deepcopy(_only(page))
    old["status"] = "cancelled"
    _edit(web, post_id)
    create = ZernioService.create_post

    async def slow(self, request):  # noqa: ANN001, ANN202
        with tenant_session(admin) as session:
            assert handoff._apply_event(session, admin, "post.cancelled", {"post": old}, post_of) == "unmatched"
        return await create(self, request)

    monkeypatch.setattr(ZernioService, "create_post", slow)
    _go(web, post_id, _tomorrow(48))
    assert _state(web, post_id)["handed_over"] and _only(page)["content"] == NEW_CAPTION


# --- answers that get lost, and Zernio out of reach -----------------------------------------------------------------

def test_a_move_whose_answer_is_lost_is_read_back(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    later = _tomorrow(24)
    _go(web, post_id, _tomorrow(72))
    path = f"{POSTS}/{next(iter(page.posts))}"
    page.timeout_after.add(("PUT", path))
    state = _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": later}))["publications"][0]
    assert state["scheduled_at"] == later == _only(page)["scheduledFor"]
    page.timeout_after.add(("PUT", path))
    page.fail_next[("GET", path)] = 503                       # and it cannot be read back either
    answer = web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(96)})
    assert answer.status_code == 409 and "not certain" in answer.json()["error"]["message"]
    assert _state(web, post_id)["error"]["code"] == "unconfirmed"
    tick_tenant(admin.tenant, utc_now())
    assert _state(web, post_id)["scheduled_at"] == _only(page)["scheduledFor"] and not _state(web, post_id)["error"]


def test_publish_now_whose_answer_is_lost_is_read_back(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(72))
    page.timeout_after.add(("PUT", f"{POSTS}/{next(iter(page.posts))}"))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))
    page.publish_due()
    _ticks(admin)
    assert _row(admin).status == "published" and len(page.posts) == 1


def test_publish_now_stays_now_when_the_first_try_fails(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand = make_brand(admin, deps)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    _go(web, post_id, _tomorrow(240))                          # as "you post it yourself"
    _pick(web, brand)
    page.timeout_before.add(("POST", POSTS))
    state = _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))["publications"][0]
    assert state["error"]
    _ticks(admin)
    assert _only(page)["status"] == "published"


def test_a_failed_post_that_went_out_after_all_is_not_posted_again(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    at = _tomorrow(24)
    _go(web, post_id, at)
    remote = next(iter(page.posts))
    page.publish(remote, fail="LinkedIn hiccup")
    tick_tenant(admin.tenant, dt.datetime.fromisoformat(at) + dt.timedelta(minutes=5))
    assert _row(admin).status == "failed"
    page.publish(remote)                                       # someone pressed Retry in Zernio's own screen
    answer = web.post(f"/api/publications/{_row(admin).id}/by-hand")
    assert answer.status_code == 409 and _row(admin).status == "published" and _row(admin).url


def test_what_zernio_still_holds_is_said_until_it_is_gone(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand = make_brand(admin, deps)
    _pick(web, brand)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    _go(web, post_id, _tomorrow(24))
    with tenant_session(admin) as session:
        kept = session.scalar(select(models.PostingConnection))
        saved = {column.key: getattr(kept, column.key) for column in models.PostingConnection.__table__.columns}
    _drop_connection(admin)
    _edit(web, post_id)
    notices = _data(web.get(f"/api/posts/{post_id}/publishing"))["notices"]
    assert "on Zernio's schedule" in notices[0]["message"] and "connect it again" in notices[0]["message"]
    assert _problems(web, brand) == [notices[0]["message"]]
    _approve(web, post_id)                                     # the new version waits, and says why
    _ticks(admin)
    assert _state(web, post_id)["error"]["code"] == "held_elsewhere" and _only(page)["content"] == CAPTION
    _data(web.post(f"/api/posts/{post_id}/status", json={"status": "archived"}))
    assert _problems(web, brand)                               # also for a post nobody looks at any more
    with tenant_session(admin) as session:
        session.add(models.PostingConnection(**saved))
    _ticks(admin)
    assert page.posts == {} and _problems(web, brand) == []


def test_another_zernio_accounts_key_does_not_count_as_gone(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    _other_zernio()
    answer = web.delete(f"/api/posts/{post_id}/schedule")
    assert answer.status_code == 409 and "not connected any more" in answer.json()["error"]["message"]
    assert _state(web, post_id)["status"] == "scheduled"


def test_files_that_cannot_be_read_are_said_and_then_fail(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)

    def gone(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise FileNotFoundError("gone")

    monkeypatch.setattr(type(deps.files), "read", gone)
    state = _go(web, post_id, _tomorrow(24))["publications"][0]
    assert "could not read this post's files" in state["error"]["message"]
    for hours in (1, 2, 3, 4):
        tick_tenant(admin.tenant, utc_now() + dt.timedelta(hours=hours))
    assert _row(admin).status == "failed" and page.posts == {}


@pytest.mark.parametrize("how", ["tick", "publish now", "without a link"])
def test_an_old_version_that_went_out_is_never_shown_as_the_new_one(web, page, fake, admin, deps, how) -> None:  # noqa: ANN001, E501
    brand = make_brand(admin, deps)
    _pick(web, brand)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    _go(web, post_id, _tomorrow(24))
    remote = next(iter(page.posts))
    page.fail_next[("DELETE", f"{POSTS}/{remote}")] = 503
    _edit(web, post_id)
    _approve(web, post_id)
    link = page.publish(remote)["platforms"][0]["platformPostUrl"]
    if how == "without a link":
        page.posts[remote]["platforms"][0]["platformPostUrl"] = None
        tick_tenant(admin.tenant, utc_now())
        assert _state(web, post_id)["error"]["code"] == "old_no_link"
        _data(web.post(f"/api/posts/{post_id}/publications/linkedin/published", json={"url": link}))
    elif how == "tick":
        _ticks(admin)
    else:
        answer = web.post(f"/api/posts/{post_id}/publications/linkedin/publish")
        assert answer.status_code == 409 and "before it could be replaced" in answer.json()["error"]["message"]
    notice = _data(web.get(f"/api/posts/{post_id}/publishing"))["notices"][0]
    assert "not on the page" in notice["message"] and notice["url"] == link and not notice["removable"]
    assert _problems(web, brand) == [notice["message"]]
    assert _only(page)["content"] == CAPTION and _row(admin).status == "published"


def _other_zernio() -> zernio.FakeZernio:
    other = zernio.FakeZernio()
    for number, account in enumerate(other.accounts):
        account["_id"] = f"6c0000000000000000000{number:03d}"
    zernio.install(other)
    return other


def test_nothing_new_goes_out_while_another_zernio_account_may_hold_the_old_one(web, page, fake, admin, deps) -> None:  # noqa: ANN001, E501
    brand = make_brand(admin, deps)
    _pick(web, brand)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    at = _tomorrow(24)
    _go(web, post_id, at)
    other = _other_zernio()
    account = next(item["_id"] for item in other.accounts if item["metadata"].get("accountType") == "organization")
    _data(web.put(f"/api/brands/{brand}/channel-accounts/linkedin/service-account", json={"account_id": account}))
    _edit(web, post_id)
    _approve(web, post_id)
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))
    tick_tenant(admin.tenant, dt.datetime.fromisoformat(at) + dt.timedelta(minutes=5))
    assert other.posts == {} and _state(web, post_id)["error"]["code"] == "held_elsewhere"
    assert _data(web.get(f"/api/posts/{post_id}/publishing"))["notices"][0]["removable"] and _problems(web, brand)
    page.posts.clear()                                         # the person deletes it there, and says so
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/removed"))
    assert _only(other)["content"] == NEW_CAPTION and _problems(web, brand) == []


def test_a_copy_out_of_reach_can_be_reported_as_deleted(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    removed = f"/api/posts/{post_id}/publications/linkedin/removed"
    assert web.post(removed).status_code == 409                # nothing there yet
    _go(web, post_id, _tomorrow(24))
    page.account(zernio.PAGE_ID)["_id"] = "6a00000000000000000000c1"       # connected again, under a new id
    page.posts.clear()
    assert web.delete(f"/api/posts/{post_id}/schedule").status_code == 409
    assert _data(web.post(removed))["publications"][0]["status"] == "ready_to_post"
    assert web.delete(f"/api/posts/{post_id}").status_code == 200


def test_saying_it_is_deleted_does_not_skip_a_copy_within_reach(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/removed"))
    assert page.posts == {} and _row(admin).status == "ready_to_post"
    _go(web, post_id, _tomorrow(24))
    page.publish(next(iter(page.posts)))
    assert web.post(f"/api/posts/{post_id}/publications/linkedin/removed").status_code == 409
    assert _row(admin).status == "published"


@pytest.mark.parametrize("chosen", ["after a refusal", "before an account was picked"])
def test_posting_it_yourself_survives_an_edit_and_an_approval(web, page, fake, admin, deps, chosen) -> None:  # noqa: ANN001, E501
    brand = make_brand(admin, deps)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    if chosen == "after a refusal":
        _pick(web, brand)
        page.set_needs_reconnect(zernio.PAGE_ID)
        _go(web, post_id, _tomorrow(48))
        page.set_needs_reconnect(zernio.PAGE_ID, False)
        _data(web.post(f"/api/publications/{_row(admin).id}/by-hand"))
    else:
        _go(web, post_id, _tomorrow(48))
        _pick(web, brand)
    _edit(web, post_id)
    _approve(web, post_id)
    _ticks(admin)
    assert page.posts == {} and _state(web, post_id)["mode"] == "by_hand"
    _go(web, post_id, _tomorrow(48))                           # the dialog names the page: that is a yes to Zernio
    assert _only(page)["content"] == NEW_CAPTION


# --- pages, channels, links ---------------------------------------------------------------------------------------

def test_scheduling_again_after_another_page_was_picked_moves_it_there(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand = make_brand(admin, deps)
    _pick(web, brand)
    post_id = _import(web, _add(web, brand), {"node_ids": ["2:1"]})[0]["post_id"]
    _go(web, post_id, _tomorrow(24))
    other = "6a00000000000000000000b9"
    account = copy.deepcopy(page.account(zernio.PAGE_ID))
    account["_id"] = other
    page.accounts.append(account)
    _data(web.put(f"/api/brands/{brand}/channel-accounts/linkedin/service-account", json={"account_id": other}))
    assert _only(page)["platforms"][0]["accountId"] == zernio.PAGE_ID        # what was confirmed stays
    _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(48)}))
    assert _only(page)["platforms"][0]["accountId"] == other
    _data(web.put(f"/api/brands/{brand}/channel-accounts/linkedin/service-account",
                  json={"account_id": zernio.PAGE_ID}))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))
    assert _only(page)["platforms"][0]["accountId"] == zernio.PAGE_ID and _row(admin).status == "published"


def test_each_channel_keeps_its_own_time_after_an_edit(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _two_channels(web, admin, deps)
    first, second = _tomorrow(24), _tomorrow(96)
    _go(web, post_id, first)
    _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": second, "channels": ["x"]}))
    _edit(web, post_id)
    _approve(web, post_id)
    _ticks(admin)
    assert {post["platforms"][0]["platform"]: post["scheduledFor"] for post in page.posts.values()} \
        == {"linkedin": first, "twitter": second}


def test_a_post_that_is_out_cannot_be_moved(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    page.publish(next(iter(page.posts)))                       # and content0 has not heard of it
    for _ in range(2):
        answer = web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(72), "channels": ["linkedin"]})
        assert answer.status_code == 409 and "already gone out" in answer.json()["error"]["message"]
    assert _row(admin).status == "published"


def test_a_post_out_without_a_link_takes_the_link_from_a_person(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    at = _tomorrow(24)
    _go(web, post_id, at)
    remote = next(iter(page.posts))
    page.publish(remote)
    page.posts[remote]["platforms"][0]["platformPostUrl"] = None
    tick_tenant(admin.tenant, dt.datetime.fromisoformat(at) + dt.timedelta(minutes=5))
    assert _state(web, post_id)["error"]["code"] == "no_link"
    link = "https://www.linkedin.com/feed/update/urn:li:share:7300000000000000999"
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/published", json={"url": link}))
    assert (_row(admin).status, _row(admin).url) == ("published", link)


def test_an_overdue_post_can_still_be_cancelled(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    with tenant_session(admin) as session:
        session.scalar(select(models.Publication)).scheduled_at = utc_now() - dt.timedelta(hours=1)
    _data(web.delete(f"/api/posts/{post_id}/schedule"))
    assert page.posts == {}


def test_asking_zernio_after_an_edit_holds_no_database_connection(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001, E501
    from content0.db.engine import get_engine

    post_id = _post(web, admin, deps)
    _go(web, post_id, _tomorrow(24))
    delete, seen = ZernioService.delete_post, []

    async def look(self, remote_id):  # noqa: ANN001, ANN202
        pool = get_engine().pool
        seen.append(pool.checkedout() if hasattr(pool, "checkedout") else 0)
        return await delete(self, remote_id)

    monkeypatch.setattr(ZernioService, "delete_post", look)
    _edit(web, post_id)
    assert seen == [0] and page.posts == {}


# --- deleted on LinkedIn (A236) ----------------------------------------------------------------------------------

def test_a_link_pasted_by_hand_is_never_called_missing(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    post_id = _post(web, admin, deps)
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))
    link = "https://www.linkedin.com/posts/acme_robots-activity-7400000000000000999-abcd"
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/published", json={"url": link}))
    with tenant_session(admin) as session:
        prop = session.scalar(select(models.Property).where(models.Property.kind == "linkedin")).id
    assert read_from_service(admin, prop, now=utc_now() + dt.timedelta(hours=2)).missing == 0


def test_posts_of_another_page_are_not_called_missing(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand, prop, _post_id = _published(web, page, admin, deps)
    other = "6a00000000000000000000b9"
    account = copy.deepcopy(page.account(zernio.PAGE_ID))
    account["_id"] = other
    page.accounts.append(account)
    listed = copy.deepcopy(page.external[0])
    listed["platforms"][0]["accountId"] = other
    listed["publishedAt"] = zernio._iso(utc_now() - dt.timedelta(days=30))
    page.external.append(listed)
    _data(web.put(f"/api/brands/{brand}/channel-accounts/linkedin/service-account", json={"account_id": other}))
    assert _data(web.post(f"/api/properties/{prop}/read-service"))["missing"] == 0


def test_a_post_marked_as_deleted_stays_away(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand, prop, post_id = _published(web, page, admin, deps)
    url = _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]["url"]
    page.deleted_live.add(url)
    _data(web.post(f"/api/properties/{prop}/read-service"))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/deleted"))
    _data(web.post(f"/api/properties/{prop}/read-service"))          # Zernio's own list still has it
    today = utc_now().date()
    shown = _data(web.get("/api/calendar/entries", params={
        "brand_id": brand, "from": str(today - dt.timedelta(days=2)), "to": str(today + dt.timedelta(days=2))}))
    assert url not in [item["url"] for item in shown["published"]]


# --- the Figma token ---------------------------------------------------------------------------------------------

def test_the_figma_token_never_follows_a_redirect(admin) -> None:  # noqa: ANN001
    import asyncio

    from content0.providers.zer0 import http

    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://elsewhere.example/x"})

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer), follow_redirects=True) as client:
            return await http.get(client, "https://api.figma.com/v1/me", headers={"X-Figma-Token": "figd_x"})

    assert asyncio.run(go()).status_code == 302 and seen == ["api.figma.com"]


def test_a_shortened_token_is_refused_in_words(web, fake, admin) -> None:  # noqa: ANN001
    assert web.put("/api/figma/connection", json={"token": "figd_abcd…"}).status_code == 422
