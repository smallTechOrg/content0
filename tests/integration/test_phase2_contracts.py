"""The Phase 2 contracts slice (P2-0): routes with their final paths and roles, the uniform 501 of what is not
built yet, the new tables and their tenant isolation, the job kinds, tenant settings, the schedule tick, and
posts linked to their slot, idea and property item.

These tests stay true while the other Phase 2 slices fill in their bodies: a built route answers anything but
a 500, and a route that is not built yet answers exactly the 501 envelope.
"""

from __future__ import annotations

import datetime as dt
import typing
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from content0.api.envelope import error_body
from content0.contracts.api import PostCreate, PostFilters, PostOrigin
from content0.contracts.calendar import CalendarSettingsUpdate, IdeaDraft, WeeklyRun
from content0.contracts.jobs import JobKind
from content0.db import models
from content0.db.base import Base
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.errors import Forbidden, NotBuilt, NotFound, ValidationFailed
from content0.jobs import registry, schedule
from content0.posts import library, service
from content0.tenancy import settings as tenant_settings
from content0.tenancy.context import TenantContext
from tests.unit.posts.helpers import SubmittedJobs, install_deps, make_brand, record_jobs

ADMIN, EDITOR, VIEWER = "admin", "editor", "viewer"

# Every Phase 2 route: (method, path) -> minimum role (api.md › Phase 2). Paths are as mounted.
PHASE2_ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/calendar/settings"): VIEWER,
    ("PUT", "/api/calendar/settings"): ADMIN,
    ("GET", "/api/calendar/themes"): VIEWER,
    ("POST", "/api/calendar/themes"): ADMIN,
    ("PATCH", "/api/calendar/themes/{theme_id}"): ADMIN,
    ("DELETE", "/api/calendar/themes/{theme_id}"): ADMIN,
    ("GET", "/api/calendar/cadence"): VIEWER,
    ("POST", "/api/calendar/cadence"): ADMIN,
    ("PATCH", "/api/calendar/cadence/{rule_id}"): ADMIN,
    ("DELETE", "/api/calendar/cadence/{rule_id}"): ADMIN,
    ("GET", "/api/calendar/slots"): VIEWER,
    ("GET", "/api/calendar/entries"): VIEWER,
    ("GET", "/api/calendar/lineup"): VIEWER,
    ("POST", "/api/calendar/slots"): ADMIN,
    ("PATCH", "/api/calendar/slots/{slot_id}"): ADMIN,
    ("DELETE", "/api/calendar/slots/{slot_id}"): ADMIN,
    ("GET", "/api/ideas"): VIEWER,
    ("POST", "/api/ideas"): EDITOR,
    ("GET", "/api/ideas/{idea_id}"): VIEWER,
    ("PATCH", "/api/ideas/{idea_id}"): EDITOR,
    ("DELETE", "/api/ideas/{idea_id}"): EDITOR,
    ("POST", "/api/weekly-batches"): ADMIN,
    ("GET", "/api/weekly-batches"): VIEWER,
    ("GET", "/api/weekly-batches/{batch_id}"): VIEWER,
    ("POST", "/api/weekly-batches/{batch_id}/items/{item_id}/curate"): ADMIN,
    ("POST", "/api/weekly-batches/{batch_id}/produce"): ADMIN,
    ("GET", "/api/review/queue"): VIEWER,
    ("GET", "/api/review/posts/{post_id}/comments"): VIEWER,
    ("POST", "/api/review/posts/{post_id}/comments"): VIEWER,
    ("POST", "/api/review/comments/{comment_id}/resolve"): EDITOR,
    ("POST", "/api/review/posts/{post_id}/request-changes"): ADMIN,
    ("POST", "/api/review/bulk-approve"): ADMIN,
    ("GET", "/api/notifications"): VIEWER,
    ("GET", "/api/notifications/unread-count"): VIEWER,
    ("POST", "/api/notifications/read"): VIEWER,
    ("GET", "/api/properties/coverage"): VIEWER,
    ("POST", "/api/properties/gaps"): EDITOR,
    ("GET", "/api/properties"): VIEWER,
    ("POST", "/api/properties"): ADMIN,
    ("GET", "/api/properties/{property_id}"): VIEWER,
    ("PATCH", "/api/properties/{property_id}"): ADMIN,
    ("DELETE", "/api/properties/{property_id}"): ADMIN,
    ("POST", "/api/properties/{property_id}/read"): EDITOR,
    ("POST", "/api/properties/{property_id}/links"): EDITOR,
    ("POST", "/api/properties/{property_id}/history"): EDITOR,
    ("POST", "/api/properties/{property_id}/read-linkedin"): EDITOR,      # Phase 4 (P4-L)
    ("POST", "/api/properties/linkedin-export"): EDITOR,                  # Phase 4 (P4-X)
    ("POST", "/api/properties/{property_id}/read-service"): EDITOR,       # SMA-253 (A227)
    ("GET", "/api/properties/{property_id}/items"): VIEWER,
    ("GET", "/api/properties/{property_id}/items/{item_id}"): VIEWER,
    ("PATCH", "/api/properties/{property_id}/items/{item_id}"): EDITOR,
    ("DELETE", "/api/properties/{property_id}/items/{item_id}"): EDITOR,
    ("POST", "/api/properties/{property_id}/items/{item_id}/repurpose"): EDITOR,
    ("GET", "/api/properties/{property_id}/items/{item_id}/candidates"): VIEWER,
    ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick"): EDITOR,
    ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss"): EDITOR,
    ("GET", "/api/brands/{brand_id}/memory"): VIEWER,
    ("PATCH", "/api/brands/{brand_id}/memory/{note_id}"): ADMIN,
    ("DELETE", "/api/brands/{brand_id}/memory/{note_id}"): ADMIN,
    ("POST", "/api/brands/{brand_id}/memory/learn"): ADMIN,
}
PHASE2_PREFIXES = ("/api/calendar", "/api/ideas", "/api/weekly-batches", "/api/review", "/api/notifications",
                   "/api/properties")

