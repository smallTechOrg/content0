"""The calendar and backlog over HTTP: settings, cadence, slots, themes and ideas; roles; two tenants."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.tenancy.context import TenantContext
from tests.unit.calendar.helpers import DST_WEEK, fix_now, make_brand, make_post

SUNDAY = (DST_WEEK + dt.timedelta(days=6)).isoformat()
MONDAY = DST_WEEK.isoformat()


def _data(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()["data"]


def _error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["code"] == code, error
    return error


def _set_up_week(client: TestClient, brand_id: str) -> None:
    """Berlin time; two LinkedIn posts (Tue, Thu 09:00) and an X post every day at 12:30."""
    _data(client.put("/api/calendar/settings", json={"timezone": "Europe/Berlin"}))
    for weekday in (1, 3):
        _data(client.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "linkedin",
                                                         "weekday": weekday, "time": "09:00"}), 201)
    for weekday in range(7):
        _data(client.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "x", "weekday": weekday,
                                                         "time": "12:30", "format": "image"}), 201)


def _week(client: TestClient, brand_id: str) -> dict[str, Any]:
    return _data(client.get("/api/calendar/slots", params={"brand_id": brand_id, "from": MONDAY, "to": SUNDAY}))


def test_an_admin_sets_the_zone_and_the_cadence_and_the_coming_week_shows_nine_open_slots(
        alpha: TenantContext, client_as: Callable[[TenantContext], TestClient],
        monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch)
    client = client_as(alpha)
    brand_id = make_brand(alpha)
    assert _data(client.get("/api/calendar/settings")) == {
        "timezone": None, "effective_timezone": "UTC", "weekly_run": {"enabled": True, "weekday": 4, "time": "09:00"}}
    _set_up_week(client, brand_id)
    settings = _data(client.put("/api/calendar/settings", json={"weekly_run": {"enabled": True, "weekday": 3,
                                                                                "time": "16:30"}}))
    assert settings == {"timezone": "Europe/Berlin", "effective_timezone": "Europe/Berlin",
                        "weekly_run": {"enabled": True, "weekday": 3, "time": "16:30"}}

    rules = _data(client.get("/api/calendar/cadence", params={"brand_id": brand_id}))
    assert rules["total"] == 9 and [r["weekday"] for r in rules["items"]] == [0, 1, 1, 2, 3, 3, 4, 5, 6]

    week = _week(client, brand_id)
    assert week["timezone"] == "Europe/Berlin" and week["total"] == 9 == len(week["items"])
    assert {slot["status"] for slot in week["items"]} == {"open"}
    assert [(s["local_date"], s["local_time"]) for s in week["items"] if s["channel"] == "linkedin"] == [
        ("2027-03-23", "09:00"), ("2027-03-25", "09:00")]
    x = [s for s in week["items"] if s["channel"] == "x"]
    assert {s["local_time"] for s in x} == {"12:30"} and {s["format"] for s in x} == {"image"}
    assert x[0]["starts_at"] == "2027-03-22T11:30:00Z" and x[-1]["starts_at"] == "2027-03-28T10:30:00Z"
    assert _week(client, brand_id)["items"] == week["items"]                # reading again makes nothing new


def test_bad_zones_times_ranges_and_duplicate_rules_are_refused(
        alpha: TenantContext, client_as: Callable[[TenantContext], TestClient],
        monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch)
    client = client_as(alpha)
    brand_id = make_brand(alpha)
    error = _error(client.put("/api/calendar/settings", json={"timezone": "Mars/Olympus"}), 422, "validation_error")
    assert "Mars/Olympus" in error["message"]
    _error(client.put("/api/calendar/settings", json={"weekly_run": {"enabled": True, "weekday": 4,
                                                                     "time": "25:00"}}), 422, "validation_error")
    _error(client.put("/api/calendar/settings", json={"timezone": "UTC", "colour": "red"}), 422, "validation_error")
    assert _data(client.get("/api/calendar/settings"))["timezone"] is None
    _error(client.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "x", "weekday": 7,
                                                      "time": "09:00"}), 422, "validation_error")
    _error(client.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "x", "weekday": 1,
                                                      "time": "9am"}), 422, "validation_error")
    _set_up_week(client, brand_id)
    _error(client.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "x", "weekday": 1,
                                                      "time": "12:30"}), 409, "conflict")
    long = {"brand_id": brand_id, "from": MONDAY, "to": (DST_WEEK + dt.timedelta(days=62)).isoformat()}
    _error(client.get("/api/calendar/slots", params=long), 422, "validation_error")
    _error(client.get("/api/calendar/slots", params={"brand_id": brand_id, "from": SUNDAY, "to": MONDAY}), 422,
           "validation_error")
    _error(client.get("/api/calendar/slots", params={"brand_id": brand_id, "from": MONDAY}), 422, "validation_error")
    _error(client.post("/api/calendar/themes", json={"brand_id": brand_id, "name": "Backwards",
                                                     "starts_on": SUNDAY, "ends_on": MONDAY}), 422,
           "validation_error")
    _error(client.get("/api/calendar/slots", params={"brand_id": "br_none", "from": MONDAY, "to": SUNDAY}), 404,
           "not_found")


def test_slots_by_hand_themes_and_a_slot_with_a_post(
        alpha: TenantContext, client_as: Callable[[TenantContext], TestClient],
        monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch)
    client = client_as(alpha)
    brand_id = make_brand(alpha)
    _set_up_week(client, brand_id)
    theme = _data(client.post("/api/calendar/themes", json={"brand_id": brand_id, "name": "Spring launch",
                                                            "pillar": "Launch", "starts_on": "2027-03-01",
                                                            "ends_on": "2027-03-31", "notes": "New plan tiers"}), 201)
    idea = _data(client.post("/api/ideas", json={"brand_id": brand_id, "text": "How the new tiers save 20%",
                                                 "pillar": "Pricing"}), 201)
    manual = _data(client.post("/api/calendar/slots", json={
        "brand_id": brand_id, "date": "2027-03-24", "time": "17:15", "channel": "instagram",
        "idea_id": idea["id"]}), 201)
    assert (manual["origin"], manual["topic"], manual["pillar"], manual["theme_id"], manual["local_time"]) == (
        "manual", "How the new tiers save 20%", "Pricing", theme["id"], "17:15")
    _error(client.post("/api/calendar/slots", json={"brand_id": brand_id, "date": "2027-03-24", "time": "17:15",
                                                    "channel": "instagram"}), 409, "conflict")
    week = _week(client, brand_id)
    assert week["total"] == 10 and {s["theme_id"] for s in week["items"]} == {theme["id"]}

    cadence_slot = week["items"][0]
    curated = _data(client.patch(f"/api/calendar/slots/{cadence_slot['id']}",
                                 json={"topic": "Three numbers from launch week",
                                       "direction": {"angle": "Numbers first", "mode": "dark"}}))
    assert curated["topic"] == "Three numbers from launch week" and curated["direction"]["angle"] == "Numbers first"
    post_id = make_post(alpha, brand_id)
    linked = _data(client.patch(f"/api/calendar/slots/{cadence_slot['id']}", json={"post_id": post_id}))
    assert (linked["status"], linked["post_id"], linked["post_status"]) == ("produced", post_id, "draft")
    _error(client.delete(f"/api/calendar/slots/{cadence_slot['id']}"), 409, "conflict")
    _error(client.patch(f"/api/calendar/slots/{cadence_slot['id']}", json={"topic": "Changed later"}), 409,
           "conflict")

    assert _data(client.delete(f"/api/calendar/slots/{manual['id']}")) == {"deleted": True}
    removed = week["items"][1]
    assert _data(client.delete(f"/api/calendar/slots/{removed['id']}")) == {"deleted": True}
    after = _week(client, brand_id)
    assert after["total"] == 8 and {manual["id"], removed["id"]}.isdisjoint(s["id"] for s in after["items"])
    _error(client.delete(f"/api/calendar/slots/{removed['id']}"), 404, "not_found")

    renamed = _data(client.patch(f"/api/calendar/themes/{theme['id']}", json={"name": "Spring launch, phase 2"}))
    assert renamed["name"] == "Spring launch, phase 2" and renamed["notes"] == "New plan tiers"
    _error(client.patch(f"/api/calendar/themes/{theme['id']}", json={"ends_on": "2027-02-01"}), 422,
           "validation_error")
    listed = _data(client.get("/api/calendar/themes", params={"brand_id": brand_id, "from": "2027-03-10",
                                                              "to": "2027-03-12"}))
    assert [t["id"] for t in listed["items"]] == [theme["id"]] and listed["total"] == 1
    assert _data(client.delete(f"/api/calendar/themes/{theme['id']}")) == {"deleted": True}
    assert {s["theme_id"] for s in _week(client, brand_id)["items"]} == {None}

    rule = _data(client.get("/api/calendar/cadence", params={"brand_id": brand_id}))["items"][-1]
    assert _data(client.patch(f"/api/calendar/cadence/{rule['id']}", json={"active": False}))["active"] is False
    assert _data(client.delete(f"/api/calendar/cadence/{rule['id']}")) == {"deleted": True}
    assert _data(client.get("/api/calendar/cadence", params={"brand_id": brand_id}))["total"] == 8


def test_an_editor_adds_ideas_and_cannot_change_the_cadence(
        alpha: TenantContext, make_ctx: Callable[..., TenantContext],
        client_as: Callable[[TenantContext], TestClient], monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch)
    brand_id = make_brand(alpha)
    admin = client_as(alpha)
    rule = _data(admin.post("/api/calendar/cadence", json={"brand_id": brand_id, "channel": "x", "weekday": 0,
                                                           "time": "10:00"}), 201)
    editor = client_as(make_ctx("alpha", role="editor", sub="ed1"))
    idea = _data(editor.post("/api/ideas", json={"brand_id": brand_id, "text": "Our support team in numbers",
                                                 "link": "https://example.com/support"}), 201)
    assert (idea["source"], idea["status"], idea["priority"], idea["pinned"], idea["created_by"]) == (
        "person", "new", "normal", False, "ed1")
    _error(editor.post("/api/ideas", json={"brand_id": brand_id, "text": "Pin me", "pinned": True}), 403,
           "forbidden")
    _error(editor.patch(f"/api/ideas/{idea['id']}", json={"priority": "high"}), 403, "forbidden")
    assert _data(editor.patch(f"/api/ideas/{idea['id']}", json={"text": "Our support team, by the numbers"}))[
        "text"] == "Our support team, by the numbers"
    for method, path, body in (
            ("POST", "/api/calendar/cadence", {"brand_id": brand_id, "channel": "x", "weekday": 1, "time": "10:00"}),
            ("PATCH", f"/api/calendar/cadence/{rule['id']}", {"time": "11:00"}),
            ("DELETE", f"/api/calendar/cadence/{rule['id']}", None),
            ("PUT", "/api/calendar/settings", {"timezone": "Europe/Berlin"}),
            ("POST", "/api/calendar/themes", {"brand_id": brand_id, "name": "Mine", "starts_on": MONDAY,
                                              "ends_on": SUNDAY}),
            ("POST", "/api/calendar/slots", {"brand_id": brand_id, "date": MONDAY, "time": "08:00", "channel": "x"})):
        _error(editor.request(method, path, json=body), 403, "forbidden")
    assert _data(editor.get("/api/calendar/cadence", params={"brand_id": brand_id}))["items"] == [rule]
    assert _week(editor, brand_id)["total"] == 1                                # editors read the calendar

    viewer = client_as(make_ctx("alpha", role="viewer"))
    _error(viewer.post("/api/ideas", json={"brand_id": brand_id, "text": "A viewer's idea"}), 403, "forbidden")
    listed = _data(viewer.get("/api/ideas", params={"brand_id": brand_id}))
    assert [i["id"] for i in listed["items"]] == [idea["id"]] and listed["total"] == 1

    admin = client_as(alpha)
    _data(admin.patch(f"/api/ideas/{idea['id']}", json={"status": "dismissed"}))
    assert _data(admin.get("/api/ideas", params={"brand_id": brand_id}))["total"] == 0
    dismissed = _data(admin.get("/api/ideas", params={"brand_id": brand_id, "status": "dismissed"}))
    assert [i["id"] for i in dismissed["items"]] == [idea["id"]]
    _error(admin.get("/api/ideas", params={"brand_id": brand_id, "status": "binned"}), 422, "validation_error")
    _error(admin.post("/api/ideas", json={"brand_id": brand_id, "text": "ab"}), 422, "validation_error")


@pytest.mark.parametrize("link", ["javascript:alert(1)", "ftp://example.com/file", "file:///etc/passwd",
                                  "data:text/html,hi", "example.com/no-scheme", "https://"])
def test_an_idea_link_must_be_an_http_or_https_address(
        alpha: TenantContext, client_as: Callable[[TenantContext], TestClient], link: str) -> None:
    brand_id = make_brand(alpha)
    client = client_as(alpha)
    refused = _error(client.post("/api/ideas", json={"brand_id": brand_id, "text": "A linked idea", "link": link}),
                     422, "validation_error")
    assert refused["message"] == "link: the link must be a web address starting with http:// or https://."
    idea = _data(client.post("/api/ideas", json={"brand_id": brand_id, "text": "A linked idea",
                                                 "link": " HTTP://example.com/a "}), 201)
    assert idea["link"] == "HTTP://example.com/a"
    _error(client.patch(f"/api/ideas/{idea['id']}", json={"link": link}), 422, "validation_error")
    assert _data(client.patch(f"/api/ideas/{idea['id']}", json={"link": ""}))["link"] is None


def test_alpha_calendar_and_backlog_are_invisible_to_beta_over_http(
        alpha: TenantContext, beta: TenantContext, client_as: Callable[[TenantContext], TestClient],
        monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch)
    secret = "zebraquartz"
    a_brand = make_brand(alpha, "Alpha Co")
    b_brand = make_brand(beta, "Beta Co")
    client = client_as(alpha)
    _set_up_week(client, a_brand)
    theme = _data(client.post("/api/calendar/themes", json={"brand_id": a_brand, "name": f"Theme {secret}",
                                                            "starts_on": MONDAY, "ends_on": SUNDAY}), 201)
    idea = _data(client.post("/api/ideas", json={"brand_id": a_brand, "text": f"Idea {secret}"}), 201)
    slot = _week(client, a_brand)["items"][0]
    rule = _data(client.get("/api/calendar/cadence", params={"brand_id": a_brand}))["items"][0]
    before = (_week(client, a_brand), _data(client.get(f"/api/ideas/{idea['id']}")))

    client = client_as(beta)
    assert _data(client.get("/api/calendar/settings"))["timezone"] is None        # alpha's zone is alpha's
    week = {"brand_id": a_brand, "from": MONDAY, "to": SUNDAY}
    gone = [
        ("GET", "/api/calendar/slots", week, None), ("GET", "/api/calendar/cadence", {"brand_id": a_brand}, None),
        ("GET", "/api/calendar/themes", {"brand_id": a_brand}, None),
        ("GET", "/api/ideas", {"brand_id": a_brand}, None),
        ("GET", f"/api/ideas/{idea['id']}", None, None),
        ("PATCH", f"/api/ideas/{idea['id']}", None, {"text": "Taken over by beta"}),
        ("DELETE", f"/api/ideas/{idea['id']}", None, None),
        ("POST", "/api/ideas", None, {"brand_id": a_brand, "text": "Planted by beta"}),
        ("PATCH", f"/api/calendar/slots/{slot['id']}", None, {"topic": "Taken over by beta"}),
        ("DELETE", f"/api/calendar/slots/{slot['id']}", None, None),
        ("POST", "/api/calendar/slots", None, {"brand_id": a_brand, "date": MONDAY, "time": "07:00", "channel": "x"}),
        ("PATCH", f"/api/calendar/themes/{theme['id']}", None, {"name": "Taken over"}),
        ("DELETE", f"/api/calendar/themes/{theme['id']}", None, None),
        ("POST", "/api/calendar/themes", None, {"brand_id": a_brand, "name": "Planted", "starts_on": MONDAY,
                                                "ends_on": SUNDAY}),
        ("PATCH", f"/api/calendar/cadence/{rule['id']}", None, {"active": False}),
        ("DELETE", f"/api/calendar/cadence/{rule['id']}", None, None),
        ("POST", "/api/calendar/cadence", None, {"brand_id": a_brand, "channel": "x", "weekday": 0, "time": "07:00"}),
        # alpha's idea and a post id under beta's own brand
        ("POST", "/api/calendar/slots", None, {"brand_id": b_brand, "date": MONDAY, "time": "07:00", "channel": "x",
                                               "idea_id": idea["id"]}),
    ]
    for method, path, params, body in gone:
        response = client.request(method, path, params=params, json=body)
        _error(response, 404, "not_found")
        assert secret not in response.text and a_brand not in response.text.replace(path, "")
    for path in ("/api/calendar/cadence", "/api/calendar/themes", "/api/ideas"):
        assert _data(client.get(path, params={"brand_id": b_brand})) == {"items": [], "total": 0}
    assert _data(client.get("/api/calendar/slots", params={**week, "brand_id": b_brand}))["total"] == 0

    client = client_as(alpha)
    assert (_week(client, a_brand), _data(client.get(f"/api/ideas/{idea['id']}"))) == before
