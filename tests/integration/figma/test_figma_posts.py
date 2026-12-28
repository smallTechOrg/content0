"""A232-A235: premade posts from Figma: the pasted token, the brand's files read once, frames added as posts, one step
to the schedule. Against the fake Figma and the fake Zernio; no live call."""

from __future__ import annotations

import datetime as dt
import io

import pytest
from PIL import Image
from sqlalchemy import select

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from tests.fakes import fake_figma_posts as figma
from tests.fakes import fake_zernio as zernio
from tests.unit.posts.helpers import make_brand

CAPTION = "Robots in small warehouses: what a year taught us. #Robotics"


@pytest.fixture
def fake():  # noqa: ANN201
    it = figma.FakeFigmaPosts()
    figma.install(it)
    yield it
    figma.uninstall()


@pytest.fixture
def admin(make_ctx):  # noqa: ANN001, ANN201
    return make_ctx("alpha-co", "admin", "admin-1")


@pytest.fixture
def web(fake, admin, deps, client_as):  # noqa: ANN001, ANN201
    """The admin's client with Figma connected."""
    client = client_as(admin)
    saved = client.put("/api/figma/connection", json={"token": figma.TOKEN})
    assert saved.status_code == 200, saved.text
    fake.requests.clear()
    return client


def _data(answer, status: int = 200):  # noqa: ANN001, ANN202
    assert answer.status_code == status, answer.text
    return answer.json()["data"]


def _add(web, brand_id: str, url: str = figma.FILE_URL) -> dict:  # noqa: ANN001
    return _data(web.post("/api/figma/files", json={"brand_id": brand_id, "url": url}), 201)


def _import(web, file: dict, *posts: dict, status: int = 201):  # noqa: ANN001, ANN202
    body = {"file_id": file["id"], "posts": [{"channels": ["linkedin"], "caption": CAPTION, **post} for post in posts]}
    answer = web.post("/api/figma/import", json=body)
    return _data(answer, status)["results"] if status == 201 else answer