# A valid request for each route (ids that do not exist: a built route answers 404, never 500).
IDS = {"theme_id": "th_none", "rule_id": "cr_none", "slot_id": "sl_none", "idea_id": "idea_none",
       "batch_id": "wb_none", "item_id": "bi_none", "post_id": "po_none", "comment_id": "cm_none",
       "property_id": "pp_none", "candidate_id": "rc_none", "brand_id": "br_none", "note_id": "bm_none"}
QUERIES = {"/api/calendar/themes": {"brand_id": "br_none"}, "/api/calendar/cadence": {"brand_id": "br_none"},
           "/api/calendar/slots": {"brand_id": "br_none", "from": "2027-01-04", "to": "2027-01-10"},
           "/api/calendar/entries": {"brand_id": "br_none", "from": "2027-01-04", "to": "2027-01-10"},
           "/api/calendar/lineup": {"brand_id": "br_none"},
           "/api/ideas": {"brand_id": "br_none"}, "/api/weekly-batches": {"brand_id": "br_none"},
           "/api/properties": {"brand_id": "br_none"}, "/api/properties/coverage": {"brand_id": "br_none"}}
BODIES: dict[tuple[str, str], Any] = {
    ("PUT", "/api/calendar/settings"): {"timezone": "Europe/Berlin"},
    ("POST", "/api/calendar/themes"): {"brand_id": "br_none", "name": "Launch month", "starts_on": "2027-01-01",
                                       "ends_on": "2027-01-31"},
    ("PATCH", "/api/calendar/themes/{theme_id}"): {"name": "Renamed"},
    ("POST", "/api/calendar/cadence"): {"brand_id": "br_none", "channel": "linkedin", "weekday": 1, "time": "09:30"},
    ("PATCH", "/api/calendar/cadence/{rule_id}"): {"active": False},
    ("POST", "/api/calendar/slots"): {"brand_id": "br_none", "date": "2027-01-05", "time": "10:00",
                                      "channel": "x"},
    ("PATCH", "/api/calendar/slots/{slot_id}"): {"topic": "A topic by hand"},
    ("POST", "/api/ideas"): {"brand_id": "br_none", "text": "Customer story about speed"},
    ("PATCH", "/api/ideas/{idea_id}"): {"pinned": True},
    ("POST", "/api/weekly-batches"): {"brand_id": "br_none"},
    ("POST", "/api/weekly-batches/{batch_id}/items/{item_id}/curate"): {"action": "accept"},
    ("POST", "/api/weekly-batches/{batch_id}/produce"): {},
    ("POST", "/api/review/posts/{post_id}/comments"): {"body": "Shorter headline, please."},
    ("POST", "/api/review/comments/{comment_id}/resolve"): {},
    ("POST", "/api/review/posts/{post_id}/request-changes"): {"comment": "The figure needs a source."},
    ("POST", "/api/review/bulk-approve"): {"post_ids": ["po_none"]},
    ("POST", "/api/notifications/read"): {"all": True},
    ("POST", "/api/properties/gaps"): {"brand_id": "br_none"},
    ("POST", "/api/properties"): {"brand_id": "br_none", "kind": "blog", "url": "https://example.com/blog"},
    ("PATCH", "/api/properties/{property_id}"): {"name": "Blog"},
    ("POST", "/api/properties/{property_id}/links"): {"urls": ["https://example.com/a"]},
    ("POST", "/api/properties/{property_id}/history"): {"format": "csv", "text": "date,text\n2026-12-01,Hello\n"},
    ("PATCH", "/api/properties/{property_id}/items/{item_id}"): {"published_at": "2026-12-01T10:00:00Z"},
    ("POST", "/api/properties/{property_id}/items/{item_id}/repurpose"): {},
    ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick"): {"to": "idea"},
    ("PATCH", "/api/brands/{brand_id}/memory/{note_id}"): {"enabled": False},
}
NOT_BUILT_HINT = "It arrives with a later part of phase 2."
ROLE_ORDER = {VIEWER: 1, EDITOR: 2, ADMIN: 3}


