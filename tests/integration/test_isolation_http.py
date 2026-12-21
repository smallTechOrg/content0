"""Two tenants over HTTP, on every mounted ``/api`` route.

Alpha owns a full world built through the normal path: an imported brand (sources, bundled fonts, logos, an
applied proposal, a saved version), references, an approved image post with its files and pack, and the jobs
that made them. Beta, an admin of another tenant with a ready brand of its own, then calls every route of the
API with alpha's ids. Nothing of alpha may be read, listed, changed, downloaded or zipped, and no answer may
contain an alpha id or alpha's text.

The routes are enumerated from the application itself: a route that is mounted and has no probe here fails
the test, so a new route cannot be forgotten.
"""

from __future__ import annotations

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
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.fakes import replies_brand, replies_production
from tests.fakes.fake_llm import FakeLLM
from tests.fixtures.smalltech import demo
from tests.unit.posts.helpers import install_deps

pytestmark = pytest.mark.browser

SECRET = "zebraquartz"                       # a word only alpha's material contains
ALPHA_BRAND = "Alpha Confidential"
NOT_API = {"/api/openapi.json", "/api/docs", "/api/{path:path}"}

# TEMPORARY (slice P2-0): the Phase 2 routes are mounted with their final paths and roles and answer 501
# `not_built` until their slices land, so they have no isolation probe yet. P2-I replaces this allowance with
# real probes (alpha's calendar, ideas, batches, comments, notifications, properties, items and notes) and
# deletes it. Exactly the new routes: nothing else may hide here.
PHASE2_PENDING_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/api/calendar/settings"), ("PUT", "/api/calendar/settings"),
    ("GET", "/api/calendar/themes"), ("POST", "/api/calendar/themes"),
    ("PATCH", "/api/calendar/themes/{theme_id}"), ("DELETE", "/api/calendar/themes/{theme_id}"),
    ("GET", "/api/calendar/cadence"), ("POST", "/api/calendar/cadence"),
    ("PATCH", "/api/calendar/cadence/{rule_id}"), ("DELETE", "/api/calendar/cadence/{rule_id}"),
    ("GET", "/api/calendar/slots"), ("POST", "/api/calendar/slots"),
    ("PATCH", "/api/calendar/slots/{slot_id}"), ("DELETE", "/api/calendar/slots/{slot_id}"),
    ("GET", "/api/ideas"), ("POST", "/api/ideas"), ("GET", "/api/ideas/{idea_id}"),
    ("PATCH", "/api/ideas/{idea_id}"), ("DELETE", "/api/ideas/{idea_id}"),
    ("POST", "/api/weekly-batches"), ("GET", "/api/weekly-batches"), ("GET", "/api/weekly-batches/{batch_id}"),
    ("POST", "/api/weekly-batches/{batch_id}/items/{item_id}/curate"),
    ("POST", "/api/weekly-batches/{batch_id}/produce"),
    ("GET", "/api/review/queue"), ("GET", "/api/review/posts/{post_id}/comments"),
    ("POST", "/api/review/posts/{post_id}/comments"), ("POST", "/api/review/comments/{comment_id}/resolve"),
    ("POST", "/api/review/posts/{post_id}/request-changes"), ("POST", "/api/review/bulk-approve"),
    ("GET", "/api/notifications"), ("GET", "/api/notifications/unread-count"), ("POST", "/api/notifications/read"),
    ("GET", "/api/properties/coverage"), ("POST", "/api/properties/gaps"),
    ("GET", "/api/properties"), ("POST", "/api/properties"), ("GET", "/api/properties/{property_id}"),
    ("PATCH", "/api/properties/{property_id}"), ("DELETE", "/api/properties/{property_id}"),
    ("POST", "/api/properties/{property_id}/read"), ("POST", "/api/properties/{property_id}/links"),
    ("POST", "/api/properties/{property_id}/history"), ("GET", "/api/properties/{property_id}/items"),
    ("GET", "/api/properties/{property_id}/items/{item_id}"),
    ("DELETE", "/api/properties/{property_id}/items/{item_id}"),
    ("POST", "/api/properties/{property_id}/items/{item_id}/repurpose"),
    ("GET", "/api/properties/{property_id}/items/{item_id}/candidates"),
    ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick"),
    ("POST", "/api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss"),
    ("GET", "/api/brands/{brand_id}/memory"), ("PATCH", "/api/brands/{brand_id}/memory/{note_id}"),
    ("DELETE", "/api/brands/{brand_id}/memory/{note_id}"), ("POST", "/api/brands/{brand_id}/memory/learn"),
})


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

    def ids(self) -> list[str]:
        return [self.brand, self.version, self.source, self.proposal, self.font, self.reference, self.post,
                self.asset, *self.jobs, *self.files]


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
    seen = {path: get(path) for path in paths}
    seen["files"] = {file_id: get(f"/api/files/{file_id}") for file_id in world.files}
    seen["rows"] = {model.__tablename__: len(_rows(world.ctx, model))
                    for model in (models.Brand, models.BrandVersion, models.BrandSource, models.BrandFont,
                                  models.BrandLogo, models.BrandProposal, models.Post, models.PostCaption,
                                  models.Asset, models.Job, models.AssetFile, models.Reference)}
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
    assert not set(a.ids()) & set(b.ids())
    before = snapshot(client_as(alpha), a)
    beta_rows_before = {model.__tablename__: len(_rows(beta, model))
                        for model in (models.Post, models.Reference, models.BrandSource, models.Job,
                                      models.BrandProposal, models.BrandVersion, models.AssetFile)}
    calls_before = len(llm.calls)

    table = probes(a, b)
    every = api_operations(app)
    assert len(PHASE2_PENDING_ROUTES) == 54 and PHASE2_PENDING_ROUTES <= every
    assert not PHASE2_PENDING_ROUTES & set(table), "a probed route is still listed as pending"
    mounted = every - PHASE2_PENDING_ROUTES
    assert len(mounted) >= 50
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
    assert tried >= 80

    # alpha's world is exactly as it was: same answers, same bytes, same rows
    assert snapshot(client_as(alpha), a) == before
    # and beta gained nothing but the brand it legitimately created (no post, no reference, no job, no file)
    assert {model.__tablename__: len(_rows(beta, model))
            for model in (models.Post, models.Reference, models.BrandSource, models.Job, models.BrandProposal,
                          models.BrandVersion, models.AssetFile)} == beta_rows_before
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