def _tomorrow(hours: int = 24) -> str:
    return (utc_now() + dt.timedelta(hours=hours)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --- the token ---------------------------------------------------------------------------------------------------

def test_a_wrong_token_is_refused_and_a_good_one_is_kept_encrypted(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    client = client_as(admin)
    assert _data(client.get("/api/figma/connection"))["state"] == "not_connected"
    bad = client.put("/api/figma/connection", json={"token": "figd_wrong_token"})
    assert bad.status_code == 422 and "did not accept" in bad.json()["error"]["message"]
    good = _data(client.put("/api/figma/connection", json={"token": f"  {figma.TOKEN} "}))
    assert (good["state"], good["source"], good["account"], good["token_hint"]) == (
        "connected", "tenant", "Dana Designer", figma.TOKEN[-4:])
    assert figma.TOKEN not in client.get("/api/figma/connection").text
    with tenant_session(admin) as session:
        assert figma.TOKEN not in session.scalar(select(models.ToolConnection)).token_enc
    assert _data(client.get("/api/session"))["connections"]["figma"]["state"] == "connected"
    assert _data(client.delete("/api/figma/connection"))["state"] == "not_connected"


def test_a_token_that_may_only_read_files_is_accepted_without_a_name(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    fake.low_scope = True
    saved = _data(client_as(admin).put("/api/figma/connection", json={"token": figma.TOKEN}))
    assert saved["state"] == "connected" and saved["account"] == ""


def test_the_deployments_token_serves_when_none_is_pasted(fake, admin, deps, client_as) -> None:  # noqa: ANN001
    from pydantic import SecretStr

    deps.providers.connections.settings = deps.settings.model_copy(update={"figma_token": SecretStr(figma.TOKEN)})
    client = client_as(admin)
    assert _data(client.get("/api/figma/connection"))["source"] == "deployment"
    assert len(_add(client, make_brand(admin, deps))["frames"]) == 8


def test_only_an_admin_connects_figma_and_a_viewer_adds_nothing(fake, admin, deps, client_as, make_ctx) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    editor = client_as(make_ctx("alpha-co", "editor", "ed"))
    assert editor.put("/api/figma/connection", json={"token": figma.TOKEN}).status_code == 403
    viewer = client_as(make_ctx("alpha-co", "viewer", "vi"))
    assert viewer.post("/api/figma/files", json={"brand_id": brand_id, "url": figma.FILE_URL}).status_code == 403
    assert _data(viewer.get("/api/figma/posts", params={"brand_id": brand_id}))["files"] == []


# --- reading a file ----------------------------------------------------------------------------------------------

def test_a_file_is_read_once_at_its_social_page_in_reading_order(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    file = _add(web, brand_id)
    assert file["name"] == "Acme Brand Guidelines" and file["page_id"] == "2:0"
    assert [page["name"] for page in file["pages"]] == ["1. Guidelines", "2. Social media"]
    assert [frame["name"] for frame in file["frames"]] == [
        "Pilot results: option A", "Pilot results: option B", "Launch day banner", "Icon",
        "Lessons 1", "Lessons 2", "Lessons 3", "Hiring: field engineers"]
    by_name = {frame["name"]: frame for frame in file["frames"]}
    assert by_name["Icon"]["post_like"] is False and by_name["Launch day banner"]["post_like"] is True
    assert by_name["Lessons 1"]["section"] == "January" and by_name["Hiring: field engineers"]["section"] == "Ideas"
    assert all(frame["thumbnail"] for frame in file["frames"])
    assert web.get(by_name["Lessons 1"]["thumbnail"]["url"]).content.startswith(b"\x89PNG")
    # the file, the two levels of sections, one export: four calls, and none when the screen is opened again
    assert len(fake.calls("/v1/")) == 4 and len(fake.calls("/v1/images/")) == 1
    fake.requests.clear()
    shown = _data(web.get("/api/figma/posts", params={"brand_id": brand_id}))
    assert shown["files"][0]["frames"] == file["frames"] and fake.requests == []


def test_refresh_costs_one_call_when_unchanged_and_replaces_the_pictures_when_not(web, fake, admin, deps) -> None:  # noqa: ANN001
    file = _add(web, make_brand(admin, deps))
    fake.requests.clear()
    same = _data(web.post(f"/api/figma/files/{file['id']}/read", json={}))
    assert same["frames"] == file["frames"] and len(fake.calls("/v1/")) == 1
    social = fake.files[figma.FILE_KEY]["document"]["children"][1]["children"]
    social.append(figma.frame("2:70", "Brand new", 3700, 0, 1080, 1350))
    fake.files[figma.FILE_KEY]["version"] = "101"
    changed = _data(web.post(f"/api/figma/files/{file['id']}/read", json={}))
    assert [frame["name"] for frame in changed["frames"]][3] == "Brand new"
    assert web.get(file["frames"][0]["thumbnail"]["url"]).status_code == 404         # the old picture is gone


def test_another_page_and_a_link_to_a_frame_choose_what_is_shown(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    file = _add(web, brand_id)
    other = _data(web.post(f"/api/figma/files/{file['id']}/read", json={"page_id": "0:1"}))
    assert [frame["name"] for frame in other["frames"]] == ["Cover", "Colours"]
    again = _add(web, brand_id, f"https://www.figma.com/design/{figma.FILE_KEY}/x?node-id=2-2")
    assert again["id"] == file["id"] and again["page_id"] == "2:0"                   # the same file, not a second one
    assert web.post(f"/api/figma/files/{file['id']}/read", json={"page_id": "9:9"}).status_code == 404


def test_what_goes_wrong_is_said_in_plain_words(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)

    def refused(url: str = figma.FILE_URL) -> tuple[int, str, str]:
        answer = web.post("/api/figma/files", json={"brand_id": brand_id, "url": url})
        error = answer.json()["error"]
        return answer.status_code, error["message"], error.get("hint") or ""

    assert refused("https://example.test/file/abc")[0] == 422
    status, message, hint = refused("https://www.figma.com/design/FgSomebodyElses012345/x")
    assert status == 404 and "Dana Designer" in message and "share the file" in hint
    fake.limited = {"Retry-After": "400000", "X-Figma-Rate-Limit-Type": "low"}
    status, message, hint = refused()
    assert status == 503 and "in about 5 days" in message and "Dev or Full seat" in hint
    fake.limited = {"Retry-After": "20", "X-Figma-Rate-Limit-Type": "high"}
    assert "Try again in a minute" in refused()[1]
    assert _data(web.get("/api/figma/posts", params={"brand_id": brand_id}))["files"] == []


def test_a_batch_figma_cannot_draw_in_time_is_split(web, fake, admin, deps) -> None:  # noqa: ANN001
    page = fake.files[figma.FILE_KEY]["document"]["children"][1]["children"]
    page.extend(figma.frame(f"3:{index}", f"More {index}", index * 1200, 12000, 1080, 1350) for index in range(12))
    fake.max_ids = 10
    file = _add(web, make_brand(admin, deps))
    assert len(file["frames"]) == 20 and all(frame["thumbnail"] for frame in file["frames"])


def test_another_tenant_sees_and_reaches_nothing(web, fake, admin, deps, client_as, make_ctx) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    file = _add(web, brand_id)
    other = client_as(make_ctx("beta-co", "admin", "admin-2"))
    assert other.get("/api/figma/posts", params={"brand_id": brand_id}).status_code == 404
    assert other.post(f"/api/figma/files/{file['id']}/read", json={}).status_code == 404
    assert other.post("/api/figma/files", json={"brand_id": brand_id, "url": figma.FILE_URL}).status_code == 404
    assert _import(other, file, {"node_ids": ["2:1"]}, status=404).status_code == 404
    assert _data(other.get("/api/figma/connection"))["state"] == "not_connected"


# --- adding frames as posts --------------------------------------------------------------------------------------

def test_frames_become_drafts_exported_as_they_are_with_one_call(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    file = _add(web, brand_id)
    fake.requests.clear()
    at = _tomorrow()
    results = _import(web, file, {"node_ids": ["2:1"], "publish_at": at, "title": "Pilot results"},
                      {"node_ids": ["2:51", "2:52", "2:53"]}, {"node_ids": ["2:3"], "channels": ["linkedin", "x"]})
    assert [item.get("error") for item in results] == [None, None, None]
    assert len(fake.calls("/v1/")) == 1                                              # one export for the three posts
    single, carousel, banner = (_data(web.get(f"/api/posts/{item['post_id']}")) for item in results)
    assert (single["format"], single["title"], single["status"]) == ("image", "Pilot results", "draft")
    assert single["uploaded"] is True and single["publish_at"] == at
    assert single["figma"] == {"file_name": "Acme Brand Guidelines", "url": figma.FILE_URL,
                               "frames": ["Pilot results: option A"]}
    slide = single["assets"][0]["renditions"][0]["slides"][0]["image"]
    picture = Image.open(io.BytesIO(web.get(slide["url"]).content))
    assert picture.size == (1080, 1350)
    assert carousel["format"] == "carousel" and carousel["title"].startswith("Robots in small warehouses")
    assert len(carousel["assets"][0]["renditions"][0]["slides"]) == 3
    assert banner["channels"] == ["linkedin", "x"]
    listed = _data(web.get("/api/figma/posts", params={"brand_id": brand_id}))["files"][0]["frames"]
    frames = {frame["id"]: frame for frame in listed}
    assert frames["2:52"]["post"]["id"] == results[1]["post_id"] and "post" not in frames["2:2"]
    entries = _data(web.get("/api/calendar/entries", params={
        "brand_id": brand_id, "from": at[:10], "to": at[:10]}))
    assert [(item["title"], item["status"]) for item in entries["planned"]] == [("Pilot results", "draft")]


def test_a_small_frame_is_exported_larger(web, fake, admin, deps) -> None:  # noqa: ANN001
    fake.files[figma.FILE_KEY]["document"]["children"][1]["children"].append(
        figma.frame("2:80", "Half size", 3800, 0, 540, 675))
    file = _add(web, make_brand(admin, deps))
    post_id = _import(web, file, {"node_ids": ["2:80"]})[0]["post_id"]
    slide = _data(web.get(f"/api/posts/{post_id}"))["assets"][0]["renditions"][0]["slides"][0]
    assert (slide["image"]["width"], slide["image"]["height"]) == (1080, 1350)


def test_one_frame_that_fails_does_not_stop_the_others_and_nothing_is_added_twice(web, fake, admin, deps) -> None:  # noqa: ANN001
    file = _add(web, make_brand(admin, deps))
    fake.undrawable = {"2:2"}
    results = _import(web, file, {"node_ids": ["2:1"]}, {"node_ids": ["2:2"]}, {"node_ids": ["2:1"]},
                      {"node_ids": ["7:7"]})
    assert results[0]["post_id"] and "could not export" in results[1]["error"]
    assert "twice" in results[2]["error"] and "Refresh" in results[3]["error"]
    again = _import(web, file, {"node_ids": ["2:1"]})
    assert "Already added" in again[0]["error"]
    with tenant_session(admin) as session:
        assert len(session.scalars(select(models.Post)).all()) == 1


def test_the_latest_from_figma_replaces_the_picture_and_asks_for_approval_again(web, fake, admin, deps) -> None:  # noqa: ANN001
    file = _add(web, make_brand(admin, deps))
    post_id = _import(web, file, {"node_ids": ["2:1"]})[0]["post_id"]
    before = _data(web.get(f"/api/posts/{post_id}"))
    _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow()}))
    fake.revision = 3
    after = _data(web.post(f"/api/posts/{post_id}/figma-refresh"))
    assert after["status"] == "draft" and after["figma"] == before["figma"]
    image = lambda post: post["assets"][0]["renditions"][0]["slides"][0]["image"]["url"]  # noqa: E731
    assert web.get(image(after)).content != web.get(image(before)).content


def test_removing_the_file_keeps_its_posts(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    file = _add(web, brand_id)
    post_id = _import(web, file, {"node_ids": ["2:1"]})[0]["post_id"]
    _data(web.delete(f"/api/figma/files/{file['id']}"))
    assert _data(web.get("/api/figma/posts", params={"brand_id": brand_id}))["files"] == []
    assert web.get(f"/api/posts/{post_id}").status_code == 200


# --- one step to the schedule ------------------------------------------------------------------------------------

@pytest.fixture
def page(deps, web):  # noqa: ANN001, ANN201
    """The fake Zernio, connected with its LinkedIn page picked by ``pick(brand_id)``."""
    it = zernio.FakeZernio()
    zernio.install(it)
    deps.settings = deps.settings.model_copy(update={"zernio_api_base": zernio.BASE, "publisher": "zernio"})
    assert web.put("/api/posting-service", json={"api_key": zernio.API_KEY}).status_code == 200
    yield it
    zernio.uninstall()


def _pick(web, brand_id: str) -> None:  # noqa: ANN001
    _data(web.put(f"/api/brands/{brand_id}/channel-accounts/linkedin/service-account",
                  json={"account_id": zernio.PAGE_ID}))


def test_a_figma_post_goes_on_zernios_schedule_in_one_step(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _pick(web, brand_id)
    post_id = _import(web, _add(web, brand_id), {"node_ids": ["2:1"]})[0]["post_id"]
    at = _tomorrow()
    state = _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": at}))
    assert state["post_status"] == "scheduled"
    assert [(item["status"], item["scheduled_at"], item["handed_over"]) for item in state["publications"]] == [
        ("scheduled", at, True)]
    sent = [item["json"] for item in page.calls("POST", "/api/v1/posts")]
    assert len(sent) == 1 and sent[0]["scheduledFor"] == at and "publishNow" not in sent[0]
    assert sent[0]["platforms"][0]["accountId"] == zernio.PAGE_ID and sent[0]["content"] == CAPTION
    # again with another time: the same post moves, nothing new is made
    later = _tomorrow(48)
    _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": later}))
    assert len(page.calls("POST", "/api/v1/posts")) == 1
    assert next(iter(page.posts.values()))["scheduledFor"] == later


def test_a_post_without_a_caption_or_with_a_past_time_is_not_scheduled(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _pick(web, brand_id)
    post_id = _import(web, _add(web, brand_id), {"node_ids": ["2:1"], "caption": ""})[0]["post_id"]
    no_text = web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow()})
    assert no_text.status_code == 422 and "caption for LinkedIn" in no_text.json()["error"]["message"]
    past = web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow(-1)})
    assert past.status_code == 422 and "already passed" in past.json()["error"]["message"]
    assert _data(web.get(f"/api/posts/{post_id}"))["status"] == "draft"
    assert page.calls("POST", "/api/v1/posts") == []


def test_approving_a_post_whose_planned_time_has_passed_does_not_publish_it(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    from content0.jobs.schedule import tick_tenant

    brand_id = make_brand(admin, deps)
    _pick(web, brand_id)
    post_id = _import(web, _add(web, brand_id), {"node_ids": ["2:1"], "publish_at": _tomorrow(-3)})[0]["post_id"]
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))
    tick_tenant(admin.tenant, utc_now())
    assert _data(web.get(f"/api/posts/{post_id}"))["status"] == "approved"
    assert page.calls("POST", "/api/v1/posts") == []
    past = web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow(-1)})
    assert past.status_code == 422 and page.calls("POST", "/api/v1/posts") == []