def _mounted(app: Any) -> set[tuple[str, str]]:
    return {(method.upper(), path) for path, operations in app.openapi()["paths"].items() for method in operations}


def _request(client: TestClient, method: str, template: str) -> Any:
    path = template
    for name, value in IDS.items():
        path = path.replace("{" + name + "}", value)
    body = BODIES.get((method, template))
    if body is None and method in ("POST", "PUT", "PATCH"):
        body = {}
    return client.request(method, path, params=QUERIES.get(template) if method == "GET" else None,
                          json=body if method in ("POST", "PUT", "PATCH") else None)


# --- routes ---------------------------------------------------------------------------------------------------

def test_every_phase_2_route_is_mounted_with_its_final_path_and_nothing_else_is(app: Any) -> None:
    mounted = _mounted(app)
    assert set(PHASE2_ROUTES) <= mounted, sorted(set(PHASE2_ROUTES) - mounted)
    phase2 = {(method, path) for method, path in mounted
              if path.startswith(PHASE2_PREFIXES) or path.startswith("/api/brands/{brand_id}/memory")}
    assert phase2 == set(PHASE2_ROUTES), sorted(phase2 ^ set(PHASE2_ROUTES))


def test_a_lower_role_is_refused_on_every_phase_2_route_before_anything_else(
        app: Any, make_ctx: Callable[..., TenantContext],
        client_as: Callable[[TenantContext], TestClient]) -> None:
    refused = 0
    for (method, template), role in sorted(PHASE2_ROUTES.items()):
        for lower in (VIEWER, EDITOR):
            if ROLE_ORDER[lower] >= ROLE_ORDER[role]:
                continue
            response = _request(client_as(make_ctx("alpha", role=lower)), method, template)
            assert response.status_code == 403, f"{lower} {method} {template}: {response.status_code}"
            assert response.json()["error"]["code"] == "forbidden"
            refused += 1
    roles = list(PHASE2_ROUTES.values())
    assert refused == roles.count(EDITOR) + 2 * roles.count(ADMIN) == 16 + 2 * 21     # P4-L, P4-X, A227, A239 routes


