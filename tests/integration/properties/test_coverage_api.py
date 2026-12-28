"""Coverage (A67) against counts computed independently here (brute force over days), and gap ideas."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from content0.contracts.calendar import CalendarSettingsUpdate
from content0.db import models
from content0.db.session import tenant_session
from content0.llm.client import LLMUnavailable
from content0.properties.coverage import compute_coverage
from content0.tenancy.settings import update_tenant_settings
from tests.fakes.replies_properties import gaps_reply
from tests.integration.properties.conftest import Desk, set_pillars

AS_OF = dt.date(2027, 1, 15)
ZONE = ZoneInfo("America/New_York")
SHARES = {"Delivery": 0.5, "Culture": 0.3, "Product": 0.2}          # Product has no share: it takes the rest
RULES = [  # channel, weekday, format, pillar, active
    ("linkedin", 0, "image", None, True),
    ("linkedin", 3, "carousel", None, True),
    ("x", 2, "auto", "Culture", True),
    ("instagram", 4, "image", None, False),
]
POSTS = [  # local date, local time, channels, format, pillar, status, job outcome, has asset
    (dt.date(2027, 1, 15), "23:30", ["linkedin", "x"], "image", "Delivery", "approved", "succeeded", True),
    (dt.date(2027, 1, 16), "08:00", ["linkedin"], "image", "Delivery", "draft", "succeeded", True),   # after as_of
    (dt.date(2027, 1, 10), "12:00", ["linkedin"], "carousel", "delivery", "draft", "succeeded", True),
    (dt.date(2026, 12, 20), "12:00", ["x"], "image", "Culture", "approved", "succeeded", True),
    (dt.date(2026, 12, 1), "12:00", ["instagram"], "video", None, "draft", "succeeded", True),
    (dt.date(2027, 1, 5), "12:00", ["linkedin"], "image", "Product", "archived", "succeeded", True),
    (dt.date(2027, 1, 6), "12:00", ["linkedin"], "image", "Product", "draft", "failed", False),     # failed draft
    (dt.date(2027, 1, 7), "12:00", ["linkedin"], "image", "Product", "draft", "failed", True),      # still counts
    (dt.date(2026, 10, 17), "12:00", ["linkedin"], "image", "Product", "approved", "succeeded", True),  # day 91
    (dt.date(2026, 10, 18), "12:00", ["linkedin"], "image", "Product", "approved", "succeeded", True),  # day 90
]
HISTORY = [  # kind, local date, format, pillar
    ("linkedin", dt.date(2027, 1, 12), "carousel", "Delivery"),
    ("linkedin", dt.date(2026, 11, 2), "image", None),
    ("x", dt.date(2027, 1, 1), None, "Culture"),                      # no format: not counted
    ("website", dt.date(2027, 1, 2), "image", "Delivery"),            # not a social account: not counted
]


def _utc(day: dt.date, hhmm: str) -> dt.datetime:
    hour, minute = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ZONE).astimezone(dt.UTC)


def _seed(desk: Desk) -> None:
    update_tenant_settings(desk.ctx, CalendarSettingsUpdate(timezone="America/New_York"))
    with tenant_session(desk.ctx) as session:
        for channel, weekday, kind, pillar, active in RULES:
            session.add(models.CadenceRule(brand_id=desk.brand_id, channel=channel, weekday=weekday, time="09:00",
                                           format=kind, pillar=pillar, active=active))
        for day, hhmm, channels, kind, pillar, status, outcome, has_asset in POSTS:
            job = models.Job(kind="produce_post", status=outcome)
            session.add(job)
            session.flush()
            post = models.Post(brand_id=desk.brand_id, topic="A post", format=kind, channels=channels, pillar=pillar,
                               status=status, job_id=job.id, created_at=_utc(day, hhmm))
            session.add(post)
            session.flush()
            if has_asset:
                session.add(models.Asset(post_id=post.id, kind=kind, spec={}))
        props = {}
        for kind in ("linkedin", "x", "website"):
            props[kind] = models.Property(brand_id=desk.brand_id, kind=kind, url=f"https://{kind}.example/acme")
            session.add(props[kind])
        session.flush()
        for number, (kind, day, post_format, pillar) in enumerate(HISTORY):
            session.add(models.PropertyItem(property_id=props[kind].id, brand_id=desk.brand_id, title="Old post",
                                            origin="csv", content_hash=f"h{number}", published_at=_utc(day, "12:00"),
                                            format=post_format, pillar=pillar, text="Old post"))


def _expected() -> tuple[dict, dict]:
    """(counts, targets) keyed (window, pillar, channel, format), by walking every day of each window."""
    counts: dict = {}
    targets: dict = {}
    for window in (30, 90):
        days = [AS_OF - dt.timedelta(days=offset) for offset in range(window)]
        for day, _hhmm, channels, kind, pillar, status, outcome, has_asset in POSTS:
            if day not in days or status == "archived" or (status == "draft" and outcome == "failed" and not has_asset):
                continue
            name = {"delivery": "Delivery"}.get(pillar, pillar)
            for channel in channels:
                key = (window, name, channel, kind)
                counts[key] = counts.get(key, 0) + 1
        for kind_of_account, day, post_format, pillar in HISTORY:
            if day in days and post_format and kind_of_account in ("linkedin", "x", "instagram"):
                key = (window, pillar, kind_of_account, post_format)
                counts[key] = counts.get(key, 0) + 1
        for channel, weekday, kind, pillar, active in RULES:
            if not active:
                continue
            slots = sum(1 for day in days if day.weekday() == weekday)
            split = {pillar: 1.0} if pillar else SHARES
            for name, share in split.items():
                key = (window, name, channel, "image" if kind == "auto" else kind)
                targets[key] = targets.get(key, 0.0) + slots * share
    return counts, targets


def test_the_coverage_matrix_equals_the_independently_computed_counts(desk: Desk) -> None:
    _seed(desk)
    counts, targets = _expected()
    matrix = desk.call("GET", "/api/properties/coverage",
                       params={"brand_id": desk.brand_id, "as_of": AS_OF.isoformat()})["data"]
    assert matrix["as_of"] == "2027-01-15" and matrix["pillars"] == ["Delivery", "Culture", "Product"]
    got_counts = {}
    got_targets = {}
    for cell in matrix["cells"]:
        for window in (30, 90):
            key = (window, cell["pillar"], cell["channel"], cell["format"])
            if cell[f"count_{window}"]:
                got_counts[key] = cell[f"count_{window}"]
            if cell[f"target_{window}"]:
                got_targets[key] = cell[f"target_{window}"]
    assert got_counts == counts
    assert got_targets == {key: round(value, 2) for key, value in targets.items()}
    keys = {(cell["pillar"], cell["channel"], cell["format"]) for cell in matrix["cells"]}
    assert keys == {key[1:] for key in (*counts, *targets)}

    expected_gaps = sorted(
        ((round(targets[key] - counts.get(key, 0), 2), key[0]) for key in targets
         if key[1] is not None and counts.get(key, 0) < round(targets[key], 2)),
        key=lambda pair: (-pair[0], pair[1]))
    assert [(gap["missing"], gap["window"]) for gap in matrix["gaps"]] == expected_gaps
    largest = matrix["gaps"][0]
    assert (largest["pillar"], largest["channel"], largest["format"], largest["window"]) == (
        "Culture", "x", "image", 90)
    assert compute_coverage(desk.ctx, desk.brand_id, AS_OF).model_dump(mode="json") == matrix
    assert desk.llm.calls == []                                     # counted by code, never by the model


def test_gap_ideas_enter_the_backlog_and_the_largest_gap_is_among_them(desk: Desk) -> None:
    _seed(desk)
    desk.llm.replies["gaps"] = gaps_reply()
    job_id = desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id, "max_ideas": 3},
                       expect=202)["data"]["job_id"]
    job = desk.job(job_id)
    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]] == ["coverage", "gaps"]
    assert job["subject"] == {"type": "brand", "id": desk.brand_id}
    largest = compute_coverage(desk.ctx, desk.brand_id).gaps[0]
    with tenant_session(desk.ctx) as session:
        ideas = [session.get(models.Idea, idea_id) for idea_id in job["result"]["idea_ids"]]
    assert 1 <= len(ideas) <= 3
    assert all(idea.source == "gap" and idea.status == "new" and not idea.pinned and idea.reason for idea in ideas)
    assert (ideas[0].pillar, ideas[0].format) == (largest.pillar, largest.format)
    assert len(desk.llm.calls_for("gaps")) == 1
    assert 'G1: pillar "Culture" on X as image' in desk.llm.calls_for("gaps")[0].user


def test_the_largest_gap_gets_an_idea_even_when_the_model_skips_it_and_failures_add_nothing(desk: Desk) -> None:
    _seed(desk)
    desk.llm.replies["gaps"] = gaps_reply(skip=("G1",))
    job = desk.job(desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id},
                             expect=202)["data"]["job_id"])
    largest = compute_coverage(desk.ctx, desk.brand_id).gaps[0]
    with tenant_session(desk.ctx) as session:
        ideas = [session.get(models.Idea, idea_id) for idea_id in job["result"]["idea_ids"]]
    assert len(ideas) == 5 and (ideas[0].pillar, ideas[0].format) == (largest.pillar, largest.format)

    desk.llm.replies["gaps"] = LLMUnavailable("down")
    job = desk.job(desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id},
                             expect=202)["data"]["job_id"])
    assert job["status"] == "failed" and job["error"]["code"] == "llm_unavailable"
    with tenant_session(desk.ctx) as session:
        assert session.query(models.Idea).count() == 5


def test_no_cadence_means_no_gap_and_the_job_is_refused(desk: Desk) -> None:
    matrix = desk.call("GET", "/api/properties/coverage", params={"brand_id": desk.brand_id})["data"]
    assert matrix["gaps"] == [] and matrix["cells"] == []
    refused = desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id}, expect=409)
    assert refused["error"]["code"] == "conflict"
    desk.call("GET", "/api/properties/coverage", params={"brand_id": "br_none"}, expect=404)
    desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id, "max_ideas": 6}, expect=422)


def test_a_brand_without_pillars_finds_gaps_by_its_calendar_themes_and_past_posts(desk: Desk) -> None:
    """No content pillar in the profile: the calendar's themes and the pillars of past posts stand in for them,
    so "Suggest ideas for gaps" still works."""
    set_pillars(desk.ctx, desk.brand_id, [])
    today = compute_coverage(desk.ctx, desk.brand_id).as_of
    with tenant_session(desk.ctx) as session:
        session.add(models.CadenceRule(brand_id=desk.brand_id, channel="linkedin", weekday=1, time="09:00",
                                       format="image", active=True))
        session.add(models.CalendarTheme(brand_id=desk.brand_id, name="Hiring month", pillar=None,
                                         starts_on=today - dt.timedelta(days=10), ends_on=today + dt.timedelta(days=5)))
        session.add(models.CalendarTheme(brand_id=desk.brand_id, name="Long gone", pillar=None,
                                         starts_on=dt.date(2020, 1, 1), ends_on=dt.date(2020, 1, 31)))
        session.add(models.Post(brand_id=desk.brand_id, topic="A post", format="image", channels=["linkedin"],
                                pillar="Customer stories", status="approved"))

    matrix = compute_coverage(desk.ctx, desk.brand_id)
    assert matrix.pillars == ["Hiring month", "Customer stories"]
    assert {gap.pillar for gap in matrix.gaps} == {"Hiring month", "Customer stories"}
    hiring = next(cell for cell in matrix.cells if cell.pillar == "Hiring month")
    customer = next(cell for cell in matrix.cells if cell.pillar == "Customer stories")
    assert hiring.target_90 == customer.target_90 > 0                         # equal shares

    desk.llm.replies["gaps"] = gaps_reply()
    job = desk.job(desk.call("POST", "/api/properties/gaps", json={"brand_id": desk.brand_id},
                             expect=202)["data"]["job_id"])
    assert job["status"] == "succeeded", job
    with tenant_session(desk.ctx) as session:
        pillars = {session.get(models.Idea, idea_id).pillar for idea_id in job["result"]["idea_ids"]}
    assert pillars and pillars <= {"Hiring month", "Customer stories"}

    with tenant_session(desk.ctx) as session:                               # nothing to derive: no gap
        for row in session.query(models.CalendarTheme).all() + session.query(models.Post).all():
            session.delete(row)
    assert compute_coverage(desk.ctx, desk.brand_id).gaps == []