def test_an_edited_post_keeps_its_latest_time_when_approved_again(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _pick(web, brand_id)
    post_id = _import(web, _add(web, brand_id), {"node_ids": ["2:1"], "publish_at": _tomorrow()})[0]["post_id"]
    later = _tomorrow(72)
    _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": later}))
    _data(web.post(f"/api/posts/{post_id}/figma-refresh"))
    assert _data(web.get(f"/api/posts/{post_id}"))["publish_at"] == later
    for status in ("in_review", "approved"):
        _data(web.post(f"/api/posts/{post_id}/status", json={"status": status}))
    state = _data(web.get(f"/api/posts/{post_id}/publishing"))
    assert [item["scheduled_at"] for item in state["publications"]] == [later]


def test_an_editor_cannot_approve_in_one_step(web, fake, admin, deps, client_as, make_ctx) -> None:  # noqa: ANN001
    post_id = _import(web, _add(web, make_brand(admin, deps)), {"node_ids": ["2:1"]})[0]["post_id"]
    editor = client_as(make_ctx("alpha-co", "editor", "ed"))
    assert editor.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow()}).status_code == 403


# --- what is lined up --------------------------------------------------------------------------------------------

def test_the_lineup_counts_what_goes_out_and_offers_free_days(web, page, fake, admin, deps, monkeypatch) -> None:  # noqa: ANN001
    from content0.calendar import common

    brand_id = make_brand(admin, deps)
    now = utc_now().replace(microsecond=0)
    monday = now + dt.timedelta(days=7 - now.weekday())
    monkeypatch.setattr(common, "current_time", lambda: monday.replace(hour=6))
    empty = _data(web.get("/api/calendar/lineup", params={"brand_id": brand_id, "free": 6}))
    assert empty["scheduled"] == 0 and empty["last_at"] is None
    days = [dt.datetime.fromisoformat(item.replace("Z", "+00:00")) for item in empty["free_times"]]
    assert [day.weekday() for day in days] == [0, 1, 2, 3, 4, 0] and {day.hour for day in days} == {10}
    file = _add(web, brand_id)
    first, second, third = _import(web, file, {"node_ids": ["2:1"]},
                                   {"node_ids": ["2:2"], "publish_at": empty["free_times"][1]}, {"node_ids": ["2:3"]})
    _data(web.post(f"/api/posts/{first['post_id']}/approve-and-schedule", json={"at": empty["free_times"][0]}))
    after = _data(web.get("/api/calendar/lineup", params={"brand_id": brand_id, "free": 1}))
    assert (after["scheduled"], after["drafts"], after["in_review"]) == (1, 2, 0) and third["post_id"]
    assert after["last_at"] == empty["free_times"][0]
    assert after["free_times"] == [empty["free_times"][2]]              # the scheduled and the planned day are taken
    assert second["post_id"]