def test_every_phase_2_route_answers_the_uniform_501_until_built_and_never_a_500(
        app: Any, alpha: TenantContext, client_as: Callable[[TenantContext], TestClient]) -> None:
    client = client_as(alpha)
    for method, template in sorted(PHASE2_ROUTES):
        response = _request(client, method, template)
        where = f"{method} {template}"
        assert response.status_code < 500 or response.status_code == 501, f"{where}: {response.text[:300]}"
        if response.status_code == 501:
            error = response.json()["error"]
            assert set(error) == {"code", "message", "hint"}, where
            assert error["code"] == "not_built" and error["message"].endswith(" is not built yet."), where
            assert error["hint"] == NOT_BUILT_HINT, where


def test_not_built_renders_as_the_error_envelope() -> None:
    error = NotBuilt("The calendar")
    assert error.status == 501
    assert error_body(error.code, error.message, error.hint) == {"error": {
        "code": "not_built", "message": "The calendar is not built yet.", "hint": NOT_BUILT_HINT}}


# --- jobs -----------------------------------------------------------------------------------------------------

def test_every_job_kind_has_a_handler_that_imports() -> None:
    kinds = set(typing.get_args(JobKind))
    assert {"weekly_batch", "gap_ideas", "repurpose_item", "property_refresh", "learn_notes"} <= kinds
    assert set(registry.HANDLERS) == kinds
    for kind in kinds:
        assert callable(registry.resolve(kind)), kind


# --- tables ---------------------------------------------------------------------------------------------------

def _world(ctx: TenantContext) -> dict[type, str]:
    """One row of every Phase 2 table, made by ``ctx``."""
    now = dt.datetime(2027, 1, 5, 9, 0, tzinfo=dt.UTC)
    with tenant_session(ctx) as session:
        brand = models.Brand(name=f"Brand of {ctx.tenant}", status="draft")
        session.add(brand)
        session.flush()
        post = models.Post(brand_id=brand.id, title="t", topic="topic", format="image", channels=["x"],
                           direction={}, status="draft")
        theme = models.CalendarTheme(brand_id=brand.id, name="Launch", starts_on=now.date(), ends_on=now.date())
        rule = models.CadenceRule(brand_id=brand.id, channel="x", weekday=1, time="10:00")
        idea = models.Idea(brand_id=brand.id, text="An idea")
        batch = models.WeeklyBatch(brand_id=brand.id, week_start=dt.date(2027, 1, 4))
        prop = models.Property(brand_id=brand.id, kind="blog", url="https://example.com/blog")
        memory = models.BrandMemory(brand_id=brand.id, text="Short headlines")
        notification = models.Notification(recipient_sub="u1", kind="approved", subject_type="post",
                                           subject_id="po_x", title="Approved")
        session.add_all([post, theme, rule, idea, batch, prop, memory, notification])
        session.flush()
        slot = models.CalendarSlot(brand_id=brand.id, starts_at=now, channel="x", cadence_rule_id=rule.id)
        item = models.PropertyItem(property_id=prop.id, brand_id=brand.id, title="Post", origin="feed",
                                   content_hash="h")
        comment = models.ReviewComment(post_id=post.id, body="Nice", author_sub="u1")
        session.add_all([slot, item, comment])
        session.flush()
        batch_item = models.WeeklyBatchItem(batch_id=batch.id, slot_id=slot.id)
        chunk = models.PropertyItemChunk(item_id=item.id, brand_id=brand.id, text="t", terms="t")
        candidate = models.RepurposeCandidate(item_id=item.id, point="p", passage="q", format="image")
        session.add_all([batch_item, chunk, candidate])
        session.flush()
        rows = [theme, rule, idea, batch, prop, memory, notification, slot, item, comment, batch_item, chunk,
                candidate]
        return {type(row): row.id for row in rows}


