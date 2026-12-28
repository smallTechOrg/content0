"""Two tenants over HTTP, on every mounted ``/api`` route.

Alpha owns a full world built through the normal path: an imported brand (sources, bundled fonts, logos, an
applied proposal, a saved version), references, an approved image post with its files and pack, and the jobs
that made them; and its Phase 2 world: a time zone, a theme, cadence rules, a slot by hand, ideas (one pinned), a
proposed weekly batch with its items, a comment anchored to a caption, a notification, a social property with
imported items and a repurpose candidate, and a learned memory note. Beta, an admin of another tenant with a
ready brand of its own (and a theme and an idea), then calls every route of the API with alpha's ids. Nothing
of alpha may be read, listed, changed, downloaded or zipped, and no answer may contain an alpha id or alpha's text.

The routes are enumerated from the application itself: a route that is mounted and has no probe here fails
the test, so a new route cannot be forgotten.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.deps import reset_deps
from content0.design.defaults import starter_design_system
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.fakes import replies_brand, replies_production
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_planning import candidates_reply
from tests.fixtures.smalltech import demo
from tests.unit.posts.helpers import install_deps

pytestmark = pytest.mark.browser

SECRET = "zebraquartz"                       # a word only alpha's material contains
ALPHA_BRAND = "Alpha Confidential"
NOT_API = {"/api/openapi.json", "/api/docs", "/api/{path:path}"}

# --- which routes exist ---------------------------------------------------------------------------------------

def _walk(routes: list[Any], prefix: str, found: set[tuple[str, str]]) -> None:
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:                                   # a router included under a prefix
            context = getattr(route, "include_context", None)
            _walk(list(inner.routes), prefix + (getattr(context, "prefix", "") or ""), found)
            continue
        path, methods = getattr(route, "path", None), getattr(route, "methods", None)
        if isinstance(path, str) and methods:
            for method in methods:
                if method not in ("HEAD", "OPTIONS"):
                    found.add((method, prefix + path))
        elif hasattr(route, "routes") and isinstance(path, str):
            _walk(list(route.routes), prefix + path, found)


def api_operations(app: Any) -> set[tuple[str, str]]:
    """Every (method, path template) under ``/api``: from the route tree and from the OpenAPI document."""
    found: set[tuple[str, str]] = set()
    _walk(list(app.routes), "", found)
    for path, operations in app.openapi()["paths"].items():
        found |= {(method.upper(), path) for method in operations}
    return {(method, path) for method, path in found if path.startswith("/api/") and path not in NOT_API}


# --- the two worlds ---------------------------------------------------------------------------------------------

@dataclass
class World:
    ctx: TenantContext
    brand: str = ""
    version: str = ""
    source: str = ""
    proposal: str = ""
    font: str = ""
    reference: str = ""
    post: str = ""
    asset: str = ""
    jobs: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    profile: dict[str, Any] = field(default_factory=dict)
    design: dict[str, Any] = field(default_factory=dict)
    spec: dict[str, Any] = field(default_factory=dict)
    # Phase 2
    theme: str = ""
    rule: str = ""
    slot: str = ""
    idea: str = ""
    batch: str = ""
    batch_item: str = ""
    week: dt.date | None = None
    comment: str = ""
    notification: str = ""
    property: str = ""
    item: str = ""
    candidate: str = ""
    note: str = ""
    figma_file: str = ""                 # A234

    def ids(self) -> list[str]:
        return [self.brand, self.version, self.source, self.proposal, self.font, self.reference, self.post,
                self.asset, *self.jobs, *self.files, self.theme, self.rule, self.slot, self.idea, self.batch,
                self.batch_item, self.comment, self.notification, self.property, self.item, self.candidate,
                self.note, self.figma_file]


def _rows(ctx: TenantContext, model: Any) -> list[Any]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(model)).all()
        session.expunge_all()
        return list(rows)


def build_world(client: TestClient, llm: FakeLLM, ctx: TenantContext, name: str, *, with_post: bool) -> World:
    imported = demo.import_brand(client, name, script=lambda source_id: replies_brand.install(llm, source_id))
    world = World(ctx=ctx, brand=imported.brand_id, version=imported.detail["version_id"],
                  source=imported.source_id, proposal=imported.proposal["id"],
                  profile=imported.detail["profile"], design=imported.detail["design_system"])
    world.font = client.get(f"/api/brands/{world.brand}/fonts").json()["data"]["items"][0]["id"]
    if with_post:
        pasted = client.post(f"/api/brands/{world.brand}/sources", json={
            "kind": "paste", "title": f"Pricing notes {SECRET}",
            "text": f"Internal: the {SECRET} pricing tier rises by 12% in March. Not for anyone else."})
        assert pasted.status_code == 201, pasted.text
        reference = client.post("/api/references", json={
            "brand_id": world.brand, "kind": "text", "title": f"Board memo {SECRET}",
            "text": f"The {SECRET} board memo says revenue grew 31%."})
        assert reference.status_code == 201, reference.text
        world.reference = reference.json()["data"]["id"]
        uploaded = client.post("/api/references/upload", data={"brand_id": world.brand},
                               files={"file": ("memo.txt", f"{SECRET} attachment".encode(), "text/plain")})
        assert uploaded.status_code == 201, uploaded.text

        sample = demo.image_samples()["hero_number"]
        replies_production.install(llm)
        llm.replies["design_image"] = replies_production.design_image_reply([sample.spec])
        detail, job = demo.produce(client, {
            "brand_id": world.brand, "topic": f"{sample.topic} ({SECRET})", "channels": ["linkedin", "x"],
            "format": "image", "direction": sample.direction(mode="dark", reference_ids=[world.reference])})
        assert job["status"] == "succeeded" and detail["assets"][0]["status"] == "ready", (job, detail["assets"])
        world.post, world.asset, world.spec = detail["id"], detail["assets"][0]["id"], detail["assets"][0]["spec"]
        for status in ("in_review", "approved"):
            moved = client.post(f"/api/posts/{world.post}/status", json={"status": status})
            assert moved.status_code == 200, moved.text
    world.jobs = [row.id for row in _rows(ctx, models.Job)]
    world.files = [row.id for row in _rows(ctx, models.AssetFile)]
    return world


def _data(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()["data"]


def build_phase2(client: TestClient, llm: FakeLLM, world: World) -> None:
    """Alpha's calendar, backlog, weekly batch, review thread, notification, property and memory, made through
    the API where the API makes them; the candidate and the memory note (each the output of a model job) and
    the notification (sent to another person) are stored directly."""
    ctx, brand = world.ctx, world.brand
    _data(client.put("/api/calendar/settings", json={"timezone": "Europe/Berlin"}))
    world.theme = _data(client.post("/api/calendar/themes", json={
        "brand_id": brand, "name": f"Launch month {SECRET}", "starts_on": "2027-01-01", "ends_on": "2027-12-31",
        "notes": f"Everything about the {SECRET} launch."}), 201)["id"]
    world.rule = _data(client.post("/api/calendar/cadence", json={
        "brand_id": brand, "channel": "linkedin", "weekday": 1, "time": "09:00"}), 201)["id"]
    _data(client.post("/api/calendar/cadence", json={"brand_id": brand, "channel": "x", "weekday": 3,
                                                     "time": "12:30", "format": "image"}), 201)
    world.idea = _data(client.post("/api/ideas", json={
        "brand_id": brand, "text": f"The {SECRET} pricing story, told by the finance lead", "pinned": True,
        "priority": "high"}), 201)["id"]
    _data(client.post("/api/ideas", json={"brand_id": brand, "text": f"Five lessons from the {SECRET} pilot"}), 201)

    llm.replies["candidates"] = candidates_reply()
    started = _data(client.post("/api/weekly-batches", json={"brand_id": brand}), 202)
    assert _data(client.get(f"/api/jobs/{started['job_id']}"))["status"] == "succeeded"
    batch = _data(client.get(f"/api/weekly-batches/{started['batch_id']}"))
    assert batch["items"] and all(item["candidate"] for item in batch["items"]), batch
    world.batch, world.batch_item = batch["id"], batch["items"][0]["id"]
    world.week = dt.date.fromisoformat(batch["week_start"])
    _data(client.post(f"/api/weekly-batches/{world.batch}/items/{world.batch_item}/curate",
                      json={"action": "rewrite", "topic": f"The {SECRET} launch, week one"}))
    world.slot = _data(client.post("/api/calendar/slots", json={
        "brand_id": brand, "date": (world.week + dt.timedelta(days=5)).isoformat(), "time": "10:00",
        "channel": "linkedin", "topic": f"A hand-made {SECRET} slot", "idea_id": world.idea}), 201)["id"]

    world.comment = _data(client.post(f"/api/review/posts/{world.post}/comments", json={
        "body": f"The {SECRET} figure needs a source", "anchor": {"kind": "caption", "channel": "linkedin"}}),
        201)["id"]

    world.property = _data(client.post("/api/properties", json={
        "brand_id": brand, "kind": "linkedin", "url": "https://www.linkedin.com/company/alpha-confidential",
        "name": f"Alpha {SECRET} page"}), 201)["id"]
    imported = _data(client.post(f"/api/properties/{world.property}/history", json={
        "format": "paste", "text": f"2026-11-02\nOur {SECRET} tier launched today with three plans.\n---\n"
                                   f"2026-11-09\nWhat the {SECRET} pilot taught us about onboarding."}))
    assert imported["imported"] == 2, imported
    world.item = _data(client.get(f"/api/properties/{world.property}/items"))["items"][0]["id"]

    with tenant_session(ctx) as session:
        item = session.get(models.PropertyItem, world.item)
        candidate = models.RepurposeCandidate(item_id=world.item, point=f"The {SECRET} tier has three plans",
                                              passage=item.text[:40], format="image", slide_points=[])
        note = models.BrandMemory(brand_id=brand, kind="preference", text=f"Headlines name the {SECRET} tier",
                                  evidence={"summary": "2 of 3 posts", "count": 2, "total": 3,
                                            "post_ids": [world.post]})
        notice = models.Notification(recipient_sub=ctx.actor.sub, kind="commented", subject_type="post",
                                     subject_id=world.post, title=f"New comment on {SECRET}",
                                     body=f"The {SECRET} figure needs a source", actor_name="Alpha lead")
        # A230: a page post read from the posting service in the planned week, and one scheduled in Zernio
        item.origin = "service"
        item.published_at = dt.datetime.combine(world.week + dt.timedelta(days=1), dt.time(9), tzinfo=dt.UTC)
        external = models.ExternalPost(brand_id=brand, channel="linkedin", service="zernio",
                                       service_post_id="zx-alpha-1", text=f"The {SECRET} webinar is on Friday",
                                       scheduled_for=dt.datetime.combine(world.week + dt.timedelta(days=4),
                                                                         dt.time(11), tzinfo=dt.UTC))
        # A232, A234: alpha's own Figma token and a file read with it
        token = models.ToolConnection(tool="figma", token_enc=f"enc-{SECRET}", token_hint="wxyz",
                                      created_by=ctx.actor.sub)
        figma = models.FigmaFile(brand_id=brand, file_key="AlphaFile01", name=f"Alpha {SECRET} posts",
                                 url="https://www.figma.com/design/AlphaFile01", page_id="2:0",
                                 pages=[{"id": "2:0", "name": "Social"}],
                                 frames=[{"id": "2:1", "name": f"{SECRET} frame", "width": 1080, "height": 1350}])
        session.add_all([candidate, note, notice, external, token, figma])
        session.flush()
        world.candidate, world.note, world.notification = candidate.id, note.id, notice.id
        world.figma_file = figma.id
    world.jobs = [row.id for row in _rows(ctx, models.Job)]


PHASE2_MODELS = (models.CalendarTheme, models.CadenceRule, models.CalendarSlot, models.Idea, models.WeeklyBatch,
                 models.WeeklyBatchItem, models.ReviewComment, models.Notification, models.Property,
                 models.PropertyItem, models.RepurposeCandidate, models.BrandMemory, models.ExternalPost,
                 models.ToolConnection, models.FigmaFile)


def snapshot(client: TestClient, world: World) -> dict[str, Any]:
    """Everything alpha can see of its own world, plus the bytes of every file."""
    def get(path: str) -> Any:
        response = client.get(path)
        assert response.status_code == 200, f"{path}: {response.text}"
        return response.json()["data"] if response.headers["content-type"].startswith("application/json") \
            else hashlib.sha256(response.content).hexdigest()

    brand, post = f"/api/brands/{world.brand}", f"/api/posts/{world.post}"
    paths = ["/api/brands", brand, f"{brand}/versions", f"{brand}/versions/{world.version}", f"{brand}/sources",
             f"{brand}/fonts", f"{brand}/proposals/latest", f"{brand}/proposals/{world.proposal}",
             "/api/posts", post, f"{post}/revisions", f"{post}/revisions/1", f"{post}/pack", f"{post}/pack.zip",
             "/api/usage", *(f"/api/jobs/{job_id}" for job_id in world.jobs)]
    assert world.week is not None
    week, end = world.week.isoformat(), (world.week + dt.timedelta(days=6)).isoformat()
    on, item = f"brand_id={world.brand}", f"/api/properties/{world.property}/items/{world.item}"
    paths += ["/api/calendar/settings", f"/api/calendar/themes?{on}", f"/api/calendar/cadence?{on}",
              f"/api/calendar/slots?{on}&from={week}&to={end}", f"/api/calendar/entries?{on}&from={week}&to={end}",
              f"/api/ideas?{on}", f"/api/ideas/{world.idea}",
              f"/api/weekly-batches?{on}", f"/api/weekly-batches/{world.batch}", "/api/review/queue",
              f"/api/review/posts/{world.post}/comments", "/api/notifications", "/api/notifications/unread-count",
              f"/api/properties?{on}", f"/api/properties/{world.property}", f"/api/properties/{world.property}/items",
              item, f"{item}/candidates", f"/api/properties/coverage?{on}", f"{brand}/memory",
              f"/api/figma/posts?{on}"]
    seen = {path: get(path) for path in paths}
    seen["files"] = {file_id: get(f"/api/files/{file_id}") for file_id in world.files}
    seen["rows"] = {model.__tablename__: len(_rows(world.ctx, model))
                    for model in (models.Brand, models.BrandVersion, models.BrandSource, models.BrandFont,
                                  models.BrandLogo, models.BrandProposal, models.Post, models.PostCaption,
                                  models.Asset, models.Job, models.AssetFile, models.Reference, *PHASE2_MODELS)}
    return seen


# --- what beta tries -------------------------------------------------------------------------------------------

@dataclass
class Probe:
    path: str
    expect: str = "gone"             # "gone" = 404 not_found; "ok" = 2xx; "invalid" = 422; "conflict" = 409
    json: Any = None
    files: Any = None
    data: Any = None
    headers: dict[str, str] | None = None
    check: Callable[[Any], None] | None = None      # extra assertions on the parsed body


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "#ffffff").save(out, format="PNG")
    return out.getvalue()


def _font_file() -> tuple[str, bytes, str]:
    family = bundled_catalog()[0]
    return ("font.ttf", family.path(family.files[0]).read_bytes(), "font/ttf")


def _only(ids: set[str]) -> Callable[[Any], None]:
    def check(body: Any) -> None:
        listed = {item["id"] for item in body["data"]["items"]}
        assert listed <= ids and body["data"]["total"] == len(listed), body
    return check


def figma_not_connected(body: Any) -> None:
    assert (body["data"]["state"], body["data"]["token_hint"]) == ("not_connected", ""), body


def _empty(body: Any) -> None:
    assert body["data"]["items"] == [] and body["data"]["total"] == 0, body


def probes(a: World, b: World) -> dict[tuple[str, str], list[Probe]]:
    """For every operation: beta's calls with alpha's ids (and alpha's ids under beta's own brand)."""
    A, B = f"/api/brands/{a.brand}", f"/api/brands/{b.brand}"
    P, S = f"/api/posts/{a.post}", f"/api/posts/{a.post}/assets/{a.asset}"
    version_body = {"profile": b.profile, "design_system": b.design, "note": "Taken over"}
    preview = {"visual_type": "quote", "mode": "dark", "size_key": "linkedin_portrait"}
    paste = {"kind": "paste", "title": "Planted", "text": "Planted by another tenant."}
    md = {"file": ("notes.md", b"# Planted\n\nBy another tenant.", "text/markdown")}
    svg = {"file": ("logo.svg", demo.LOGOS["light"].read_bytes(), "image/svg+xml")}
    post_body = {"topic": "A topic from another tenant", "channels": ["linkedin"], "format": "image"}

    def session_is_beta(body: Any) -> None:
        assert body["data"]["tenant"] == "beta" and body["data"]["user"]["sub"] == b.ctx.actor.sub

    def usage_is_beta_only(body: Any) -> None:       # beta ran one extraction; alpha's two jobs are not counted
        assert body["data"]["jobs"] == 1, body

    def starter_only(body: Any) -> None:
        assert set(body["data"]) == {"design_system"}
        assert body["data"]["design_system"] == starter_design_system().model_dump(mode="json")

    def bundled_only(body: Any) -> None:
        assert body["data"]["total"] == len(bundled_catalog()) and all("key" in item for item in body["data"]["items"])

    return {
        ("GET", "/api/session"): [Probe("/api/session", "ok", check=session_is_beta)],
        ("GET", "/api/jobs/{job_id}"): [Probe(f"/api/jobs/{job_id}") for job_id in a.jobs],
        ("POST", "/api/jobs/{job_id}/cancel"): [Probe(f"/api/jobs/{job_id}/cancel") for job_id in a.jobs],
        ("GET", "/api/files/{file_id}"): [
            *(Probe(f"/api/files/{file_id}") for file_id in a.files),
            *(Probe(f"/api/files/{file_id}?download=1") for file_id in a.files[:3]),
            Probe(f"/api/files/{a.files[0]}", headers={"Range": "bytes=0-99"}),
            Probe(f"/api/files/{a.files[0]}", headers={"If-None-Match": '"0"'}),
        ],
        ("GET", "/api/usage"): [Probe("/api/usage", "ok", check=usage_is_beta_only)],
        ("GET", "/api/brands"): [Probe("/api/brands", "ok", check=_only({b.brand})),
                                 Probe("/api/brands?limit=50&offset=0", "ok", check=_only({b.brand}))],
        # the same name as alpha's brand is free in beta's tenant: no conflict that would reveal it exists
        ("POST", "/api/brands"): [Probe("/api/brands", "ok", json={"name": ALPHA_BRAND})],
        ("GET", "/api/brands/{brand_id}"): [Probe(A)],
        ("PATCH", "/api/brands/{brand_id}"): [Probe(A, json={"name": "Taken over"})],
        ("DELETE", "/api/brands/{brand_id}"): [Probe(A)],
        ("GET", "/api/brands/{brand_id}/versions"): [Probe(f"{A}/versions")],
        ("POST", "/api/brands/{brand_id}/versions"): [
            Probe(f"{A}/versions", json=version_body),
            Probe(f"{B}/versions", json={**version_body, "proposal_id": a.proposal})],
        ("GET", "/api/brands/{brand_id}/versions/{version_id}"): [Probe(f"{A}/versions/{a.version}"),
                                                                  Probe(f"{B}/versions/{a.version}")],
        ("POST", "/api/brands/{brand_id}/versions/{version_id}/restore"): [
            Probe(f"{A}/versions/{a.version}/restore"), Probe(f"{B}/versions/{a.version}/restore")],
        ("POST", "/api/design-system/validate"): [
            Probe("/api/design-system/validate", json={"brand_id": a.brand, "design_system": b.design})],
        ("POST", "/api/brands/{brand_id}/preview"): [Probe(f"{A}/preview", json=preview)],
        ("GET", "/api/brands/{brand_id}/knowledge/search"): [
            Probe(f"{A}/knowledge/search?q={SECRET}"),
            Probe(f"{B}/knowledge/search?q={SECRET}+pricing+tier", "ok", check=_empty)],
        ("GET", "/api/brands/{brand_id}/sources"): [Probe(f"{A}/sources"),
                                                    Probe(f"{B}/sources", "ok", check=_only({b.source}))],
        ("POST", "/api/brands/{brand_id}/sources"): [Probe(f"{A}/sources", json=paste)],
        ("POST", "/api/brands/{brand_id}/sources/upload"): [Probe(f"{A}/sources/upload", files=md)],
        ("POST", "/api/brands/{brand_id}/sources/{source_id}/refresh"): [
            Probe(f"{A}/sources/{a.source}/refresh"), Probe(f"{B}/sources/{a.source}/refresh")],
        ("DELETE", "/api/brands/{brand_id}/sources/{source_id}"): [
            Probe(f"{A}/sources/{a.source}"), Probe(f"{B}/sources/{a.source}")],
        ("GET", "/api/fonts/bundled"): [Probe("/api/fonts/bundled", "ok", check=bundled_only)],   # not tenant data
        ("GET", "/api/design-system/starter"): [                                       # not tenant data either
            Probe("/api/design-system/starter", "ok", check=starter_only)],
        ("GET", "/api/brands/{brand_id}/fonts"): [Probe(f"{A}/fonts")],
        ("POST", "/api/brands/{brand_id}/fonts/bundled"): [
            Probe(f"{A}/fonts/bundled", json={"key": bundled_catalog()[0].key})],
        ("POST", "/api/brands/{brand_id}/fonts/upload"): [Probe(f"{A}/fonts/upload", files={"file": _font_file()})],
        ("DELETE", "/api/brands/{brand_id}/fonts/{font_id}"): [Probe(f"{A}/fonts/{a.font}"),
                                                               Probe(f"{B}/fonts/{a.font}")],
        ("PUT", "/api/brands/{brand_id}/logos/{ground}"): [Probe(f"{A}/logos/light", files=svg),
                                                           Probe(f"{A}/logos/dark", files=svg)],
        ("DELETE", "/api/brands/{brand_id}/logos/{ground}"): [Probe(f"{A}/logos/light"), Probe(f"{A}/logos/dark")],
        ("POST", "/api/brands/{brand_id}/extract"): [
            Probe(f"{A}/extract", json={}),
            Probe(f"{B}/extract", json={"source_ids": [a.source]})],
        ("GET", "/api/brands/{brand_id}/proposals/latest"): [Probe(f"{A}/proposals/latest")],
        ("GET", "/api/brands/{brand_id}/proposals/{proposal_id}"): [Probe(f"{A}/proposals/{a.proposal}"),
                                                                    Probe(f"{B}/proposals/{a.proposal}")],
        ("POST", "/api/brands/{brand_id}/proposals/{proposal_id}/discard"): [
            Probe(f"{A}/proposals/{a.proposal}/discard"), Probe(f"{B}/proposals/{a.proposal}/discard")],
        ("POST", "/api/posts"): [
            Probe("/api/posts", json={**post_body, "brand_id": a.brand}),
            # alpha's reference under beta's own brand: it "does not exist", and no job starts
            Probe("/api/posts", "invalid",
                  json={**post_body, "brand_id": b.brand, "direction": {"reference_ids": [a.reference]}})],
        ("GET", "/api/posts"): [
            Probe("/api/posts", "ok", check=_empty),
            Probe(f"/api/posts?brand_id={a.brand}", "ok", check=_empty),
            Probe(f"/api/posts?q={SECRET}", "ok", check=_empty),
            Probe("/api/posts?status=approved&channel=linkedin&format=image", "ok", check=_empty)],
        ("GET", "/api/posts/{post_id}"): [Probe(P)],
        ("PATCH", "/api/posts/{post_id}"): [Probe(P, json={"title": "Taken over"})],
        ("DELETE", "/api/posts/{post_id}"): [Probe(P)],
        ("PUT", "/api/posts/{post_id}/captions/{channel}"): [Probe(f"{P}/captions/linkedin", json={"text": "Mine"}),
                                                             Probe(f"{P}/captions/x", json={"text": "Mine"})],
        ("POST", "/api/posts/{post_id}/assets/{asset_id}/check"): [Probe(f"{S}/check", json={"spec": a.spec})],
        ("PUT", "/api/posts/{post_id}/assets/{asset_id}/spec"): [Probe(f"{S}/spec", json={"mode": "light"})],
        ("POST", "/api/posts/{post_id}/assets/{asset_id}/select"): [Probe(f"{S}/select")],
        # Phase 3 (P3-B): creative video
        ("POST", "/api/posts/{post_id}/video"): [Probe(f"{P}/video")],
        ("POST", "/api/posts/{post_id}/animation/variants"): [Probe(f"{P}/animation/variants")],
        ("POST", "/api/posts/{post_id}/assets/{asset_id}/video/preview"): [Probe(f"{S}/video/preview", json={})],
        ("POST", "/api/posts/{post_id}/assets/{asset_id}/video/variants"): [Probe(f"{S}/video/variants", json={})],
        ("PUT", "/api/posts/{post_id}/assets/{asset_id}/video/export-sizes"): [
            Probe(f"{S}/video/export-sizes", json={"size_keys": ["linkedin_square"]})],
        ("POST", "/api/posts/{post_id}/refine"): [Probe(f"{P}/refine", json={"target": "captions",
                                                                               "instruction": "shorter",
                                                                               "quick": "shorter"})],
        ("POST", "/api/posts/{post_id}/regenerate"): [Probe(f"{P}/regenerate", json={"direction": {"angle": "Mine"}})],
        ("POST", "/api/posts/{post_id}/status"): [Probe(f"{P}/status", json={"status": "draft"})],
        ("GET", "/api/posts/{post_id}/revisions"): [Probe(f"{P}/revisions")],
        ("GET", "/api/posts/{post_id}/revisions/{number}"): [Probe(f"{P}/revisions/1")],
        ("POST", "/api/posts/{post_id}/revisions/{number}/restore"): [Probe(f"{P}/revisions/1/restore")],
        ("GET", "/api/posts/{post_id}/pack"): [Probe(f"{P}/pack")],
        ("GET", "/api/posts/{post_id}/pack.zip"): [Probe(f"{P}/pack.zip"), Probe(f"{P}/pack.zip?channel=linkedin")],
        ("POST", "/api/references"): [
            Probe("/api/references", json={"brand_id": a.brand, "kind": "text", "title": "Planted", "text": "Planted"}),
            Probe("/api/references", json={"brand_id": a.brand, "kind": "url", "url": "https://example.com/a"})],
        ("POST", "/api/references/upload"): [
            Probe("/api/references/upload", data={"brand_id": a.brand},
                  files={"file": ("planted.txt", b"Planted", "text/plain")}),
            Probe("/api/references/upload", data={"brand_id": a.brand}, files={"file": ("planted.png", _png(),
                                                                                         "image/png")})],
        **phase2_probes(a, b),
        **phase4_probes(a, b),
    }


def _not_alpha_service(body: Any) -> None:
    assert body["data"]["source"] == "none" and body["data"]["key_hint"] == "", body


def _no_post(body: Any, post_id: str) -> None:
    assert all(item["post_id"] != post_id for item in body["data"]), body


def phase4_probes(a: World, b: World) -> dict[tuple[str, str], list[Probe]]:
    """Publishing and performance. Alpha gets one publication (published, with a link and numbers) stored
    directly, so beta can aim at a real id and a real live link."""
    from content0.db.models import MetricSnapshot, Publication

    link = "https://alpha.example/post/1"
    with tenant_session(a.ctx) as session:
        row = Publication(post_id=a.post, channel="linkedin", status="published", url=link,
                          idempotency_key="planted:1", published_by="alpha")
        session.add(row)
        session.flush()
        publication = row.id
        session.add(MetricSnapshot(publication_id=publication, post_id=a.post, channel="linkedin", impressions=7))
    P, A = f"/api/posts/{a.post}", f"/api/brands/{a.brand}"

    def no_alpha(body: Any) -> None:
        assert all(item["post_id"] != a.post for item in body["data"]["items"]), body

    def nothing_imported(body: Any) -> None:
        assert body["data"]["imported"] == 0, body

    def nothing_published(body: Any) -> None:
        assert body["data"]["published"] == 0 and body["data"]["totals"] == [], body

    return {
        ("GET", "/api/posts/{post_id}/publishing"): [Probe(f"{P}/publishing")],
        ("PUT", "/api/posts/{post_id}/schedule"): [Probe(f"{P}/schedule", json={"at": "2030-01-01T09:00:00Z"})],
        ("DELETE", "/api/posts/{post_id}/schedule"): [Probe(f"{P}/schedule")],
        ("POST", "/api/posts/{post_id}/publications/{channel}/published"): [
            Probe(f"{P}/publications/linkedin/published", json={"url": "https://beta.example/x"})],
        ("DELETE", "/api/posts/{post_id}/publications/{channel}/published"): [
            Probe(f"{P}/publications/linkedin/published")],
        ("POST", "/api/posts/{post_id}/publications/{channel}/publish"): [
            Probe(f"{P}/publications/linkedin/publish")],                 # the post is looked up first: not found
        ("POST", "/api/publications/{publication_id}/retry"): [Probe(f"/api/publications/{publication}/retry")],
        ("POST", "/api/publications/{publication_id}/by-hand"): [Probe(f"/api/publications/{publication}/by-hand")],
        ("GET", "/api/publishing/due"): [Probe("/api/publishing/due", "ok", check=no_alpha)],
        # SMA-253 (A222-A229): the posting service
        ("GET", "/api/calendar/lineup"): [Probe(f"/api/calendar/lineup?brand_id={a.brand}")],
        ("POST", "/api/posts/{post_id}/approve-and-schedule"): [
            Probe(f"{P}/approve-and-schedule", json={"at": "2099-01-05T09:00:00Z"})],
        ("POST", "/api/posts/{post_id}/publications/{channel}/deleted"): [Probe(f"{P}/publications/linkedin/deleted")],
        ("POST", "/api/posts/{post_id}/publications/{channel}/removed"): [Probe(f"{P}/publications/linkedin/removed")],
        # A232, A234, A235: alpha's Figma token is never beta's, and alpha's file is not found
        ("GET", "/api/figma/connection"): [Probe("/api/figma/connection", "ok", check=figma_not_connected)],
        ("PUT", "/api/figma/connection"): [Probe("/api/figma/connection", "invalid", json={"token": ""})],
        ("DELETE", "/api/figma/connection"): [Probe("/api/figma/connection", "ok", check=figma_not_connected)],
        ("GET", "/api/figma/posts"): [Probe(f"/api/figma/posts?brand_id={a.brand}")],
        ("POST", "/api/figma/files"): [Probe("/api/figma/files", json={
            "brand_id": a.brand, "url": "https://www.figma.com/design/BetaFile0001/Posts"})],
        ("POST", "/api/figma/files/{file_id}/read"): [Probe(f"/api/figma/files/{a.figma_file}/read", json={})],
        ("DELETE", "/api/figma/files/{file_id}"): [Probe(f"/api/figma/files/{a.figma_file}")],
        ("POST", "/api/figma/import"): [Probe("/api/figma/import", json={"file_id": a.figma_file, "posts": [
            {"node_ids": ["2:1"], "title": "", "caption": "", "channels": ["linkedin"]}]})],
        ("POST", "/api/posts/{post_id}/figma-refresh"): [Probe(f"{P}/figma-refresh")],
        ("GET", "/api/posting-service"): [Probe(f"/api/posting-service?brand_id={a.brand}", "ok",
                                                check=lambda body: _not_alpha_service(body))],
        ("PUT", "/api/posting-service"): [Probe("/api/posting-service",
                                                json={"api_key": "zk_beta_key_0000", "brand_id": a.brand})],
        ("DELETE", "/api/posting-service"): [Probe(f"/api/posting-service?brand_id={a.brand}")],
        ("GET", "/api/brands/{brand_id}/posting"): [Probe(f"{A}/posting")],
        ("POST", "/api/posting-service/connect-link"): [
            Probe("/api/posting-service/connect-link", json={"brand_id": a.brand, "channel": "linkedin"})],
        ("PUT", "/api/brands/{brand_id}/channel-accounts/{channel}/service-account"): [
            Probe(f"{A}/channel-accounts/linkedin/service-account", json={"account_id": None})],
        ("GET", "/api/publishing/upcoming"): [Probe("/api/publishing/upcoming", "ok",
                                                    check=lambda body: _no_post(body, a.post))],
        ("POST", "/api/properties/{property_id}/read-service"): [Probe(f"/api/properties/{a.property}/read-service")],
        ("GET", "/api/brands/{brand_id}/channel-accounts"): [Probe(f"{A}/channel-accounts")],
        ("PUT", "/api/brands/{brand_id}/channel-accounts/{channel}"): [
            Probe(f"{A}/channel-accounts/x", json={"mode": "publisher"})],
        ("GET", "/api/posts/{post_id}/metrics"): [Probe(f"{P}/metrics")],
        ("POST", "/api/posts/{post_id}/metrics"): [Probe(f"{P}/metrics", json={"channel": "linkedin",
                                                                              "impressions": 1})],
        ("POST", "/api/performance/import"): [
            Probe("/api/performance/import", "ok", json={"text": f"url,impressions\n{link},99\n"},
                  check=nothing_imported),
            Probe("/api/performance/import", "ok", json={"text": f"post_id,channel,impressions\n{a.post},linkedin,9\n"},
                  check=nothing_imported)],
        ("GET", "/api/performance"): [Probe("/api/performance", "ok", check=nothing_published),
                                      Probe(f"/api/performance?brand_id={a.brand}")],
        ("POST", "/api/performance/refresh"): [Probe("/api/performance/refresh", "conflict")],
        # P4-U: an upload into alpha's brand or onto alpha's post
        ("POST", "/api/posts/upload"): [
            Probe("/api/posts/upload", data={"brand_id": a.brand, "caption": "Planted", "channels": "x"},
                  files={"files": ("planted.png", _png_big(), "image/png")})],
        ("POST", "/api/posts/{post_id}/upload"): [
            Probe(f"{P}/upload", files={"files": ("planted.png", _png_big(), "image/png")})],
    }


def _png_big() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1080, 1080), "#ffffff").save(out, format="PNG")
    return out.getvalue()


def phase2_probes(a: World, b: World) -> dict[tuple[str, str], list[Probe]]:
    """The calendar, backlog, weekly batches, review, notifications, properties and memory routes."""
    assert a.week is not None
    week, end = a.week.isoformat(), (a.week + dt.timedelta(days=6)).isoformat()
    on_a, on_b = f"brand_id={a.brand}", f"brand_id={b.brand}"
    PP, IT = f"/api/properties/{a.property}", f"/api/properties/{a.property}/items/{a.item}"
    C = f"{IT}/candidates/{a.candidate}"
    A, B = f"/api/brands/{a.brand}", f"/api/brands/{b.brand}"
    theme = {"name": "Planted", "starts_on": week, "ends_on": end}
    rule = {"channel": "x", "weekday": 2, "time": "08:00"}
    slot = {"date": week, "time": "08:00", "channel": "x"}

    def beta_zone(body: Any) -> None:
        assert body["data"]["timezone"] == "Asia/Tokyo", body

    def slots_beta_only(body: Any) -> None:
        assert body["data"]["items"] == [] and body["data"]["total"] == 0, body

    def entries_beta_only(body: Any) -> None:
        slots_beta_only(body)
        assert body["data"]["published"] == [] and body["data"]["scheduled_external"] == [], body

    def not_alphas_zone(body: Any) -> None:
        assert body["data"]["timezone"] != "Europe/Berlin", body

    def nothing_unread(body: Any) -> None:
        assert body["data"]["unread"] == 0, body

    def none_marked(body: Any) -> None:
        assert body["data"]["marked"] == 0, body

    def none_approved(body: Any) -> None:
        assert body["data"]["approved"] == [] and [s["post_id"] for s in body["data"]["skipped"]] == [a.post], body

    return {
        ("GET", "/api/calendar/settings"): [Probe("/api/calendar/settings", "ok", check=not_alphas_zone)],
        # beta sets its own zone; alpha's stays Europe/Berlin (the snapshot)
        ("PUT", "/api/calendar/settings"): [Probe("/api/calendar/settings", "ok", json={"timezone": "Asia/Tokyo"},
                                                  check=beta_zone)],
        ("GET", "/api/calendar/themes"): [Probe(f"/api/calendar/themes?{on_a}"),
                                          Probe(f"/api/calendar/themes?{on_b}", "ok", check=_only({b.theme}))],
        ("POST", "/api/calendar/themes"): [Probe("/api/calendar/themes", json={**theme, "brand_id": a.brand})],
        ("PATCH", "/api/calendar/themes/{theme_id}"): [Probe(f"/api/calendar/themes/{a.theme}",
                                                             json={"name": "Taken over"})],
        ("DELETE", "/api/calendar/themes/{theme_id}"): [Probe(f"/api/calendar/themes/{a.theme}")],
        ("GET", "/api/calendar/cadence"): [Probe(f"/api/calendar/cadence?{on_a}"),
                                           Probe(f"/api/calendar/cadence?{on_b}", "ok", check=_empty)],
        ("POST", "/api/calendar/cadence"): [Probe("/api/calendar/cadence", json={**rule, "brand_id": a.brand})],
        ("PATCH", "/api/calendar/cadence/{rule_id}"): [Probe(f"/api/calendar/cadence/{a.rule}",
                                                             json={"active": False})],
        ("DELETE", "/api/calendar/cadence/{rule_id}"): [Probe(f"/api/calendar/cadence/{a.rule}")],
        ("GET", "/api/calendar/slots"): [
            Probe(f"/api/calendar/slots?{on_a}&from={week}&to={end}"),
            Probe(f"/api/calendar/slots?{on_b}&from={week}&to={end}", "ok", check=slots_beta_only)],
        ("GET", "/api/calendar/entries"): [
            Probe(f"/api/calendar/entries?{on_a}&from={week}&to={end}"),
            Probe(f"/api/calendar/entries?{on_b}&from={week}&to={end}", "ok", check=entries_beta_only)],
        ("POST", "/api/calendar/slots"): [
            Probe("/api/calendar/slots", json={**slot, "brand_id": a.brand}),
            # alpha's idea on beta's own slot: it "does not exist"
            Probe("/api/calendar/slots", json={**slot, "brand_id": b.brand, "idea_id": a.idea})],
        ("PATCH", "/api/calendar/slots/{slot_id}"): [Probe(f"/api/calendar/slots/{a.slot}",
                                                           json={"topic": "Taken over"})],
        ("DELETE", "/api/calendar/slots/{slot_id}"): [Probe(f"/api/calendar/slots/{a.slot}")],
        ("GET", "/api/ideas"): [Probe(f"/api/ideas?{on_a}"),
                                Probe(f"/api/ideas?{on_b}", "ok", check=_only({b.idea})),
                                Probe(f"/api/ideas?{on_b}&q={SECRET}", "ok", check=_empty),
                                Probe(f"/api/ideas?{on_b}&pinned=true", "ok", check=_empty)],
        ("POST", "/api/ideas"): [Probe("/api/ideas", json={"brand_id": a.brand, "text": "Planted idea"})],
        ("GET", "/api/ideas/{idea_id}"): [Probe(f"/api/ideas/{a.idea}")],
        ("PATCH", "/api/ideas/{idea_id}"): [Probe(f"/api/ideas/{a.idea}", json={"pinned": False})],
        ("DELETE", "/api/ideas/{idea_id}"): [Probe(f"/api/ideas/{a.idea}")],
        ("POST", "/api/weekly-batches"): [Probe("/api/weekly-batches", json={"brand_id": a.brand})],
        ("GET", "/api/weekly-batches"): [Probe(f"/api/weekly-batches?{on_a}"),
                                         Probe(f"/api/weekly-batches?{on_b}", "ok", check=_empty)],
        ("GET", "/api/weekly-batches/{batch_id}"): [Probe(f"/api/weekly-batches/{a.batch}")],
        ("POST", "/api/weekly-batches/{batch_id}/items/{item_id}/curate"): [
            Probe(f"/api/weekly-batches/{a.batch}/items/{a.batch_item}/curate", json={"action": "skip"}),
            Probe(f"/api/weekly-batches/{a.batch}/items/{a.batch_item}/curate",
                  json={"action": "idea", "idea_id": a.idea})],
        ("POST", "/api/weekly-batches/{batch_id}/produce"): [Probe(f"/api/weekly-batches/{a.batch}/produce",
                                                                   json={})],
        ("GET", "/api/review/queue"): [Probe("/api/review/queue", "ok", check=_empty),
                                       Probe("/api/review/queue?status=changes_requested", "ok", check=_empty),
                                       Probe(f"/api/review/queue?{on_a}")],   # another tenant's brand: 404
        ("GET", "/api/review/posts/{post_id}/comments"): [Probe(f"/api/review/posts/{a.post}/comments")],
        ("POST", "/api/review/posts/{post_id}/comments"): [
            Probe(f"/api/review/posts/{a.post}/comments", json={"body": "Planted"}),
            Probe(f"/api/review/posts/{a.post}/comments", json={"body": "Planted reply", "parent_id": a.comment})],
        ("POST", "/api/review/comments/{comment_id}/resolve"): [Probe(f"/api/review/comments/{a.comment}/resolve",
                                                                      json={"resolved": True})],
        ("POST", "/api/review/posts/{post_id}/request-changes"): [
            Probe(f"/api/review/posts/{a.post}/request-changes", json={"comment": "Change it all"})],
        ("POST", "/api/review/bulk-approve"): [Probe("/api/review/bulk-approve", "ok", json={"post_ids": [a.post]},
                                                     check=none_approved)],
        ("GET", "/api/notifications"): [Probe("/api/notifications", "ok", check=_empty),
                                        Probe("/api/notifications?unread=true", "ok", check=_empty)],
        ("GET", "/api/notifications/unread-count"): [Probe("/api/notifications/unread-count", "ok",
                                                           check=nothing_unread)],
        ("POST", "/api/notifications/read"): [
            Probe("/api/notifications/read", "ok", json={"ids": [a.notification]}, check=none_marked),
            Probe("/api/notifications/read", "ok", json={"all": True}, check=none_marked)],
        ("GET", "/api/properties/coverage"): [Probe(f"/api/properties/coverage?{on_a}")],
        ("POST", "/api/properties/gaps"): [Probe("/api/properties/gaps", json={"brand_id": a.brand})],
        ("GET", "/api/properties"): [Probe(f"/api/properties?{on_a}"),
                                     Probe(f"/api/properties?{on_b}", "ok", check=_empty)],
        ("POST", "/api/properties"): [Probe("/api/properties", json={"brand_id": a.brand, "kind": "x",
                                                                     "url": "https://x.com/planted"})],
        ("GET", "/api/properties/{property_id}"): [Probe(PP)],
        ("PATCH", "/api/properties/{property_id}"): [Probe(PP, json={"name": "Taken over"})],
        ("DELETE", "/api/properties/{property_id}"): [Probe(PP)],
        ("POST", "/api/properties/{property_id}/read"): [Probe(f"{PP}/read")],
        ("POST", "/api/properties/{property_id}/links"): [Probe(f"{PP}/links",
                                                                json={"urls": ["https://example.com/a"]})],
        ("POST", "/api/properties/{property_id}/read-linkedin"): [Probe(f"{PP}/read-linkedin")],
        # P4-X: an export aimed at alpha's property, or at alpha's brand for a new one
        ("POST", "/api/properties/linkedin-export"): [
            Probe("/api/properties/linkedin-export", data={"property_id": a.property},
                  files={"file": ("x.csv", b"Post link,Impressions\nhttps://l.example/p/1,5\n", "text/csv")}),
            Probe("/api/properties/linkedin-export", data={"brand_id": a.brand},
                  files={"file": ("x.csv", b"Post link,Impressions\nhttps://l.example/p/1,5\n", "text/csv")})],
        ("POST", "/api/properties/{property_id}/history"): [Probe(f"{PP}/history",
                                                                  json={"format": "paste", "text": "Planted"})],
        ("GET", "/api/properties/{property_id}/items"): [Probe(f"{PP}/items"), Probe(f"{PP}/items?q={SECRET}")],
        ("GET", "/api/properties/{property_id}/items/{item_id}"): [Probe(IT)],
        ("PATCH", "/api/properties/{property_id}/items/{item_id}"): [
            Probe(IT, json={"published_at": "2026-12-01T10:00:00Z"})],
        ("DELETE", "/api/properties/{property_id}/items/{item_id}"): [Probe(IT)],
        ("POST", "/api/properties/{property_id}/items/{item_id}/repurpose"): [Probe(f"{IT}/repurpose", json={})],
        ("GET", "/api/properties/{property_id}/items/{item_id}/candidates"): [Probe(f"{IT}/candidates")],
        ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick"): [
            Probe(f"{C}/pick", json={"to": "idea"}),
            Probe(f"{C}/pick", json={"to": "post", "channels": ["linkedin"]})],
        ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss"): [
            Probe(f"{C}/dismiss")],
        ("GET", "/api/brands/{brand_id}/memory"): [Probe(f"{A}/memory"), Probe(f"{B}/memory", "ok", check=_empty)],
        ("PATCH", "/api/brands/{brand_id}/memory/{note_id}"): [
            Probe(f"{A}/memory/{a.note}", json={"enabled": False}),
            Probe(f"{B}/memory/{a.note}", json={"text": "Taken over"})],
        ("DELETE", "/api/brands/{brand_id}/memory/{note_id}"): [Probe(f"{A}/memory/{a.note}"),
                                                                Probe(f"{B}/memory/{a.note}")],
        ("POST", "/api/brands/{brand_id}/memory/learn"): [Probe(f"{A}/memory/learn")],
    }


EXPECTED_STATUS = {"gone": {404}, "ok": {200, 201, 202}, "invalid": {422}, "conflict": {409}}


def test_beta_cannot_reach_anything_of_alpha_on_any_route(
        app: Any, alpha: TenantContext, beta: TenantContext,
        client_as: Callable[[TenantContext], TestClient]) -> None:
    wiring = install_deps()
    reset_deps(wiring)
    llm: FakeLLM = wiring.llm  # type: ignore[assignment]

    a = build_world(client_as(alpha), llm, alpha, ALPHA_BRAND, with_post=True)
    b = build_world(client_as(beta), llm, beta, "Beta Co", with_post=False)
    assert len(a.files) >= 8 and len(a.jobs) == 2 and a.reference and a.post and a.asset
    build_phase2(client_as(alpha), llm, a)
    assert len(a.jobs) == 3 and a.batch and a.candidate and a.note and a.notification and a.comment
    beta_client = client_as(beta)
    b.theme = _data(beta_client.post("/api/calendar/themes", json={
        "brand_id": b.brand, "name": "Beta season", "starts_on": "2027-01-01", "ends_on": "2027-01-31"}), 201)["id"]
    b.idea = _data(beta_client.post("/api/ideas", json={"brand_id": b.brand, "text": "A beta idea"}), 201)["id"]
    assert not set(a.ids()) & set(b.ids())
    before = snapshot(client_as(alpha), a)
    beta_models = (models.Post, models.Reference, models.BrandSource, models.Job, models.BrandProposal,
                   models.BrandVersion, models.AssetFile, *PHASE2_MODELS)
    beta_rows_before = {model.__tablename__: len(_rows(beta, model)) for model in beta_models}
    calls_before = len(llm.calls)

    table = probes(a, b)
    mounted = api_operations(app)
    assert len(mounted) >= 100
    assert mounted - set(table) == set(), f"mounted routes with no isolation probe: {sorted(mounted - set(table))}"
    assert set(table) - mounted == set(), f"probes for routes that are not mounted: {sorted(set(table) - mounted)}"

    client = client_as(beta)
    alpha_marks = [value for value in a.ids() if value] + [SECRET, ALPHA_BRAND.split()[1]]
    tried = 0
    for (method, template), attempts in sorted(table.items()):
        assert attempts, f"{method} {template} has no probe"
        for probe in attempts:
            response = client.request(method, probe.path, json=probe.json, files=probe.files, data=probe.data,
                                      headers=probe.headers)
            where = f"{method} {probe.path} ({template})"
            assert response.status_code in EXPECTED_STATUS[probe.expect], f"{where}: {response.status_code} " \
                                                                         f"{response.text[:300]}"
            tried += 1
            if probe.expect == "gone":
                error = response.json()["error"]
                assert error["code"] == "not_found", f"{where}: {error}"
            if probe.expect == "invalid":
                assert response.json()["error"]["code"] == "validation_error", where
            if probe.check is not None:
                probe.check(response.json())
            # no answer says anything about alpha: no id (beyond the one beta sent), no text, no brand name
            body, sent = response.text.replace(probe.path, ""), json.dumps(probe.json)
            for mark in alpha_marks:
                if mark in sent:
                    continue                                    # an answer may repeat what beta itself sent
                assert mark not in body, f"{where} answered with alpha's \"{mark}\""
            for header, value in response.headers.items():
                assert not any(mark in value for mark in alpha_marks), f"{where}: header {header} leaks"
    assert tried >= 160

    # alpha's world is exactly as it was: same answers, same bytes, same rows
    assert snapshot(client_as(alpha), a) == before
    # and beta gained nothing but the brand it legitimately created (no post, no reference, no job, no file,
    # no theme, idea, slot, batch, comment, notification, property, item, candidate or note)
    assert {model.__tablename__: len(_rows(beta, model)) for model in beta_models} == beta_rows_before
    assert sorted(row.name for row in _rows(beta, models.Brand)) == [ALPHA_BRAND, "Beta Co"]
    assert len(llm.calls) == calls_before                       # nothing of the walk reached the model
    assert SECRET not in "\n".join(call.text for call in llm.calls if call.ctx.tenant == "beta")


def test_the_route_list_sees_every_router_and_ignores_what_is_not_the_api(app: Any) -> None:
    mounted = api_operations(app)
    assert ("GET", "/api/posts/{post_id}/pack.zip") in mounted and ("PUT", "/api/brands/{brand_id}/logos/{ground}") \
        in mounted
    assert not [path for _, path in mounted if not path.startswith("/api/")]
    assert not [operation for operation in mounted if operation[1] in NOT_API]
    documented = {(method.upper(), path) for path, operations in app.openapi()["paths"].items()
                  for method in operations if path.startswith("/api/")}
    assert documented <= mounted