def test_the_posting_schedule_decides_the_free_times(web, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id = make_brand(admin, deps)
    _data(web.put("/api/calendar/settings", json={"timezone": "Asia/Kolkata"}))
    for weekday, time in ((1, "18:30"), (3, "09:00")):
        _data(web.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "linkedin", "weekday": weekday,
                                                      "time": time}), 201)
    free = _data(web.get("/api/calendar/lineup", params={"brand_id": brand_id, "free": 4}))["free_times"]
    local = [dt.datetime.fromisoformat(item.replace("Z", "+00:00")).astimezone(dt.timezone(dt.timedelta(hours=5.5)))
             for item in free]
    assert {(item.weekday(), f"{item:%H:%M}") for item in local} == {(1, "18:30"), (3, "09:00")}


# --- a post deleted on LinkedIn (A236) ---------------------------------------------------------------------------

def _published(web, page, admin, deps) -> tuple[str, str, str]:  # noqa: ANN001
    """(brand, property, post) of a Figma post published through Zernio two hours ago."""
    brand_id = make_brand(admin, deps)
    _pick(web, brand_id)
    post_id = _import(web, _add(web, brand_id), {"node_ids": ["2:1"]})[0]["post_id"]
    _data(web.post(f"/api/posts/{post_id}/approve-and-schedule", json={"at": _tomorrow()}))
    _data(web.post(f"/api/posts/{post_id}/publications/linkedin/publish"))
    page.publish(next(iter(page.posts)))
    from content0.publishing import handoff

    handoff.sync(admin, utc_now() + dt.timedelta(minutes=30))
    with tenant_session(admin) as session:
        row = session.scalar(select(models.Publication))
        assert row.status == "published"
        row.published_at = utc_now() - dt.timedelta(hours=2)
        prop = session.scalar(select(models.Property).where(models.Property.kind == "linkedin"))
        return brand_id, prop.id, post_id