def test_every_phase_2_table_is_invisible_to_another_tenant(alpha: TenantContext, beta: TenantContext) -> None:
    made = _world(alpha)
    phase2 = {"calendar_theme", "cadence_rule", "idea", "weekly_batch", "calendar_slot", "weekly_batch_item",
              "review_comment", "notification", "property", "property_item", "property_item_chunk",
              "repurpose_candidate", "brand_memory"}
    assert {model.__tablename__ for model in made} == phase2 and phase2 <= set(Base.metadata.tables)
    with tenant_session(beta) as session:
        for model, row_id in made.items():
            assert session.get(model, row_id) is None, model.__tablename__
            assert session.scalar(select(func.count()).select_from(model)) == 0, model.__tablename__
    with tenant_session(alpha) as session:
        for model, row_id in made.items():
            assert session.get(model, row_id) is not None, model.__tablename__


# --- tenant settings ----------------------------------------------------------------------------------------------

def test_tenant_settings_default_to_no_zone_and_a_friday_morning_run(alpha: TenantContext) -> None:
    shown = tenant_settings.calendar_settings(alpha)
    assert shown.timezone is None and shown.effective_timezone == "UTC"
    assert (shown.weekly_run.enabled, shown.weekly_run.weekday, shown.weekly_run.time) == (True, 4, "09:00")


def test_an_admin_sets_the_zone_and_weekly_run_and_other_tenants_keep_theirs(
        alpha: TenantContext, beta: TenantContext, make_ctx: Callable[..., TenantContext]) -> None:
    saved = tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(timezone="Europe/Berlin"))
    assert saved.timezone == "Europe/Berlin" and saved.weekly_run.weekday == 4
    tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(
        weekly_run=WeeklyRun(enabled=True, weekday=3, time="16:30")))
    current = tenant_settings.get_tenant_settings(alpha)
    assert (current.timezone, current.weekly_run.weekday, current.weekly_run.time) == ("Europe/Berlin", 3, "16:30")
    assert tenant_settings.get_tenant_settings(beta).timezone is None
    with pytest.raises(ValidationFailed):
        tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(timezone="Mars/Olympus"))
    with pytest.raises(Forbidden):
        tenant_settings.update_tenant_settings(make_ctx("alpha", role="editor"),
                                               CalendarSettingsUpdate(timezone="UTC"))


def test_weeks_start_on_monday_in_the_tenant_zone_and_local_times_cross_clock_changes(alpha: TenantContext) -> None:
    tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(timezone="Pacific/Auckland"))
    # Sunday 2027-01-10 12:00 UTC is already Monday 01:00 in Auckland: the coming week is the one after.
    now = dt.datetime(2027, 1, 10, 12, 0, tzinfo=dt.UTC)
    assert tenant_settings.local_today(alpha, now) == dt.date(2027, 1, 11)
    assert tenant_settings.coming_week(alpha, now) == dt.date(2027, 1, 18)
    assert tenant_settings.week_start_of(dt.date(2027, 1, 17)) == dt.date(2027, 1, 11)
    berlin = tenant_settings.ZoneInfo("Europe/Berlin")
    assert tenant_settings.local_instant(berlin, dt.date(2027, 1, 5), "09:00") == dt.datetime(2027, 1, 5, 8, 0,
                                                                                              tzinfo=dt.UTC)
    assert tenant_settings.local_instant(berlin, dt.date(2027, 7, 6), "09:00") == dt.datetime(2027, 7, 6, 7, 0,
                                                                                              tzinfo=dt.UTC)
    assert tenant_settings.local_parts(berlin, dt.datetime(2027, 7, 6, 7, 0, tzinfo=dt.UTC)) == (
        dt.date(2027, 7, 6), "09:00")


