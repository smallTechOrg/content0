"""Fixtures of the posts slice: a ready brand and finished posts inserted as rows and files, and job
handlers that record what was submitted instead of running a pipeline."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

import pytest
from PIL import Image
from pydantic import SecretStr

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps, build_deps, reset_deps
from content0.design.defaults import default_profile
from content0.jobs import registry
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.support.design_fixtures import FAMILY, design_dict

SIZES = [
    {"key": "portrait", "label": "Portrait 4:5", "channel": "linkedin", "width": 1080, "height": 1350,
     "flow": "stack", "default_for_channel": True},
    {"key": "wide", "label": "Wide 16:9", "channel": "x", "width": 1600, "height": 900,
     "flow": "stack", "default_for_channel": True},
    {"key": "square", "label": "Square", "channel": "instagram", "width": 1080, "height": 1080,
     "flow": "stack", "default_for_channel": True},
]
SIZE_OF_CHANNEL = {"linkedin": "portrait", "x": "wide", "instagram": "square"}
DIMENSIONS = {size["key"]: (size["width"], size["height"]) for size in SIZES}
JOB_KINDS = ("produce_post", "refine_post", "render_post")


def install_deps(*, llm_configured: bool = True) -> Deps:
    """The wiring with a fake LLM; the settings say the gateway is configured (nothing is ever called)."""
    wiring = build_deps()
    if llm_configured:
        wiring.settings = wiring.settings.model_copy(update={
            "llm_base_url": "http://llm.invalid/v1", "llm_api_key": SecretStr("test-key"), "llm_model": "test-model",
        })
    wiring.llm = FakeLLM()
    reset_deps(wiring)
    return wiring


@dataclass
class SubmittedJobs:
    """What the replaced handlers received: jobs are submitted, not executed."""

    calls: list[tuple[str, str, dict]] = field(default_factory=list)   # (kind, tenant, input)

    def of(self, kind: str) -> list[dict]:
        return [job_input for job_kind, _, job_input in self.calls if job_kind == kind]


def record_jobs(monkeypatch: pytest.MonkeyPatch) -> SubmittedJobs:
    submitted = SubmittedJobs()

    def handler_for(kind: str) -> Any:
        async def handler(ctx: TenantContext, job_input: dict, report: Any) -> dict:
            submitted.calls.append((kind, ctx.tenant, job_input))
            return {}
        return handler

    for kind in JOB_KINDS:
        monkeypatch.setitem(registry.HANDLERS, kind, handler_for(kind))
    return submitted


def png(color: tuple[int, int, int], size: tuple[int, int] = (8, 10)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def design_for_posts(**copy_rules: Any) -> dict[str, Any]:
    data = design_dict()
    data["sizes"] = [dict(size) for size in SIZES]
    data["default_size"] = "portrait"
    data["copy_rules"] = {**data["copy_rules"], **copy_rules}
    return data


def make_brand(ctx: TenantContext, deps: Deps, name: str = "Example Co", *, ready: bool = True,
               design: dict[str, Any] | None = None) -> str:
    """A brand with a saved version, its font and both logos (or a bare draft with ``ready=False``)."""
    with tenant_session(ctx) as session:
        brand = models.Brand(name=name, status="active" if ready else "draft")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    if not ready:
        return brand_id
    font = deps.files.put(ctx, kind="font", data=b"font-bytes", ext="ttf", mime="font/ttf", brand_id=brand_id)
    logos = {ground: deps.files.put(ctx, kind="logo", data=f"<svg>{ground}</svg>".encode(), ext="svg",
                                    mime="image/svg+xml", brand_id=brand_id, meta={"width": 400, "height": 100})
             for ground in ("light", "dark")}
    with tenant_session(ctx) as session:
        version = models.BrandVersion(brand_id=brand_id, number=1,
                                      profile=default_profile(name).model_dump(mode="json"),
                                      design_system=design or design_for_posts(), created_by=ctx.actor.sub)
        session.add(version)
        session.flush()
        session.get(models.Brand, brand_id).current_version_id = version.id
        session.add(models.BrandFont(brand_id=brand_id, family=FAMILY, style="normal", weight_min=100,
                                     weight_max=900, source="upload", file_id=font.id))
        for ground, stored in logos.items():
            session.add(models.BrandLogo(brand_id=brand_id, ground=ground, file_id=stored.id, format="svg",
                                         width=400, height=100))
    return brand_id


def slide_spec(headline: str = "Ship faster with fewer meetings", value: str = "42%") -> dict[str, Any]:
    return {"series_label": "Field notes", "headline": headline, "highlight": [],
            "visual": {"type": "hero_number", "value": value, "caption": "of teams"},
            "footer": {"source": None, "basis": None}}


def spec_for(kind: str, slides: int) -> dict[str, Any]:
    if kind == "carousel":
        return {"slides": [slide_spec(f"Slide number {index + 1}") for index in range(slides)]}
    if kind == "video":
        return {"scenes": [{"slide": slide_spec(f"Scene number {index + 1}"), "hold_ms": 2500}
                           for index in range(slides)],
                "motion": {"source": "preset", "css": "", "note": ""}}
    return slide_spec()


def report(passed: bool = True) -> dict[str, Any]:
    result = {"rule": "max_words", "label": "Word limit", "status": "pass" if passed else "fail",
              "severity": "fail", "message": "Within the limit." if passed else "The image has 40 words.",
              "details": {}}
    return {"passed": passed, "results": [result], "checked_at": "2026-12-20T10:00:00Z"}


@dataclass
class SeededPost:
    id: str
    brand_id: str
    asset_ids: list[str]
    files: dict[tuple[str, str, int], bytes]        # (asset id, size key, slide index) -> PNG bytes
    exports: dict[tuple[str, str], bytes]           # (size key, kind) -> bytes, of the first asset

    @property
    def asset_id(self) -> str:
        return self.asset_ids[0]


def seed_post(ctx: TenantContext, deps: Deps, brand_id: str, *, kind: str = "image",
              channels: tuple[str, ...] = ("linkedin", "x"), status: str = "draft", slides: int | None = None,
              options: int = 1, passed: bool = True, asset_status: str | None = None,
              captions: dict[str, str] | None = None, title: str = "Fewer meetings", topic: str | None = None,
              sizes: dict[str, str] | None = None, padded: bool = False, created_by: str | None = None,
              override_reason: str | None = None, with_assets: bool = True) -> SeededPost:
    """A produced post as the pipeline would leave it: captions, assets, renditions, exports and revision 1."""
    count = slides or {"image": 1, "carousel": 4, "video": 2}[kind]
    size_of = {**SIZE_OF_CHANNEL, **(sizes or {})}
    texts = captions or {channel: f"Fewer meetings, more shipping on {channel}. #Focus #DeepWork"
                         for channel in channels}
    stored_files: dict[tuple[str, str, int], bytes] = {}
    stored_exports: dict[tuple[str, str], bytes] = {}
    with tenant_session(ctx) as session:
        version_id = session.get(models.Brand, brand_id).current_version_id
        post = models.Post(brand_id=brand_id, brand_version_id=version_id, title=title,
                           topic=topic or "42% of teams ship faster with fewer meetings", format=kind,
                           requested_format=kind, channels=list(channels),
                           direction={"sizes": sizes} if sizes else {}, status=status,
                           plan={"key_message": "Fewer meetings", "angle": "Proof first"},
                           created_by=created_by or ctx.actor.sub)
        if status == "approved":
            post.approved_by, post.approved_at, post.override_reason = ctx.actor.sub, utc_now(), override_reason
        session.add(post)
        session.flush()
        post_id = post.id
        for channel in channels:
            session.add(models.PostCaption(post_id=post_id, channel=channel, text=texts.get(channel, ""),
                                           score=8, draft_score=6, review_notes="Tightened the opening.",
                                           flags=[]))
    asset_ids: list[str] = []
    groups: dict[str, list[str]] = {}
    for channel in channels:
        groups.setdefault(size_of[channel], []).append(channel)
    for option in range(options if with_assets else 0):
        with tenant_session(ctx) as session:
            asset = models.Asset(post_id=post_id, kind=kind, option_index=option, selected=option == 0,
                                 mode="dark", spec=spec_for(kind, count), design_note="Hero number.\nOne idea.",
                                 status=asset_status or ("ready" if passed else "flagged"))
            session.add(asset)
            session.flush()
            asset_id = asset.id
        asset_ids.append(asset_id)
        for group_index, (size_key, size_channels) in enumerate(groups.items()):
            width, height = DIMENSIONS[size_key]
            for index in range(count):
                data = png((40 * option + 10, 50 * group_index + 10, 20 * index + 10))
                stored = deps.files.put(ctx, kind="render_png", data=data, ext="png", mime="image/png",
                                        brand_id=brand_id)
                stored_files[(asset_id, size_key, index)] = data
                with tenant_session(ctx) as session:
                    session.add(models.AssetRendition(
                        asset_id=asset_id, size_key=size_key, channels=size_channels, width=width,
                        height=height, slide_index=index, png_file_id=stored.id,
                        preflight=report(passed or index > 0), dom={}))
            extra: list[tuple[str, str, str, bytes, dict]] = []
            if kind == "carousel":
                extra.append(("pdf", "render_pdf", "application/pdf", f"%PDF-{size_key}".encode(), {}))
            if kind == "video":
                meta = {"duration_ms": 8000, "fps": 30, "frame_count": 240, "padded": padded,
                        "notes": ["Default motion was used."], "motion_source": "preset"}
                extra.append(("mp4", "render_mp4", "video/mp4", f"mp4-{size_key}".encode(), meta))
                extra.append(("gif", "render_gif", "image/gif", f"gif-{size_key}".encode(), {}))
                extra.append(("poster", "render_png", "image/png", png((1, 2, 3 + group_index)), {}))
            for export_kind, file_kind, mime, data, meta in extra:
                stored = deps.files.put(ctx, kind=file_kind, data=data, ext=export_kind, mime=mime,  # type: ignore[arg-type]
                                        brand_id=brand_id, meta={"width": width, "height": height})
                if option == 0:
                    stored_exports[(size_key, export_kind)] = data
                with tenant_session(ctx) as session:
                    session.add(models.AssetExport(asset_id=asset_id, size_key=size_key, kind=export_kind,
                                                   file_id=stored.id, meta=meta))
    with tenant_session(ctx) as session:
        from content0.posts.revisions import record_revision

        record_revision(session, ctx, post_id, "generated", "Generated the post")
    return SeededPost(id=post_id, brand_id=brand_id, asset_ids=asset_ids, files=stored_files,
                      exports=stored_exports)


def running_job(ctx: TenantContext, post_id: str, kind: str = "refine_post") -> str:
    """A job still running on the post ("the agent is still working")."""
    with tenant_session(ctx) as session:
        job = models.Job(kind=kind, status="running", input={}, steps=[], usage={}, subject_type="post",
                         subject_id=post_id, created_by_sub=ctx.actor.sub, created_by_role=ctx.role,
                         started_at=utc_now(), heartbeat_at=utc_now())
        session.add(job)
        session.flush()
        session.get(models.Post, post_id).job_id = job.id
        return job.id


def post_row(ctx: TenantContext, post_id: str) -> models.Post | None:
    with tenant_session(ctx) as session:
        return session.get(models.Post, post_id)