def test_a_post_deleted_on_the_page_is_marked_and_can_be_scheduled_again(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    brand_id, property_id, post_id = _published(web, page, admin, deps)
    read = lambda: _data(web.post(f"/api/properties/{property_id}/read-service"))  # noqa: E731
    state = lambda: _data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]  # noqa: E731
    assert read()["missing"] == 0 and "missing_since" not in state()
    url = state()["url"]
    page.deleted_live.add(url)
    assert read()["missing"] == 1 and state()["missing_since"] and state()["status"] == "published"
    today = utc_now().date()
    entries = lambda: _data(web.get("/api/calendar/entries", params={  # noqa: E731
        "brand_id": brand_id, "from": str(today - dt.timedelta(days=1)), "to": str(today + dt.timedelta(days=3))}))
    assert [item["missing"] for item in entries()["published"] if item.get("post_id") == post_id] == [True]
    # seen again (the listing had left it out): the mark goes by itself
    page.deleted_live.clear()
    assert read()["missing"] == 0 and "missing_since" not in state()

    page.deleted_live.add(url)
    read()
    after = _data(web.post(f"/api/posts/{post_id}/publications/linkedin/deleted"))
    assert after["post_status"] == "approved" and after["publications"][0]["status"] == "ready_to_post"
    assert not any(item.get("url") == url for item in entries()["published"])
    before = len(page.calls("POST", "/api/v1/posts"))
    again = _data(web.put(f"/api/posts/{post_id}/schedule", json={"at": _tomorrow()}))
    assert again["publications"][0]["handed_over"] is True
    sent = page.calls("POST", "/api/v1/posts")
    assert len(sent) == before + 1 and sent[-1]["json"]["externalId"] != sent[0]["json"]["externalId"]


def test_a_failed_or_empty_page_list_marks_nothing(web, page, fake, admin, deps) -> None:  # noqa: ANN001
    _brand, property_id, post_id = _published(web, page, admin, deps)
    page.deleted_live.add(_data(web.get(f"/api/posts/{post_id}/publishing"))["publications"][0]["url"])
    page.fail_next[("GET", f"/api/v1/accounts/{zernio.PAGE_ID}/posts")] = 500
    assert _data(web.post(f"/api/properties/{property_id}/read-service"))["missing"] == 0
    page.external.clear()
    assert _data(web.post(f"/api/properties/{property_id}/read-service"))["missing"] == 0