# --- the schedule tick (A66) ----------------------------------------------------------------------------------------

FRIDAY_LATE = dt.datetime(2027, 1, 8, 10, 0, tzinfo=dt.UTC)        # Friday, after 09:00 UTC
THURSDAY = dt.datetime(2027, 1, 7, 10, 0, tzinfo=dt.UTC)


def _ready_brand_with_cadence(ctx: TenantContext) -> str:
    with tenant_session(ctx) as session:
        brand = models.Brand(name="Planned", status="active")
        session.add(brand)
        session.flush()
        version = models.BrandVersion(brand_id=brand.id, number=1, profile={}, design_system={})
        session.add(version)
        session.flush()
        brand.current_version_id = version.id
        session.add(models.CadenceRule(brand_id=brand.id, channel="linkedin", weekday=1, time="09:00"))
        return brand.id


def test_the_weekly_run_is_due_from_its_weekday_and_time_in_the_tenant_zone(alpha: TenantContext) -> None:
    assert schedule.weekly_run_due(alpha, FRIDAY_LATE) is True
    assert schedule.weekly_run_due(alpha, THURSDAY) is False
    assert schedule.weekly_run_due(alpha, dt.datetime(2027, 1, 8, 8, 59, tzinfo=dt.UTC)) is False
    tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(timezone="America/New_York"))
    assert schedule.weekly_run_due(alpha, FRIDAY_LATE) is False                 # 05:00 in New York
    tenant_settings.update_tenant_settings(alpha, CalendarSettingsUpdate(
        weekly_run=WeeklyRun(enabled=False, weekday=4, time="09:00")))
    assert schedule.weekly_run_due(alpha, dt.datetime(2027, 1, 9, 20, 0, tzinfo=dt.UTC)) is False


def test_a_tick_asks_each_slice_once_and_a_second_tick_starts_nothing(
        monkeypatch: pytest.MonkeyPatch, alpha: TenantContext, beta: TenantContext) -> None:
    from content0.agent.planning import service as planning
    from content0.properties import service as properties_service

    brand_id = _ready_brand_with_cadence(alpha)
    _ready_brand_with_cadence(beta)
    with tenant_session(alpha) as session:
        session.add(models.Property(brand_id=brand_id, kind="blog", url="https://example.com/blog"))
        session.add(models.Property(brand_id=brand_id, kind="linkedin", url="https://linkedin.example/acme"))
    started: list[tuple[str, str, dt.date]] = []

    def fake_start(ctx: TenantContext, brand: str, week: dt.date | None = None, *, scheduled: bool = False) -> tuple:
        assert scheduled and ctx.actor.sub == "system" and ctx.role == "editor"
        assert week is not None
        with tenant_session(ctx) as session:
            row = models.WeeklyBatch(brand_id=brand, week_start=week)
            session.add(row)
            session.flush()
            started.append((ctx.tenant, brand, week))
            return row.id, "job_fake"

    reads: list[str] = []

    def fake_refresh(ctx: TenantContext, property_id: str, urls: list[str] | None = None) -> str:
        reads.append(property_id)                       # no real web in this test
        return "job_read"

    monkeypatch.setattr(planning, "start_weekly_batch", fake_start)
    monkeypatch.setattr(properties_service, "start_refresh", fake_refresh)
    first = schedule.tick(FRIDAY_LATE)
    assert sorted(tenant for tenant, _, _ in started) == ["alpha", "beta"]
    assert {week for _, _, week in started} == {dt.date(2027, 1, 11)}
    assert first.weekly_batches == ["job_fake", "job_fake"]
    assert first.property_reads == ["job_read"] and len(reads) == 1      # the blog; a LinkedIn page is never read
    assert first.not_built == set() or "property_refresh" not in first.not_built
    assert first.errors == 0
    second = schedule.tick(FRIDAY_LATE + dt.timedelta(minutes=5))
    assert second.weekly_batches == [] and len(started) == 2


def test_only_stale_website_and_blog_properties_and_brands_with_approvals_are_due(alpha: TenantContext) -> None:
    brand_id = _ready_brand_with_cadence(alpha)
    now = FRIDAY_LATE
    with tenant_session(alpha) as session:
        fresh = models.Property(brand_id=brand_id, kind="website", url="https://example.com",
                                last_read_at=now - dt.timedelta(hours=2))
        stale = models.Property(brand_id=brand_id, kind="blog", url="https://example.com/blog",
                                last_read_at=now - dt.timedelta(hours=25))
        social = models.Property(brand_id=brand_id, kind="x", url="https://x.example/acme")
        session.add_all([fresh, stale, social])
        session.flush()
        stale_id = stale.id
    assert schedule.properties_due_for_read(alpha, now) == [stale_id]
    assert schedule.brands_due_for_learning(alpha, now) == []
    with tenant_session(alpha) as session:
        session.add(models.Post(brand_id=brand_id, title="t", topic="t", format="image", channels=["x"],
                                direction={}, status="approved"))
    assert schedule.brands_due_for_learning(alpha, now) == [brand_id]
    with tenant_session(alpha) as session:
        session.add(models.Job(kind="learn_notes", status="succeeded", input={}, steps=[], usage={},
                               subject_type="brand", subject_id=brand_id, created_at=now))
    assert schedule.brands_due_for_learning(alpha, now + dt.timedelta(days=1)) == []
    assert schedule.brands_due_for_learning(alpha, now + dt.timedelta(days=8)) == [brand_id]


# --- posts linked to their origin ----------------------------------------------------------------------------------

@pytest.fixture
def wiring() -> Deps:
    return install_deps()


@pytest.fixture
def jobs(monkeypatch: pytest.MonkeyPatch) -> SubmittedJobs:
    return record_jobs(monkeypatch)


def _origin_rows(ctx: TenantContext, brand_id: str) -> tuple[str, str, str]:
    with tenant_session(ctx) as session:
        slot = models.CalendarSlot(brand_id=brand_id, starts_at=FRIDAY_LATE, channel="linkedin", pillar="Proof")
        idea = models.Idea(brand_id=brand_id, text="Teams ship faster", pillar="Speed")
        prop = models.Property(brand_id=brand_id, kind="blog", url="https://example.com/blog")
        session.add_all([slot, idea, prop])
        session.flush()
        item = models.PropertyItem(property_id=prop.id, brand_id=brand_id, title="Article", origin="feed",
                                   content_hash="h", pillar="Craft")
        session.add(item)
        session.flush()
        return slot.id, idea.id, item.id


def test_posts_made_from_a_slot_an_idea_and_an_item_are_linked_and_produced_in_one_job(
        ctx: TenantContext, wiring: Deps, jobs: SubmittedJobs) -> None:
    brand_id = make_brand(ctx, wiring)
    slot_id, idea_id, item_id = _origin_rows(ctx, brand_id)
    body = {"brand_id": brand_id, "channels": ["linkedin"], "format": "image"}
    items = [
        service.NewPost(PostCreate(topic="From the slot and the idea", **body),
                        PostOrigin(slot_id=slot_id, idea_id=idea_id)),
        service.NewPost(PostCreate(topic="From the article", **body), PostOrigin(property_item_id=item_id)),
        service.NewPost(PostCreate(topic="Plain post", **body), pillar="Culture"),
    ]
    post_ids, job_id = service.create_linked_posts(ctx, items, subject=("weekly_batch", "wb_x"))
    assert jobs.of("produce_post") == [{"post_ids": post_ids}]
    with tenant_session(ctx) as session:
        posts = [session.get(models.Post, post_id) for post_id in post_ids]
        assert [(p.slot_id, p.idea_id, p.property_item_id, p.pillar) for p in posts] == [
            (slot_id, idea_id, None, "Proof"), (None, None, item_id, "Craft"), (None, None, None, "Culture")]
        assert all(p.job_id == job_id for p in posts)
        slot, idea = session.get(models.CalendarSlot, slot_id), session.get(models.Idea, idea_id)
        assert (slot.post_id, slot.status, idea.status) == (post_ids[0], "produced", "used")
        job = session.get(models.Job, job_id)
        assert (job.subject_type, job.subject_id) == ("weekly_batch", "wb_x")
    summaries = {row.id: row for row in library.list_posts(ctx, PostFilters(brand_id=brand_id)).items}
    assert summaries[post_ids[0]].origin == PostOrigin(slot_id=slot_id, idea_id=idea_id)
    assert summaries[post_ids[1]].origin == PostOrigin(property_item_id=item_id)
    assert summaries[post_ids[2]].origin is None
    assert "origin" not in summaries[post_ids[2]].model_dump(mode="json")


def test_an_origin_of_another_brand_creates_nothing(ctx: TenantContext, wiring: Deps, jobs: SubmittedJobs) -> None:
    brand_id = make_brand(ctx, wiring)
    other = make_brand(ctx, wiring, "Other Co")
    slot_id, _, _ = _origin_rows(ctx, other)
    item = service.NewPost(PostCreate(brand_id=brand_id, topic="Wrong slot", channels=["x"], format="image"),
                           PostOrigin(slot_id=slot_id))
    with pytest.raises(NotFound):
        service.create_linked_posts(ctx, [item])
    with tenant_session(ctx) as session:
        assert session.scalar(select(func.count()).select_from(models.Post)) == 0
        assert session.get(models.CalendarSlot, slot_id).status == "open"
    assert jobs.calls == []
    with pytest.raises(ValidationFailed):
        service.create_linked_posts(ctx, [])


def test_a_post_produced_by_a_batch_job_counts_as_working(ctx: TenantContext, wiring: Deps) -> None:
    brand_id = make_brand(ctx, wiring)
    with tenant_session(ctx) as session:
        job = models.Job(kind="produce_post", status="running", input={}, steps=[], usage={},
                         subject_type="weekly_batch", subject_id="wb_x")
        session.add(job)
        session.flush()
        post = models.Post(brand_id=brand_id, title="t", topic="t", format="image", channels=["x"], direction={},
                           status="draft", job_id=job.id)
        session.add(post)
        session.flush()
        assert service.is_working(session, ctx, post.id) is True
        job.status = "succeeded"
        session.flush()
        assert service.is_working(session, ctx, post.id) is False


def test_archived_posts_are_hidden_from_the_library_unless_asked_for(ctx: TenantContext, wiring: Deps) -> None:
    brand_id = make_brand(ctx, wiring)
    with tenant_session(ctx) as session:
        for status in ("draft", "changes_requested", "archived"):
            session.add(models.Post(brand_id=brand_id, title=status, topic="t", format="image", channels=["x"],
                                    direction={}, status=status))
    listed = library.list_posts(ctx, PostFilters())
    assert sorted(row.status for row in listed.items) == ["changes_requested", "draft"] and listed.total == 2
    archived = library.list_posts(ctx, PostFilters(status="archived"))
    assert [row.status for row in archived.items] == ["archived"] and archived.total == 1


def test_agent_ideas_enter_the_backlog_as_new_and_unpinned(ctx: TenantContext, wiring: Deps) -> None:
    from content0.calendar.ideas import create_ideas

    brand_id = make_brand(ctx, wiring)
    ids = create_ideas(ctx, brand_id, [IdeaDraft(text="Cover the pricing pillar on X", source="gap",
                                                 reason="0 of 4 posts in 30 days", pillar="Pricing")])
    with tenant_session(ctx) as session:
        row = session.get(models.Idea, ids[0])
        assert (row.source, row.status, row.pinned, row.pillar, row.created_by) == ("gap", "new", False, "Pricing",
                                                                                   ctx.actor.sub)
    with pytest.raises(NotFound):
        create_ideas(ctx, "br_none", [IdeaDraft(text="Nothing", source="gap")])
