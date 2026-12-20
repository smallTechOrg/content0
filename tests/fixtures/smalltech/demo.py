"""The demo input and how it is imported: the guidelines document, both logos and the sample specs.

These are test fixtures only (roadmap, Phase 1, item 6): nothing here is read by ``src/``. ``import_brand``
walks the normal path over HTTP: create the brand, upload the guidelines file, upload both logos, run the
extraction, save the proposal as version 1. The fake-LLM demo, the live tests and the contact sheet share it.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
GUIDELINES = HERE / "guidelines.md"
LOGOS = {"light": HERE / "logo-smalltech.svg", "dark": HERE / "logo-smalltech-reversed.svg"}
SPECS = HERE / "specs"
BRAND_NAME = "Demo import"


@dataclass
class Sample:
    """One sample spec file: what is drawn and the copy its numbers come from."""

    name: str
    kind: str                      # image | carousel | video
    topic: str
    series_label: str
    source: str | None
    basis: str | None
    spec: dict[str, Any]

    @property
    def visual_type(self) -> str | None:
        return self.spec["visual"]["type"] if self.kind == "image" else None

    def direction(self, **extra: Any) -> dict[str, Any]:
        """The creative direction that fixes what code decides (label, source, basis, visual type)."""
        direction: dict[str, Any] = {"series_label": self.series_label}
        if self.source:
            direction["source"] = self.source
        if self.basis:
            direction["basis"] = self.basis
        if self.visual_type:
            direction["visual_type"] = self.visual_type
        return {**direction, **extra}


def load_sample(name: str) -> Sample:
    data = json.loads((SPECS / f"{name}.json").read_text(encoding="utf-8"))
    return Sample(name=name, kind=data["kind"], topic=data["topic"], series_label=data["series_label"],
                  source=data.get("source"), basis=data.get("basis"), spec=data["spec"])


def samples() -> list[Sample]:
    return [load_sample(path.stem) for path in sorted(SPECS.glob("*.json"))]


def image_samples() -> dict[str, Sample]:
    """The image sample of every visual type, by type."""
    return {sample.visual_type: sample for sample in samples() if sample.kind == "image"}  # type: ignore[misc]


@dataclass
class Imported:
    brand_id: str
    source_id: str
    proposal: dict[str, Any]
    detail: dict[str, Any]         # the brand after the save
    job: dict[str, Any]            # the finished extraction job

    @property
    def design(self) -> dict[str, Any]:
        return self.detail["design_system"]


def _data(response: Any, expect: int) -> Any:
    assert response.status_code == expect, f"{response.request.method} {response.request.url}: {response.text}"
    return response.json()["data"]


def create_and_upload(client: Any, name: str = BRAND_NAME, *, logos: bool = True) -> tuple[str, str]:
    """(brand id, source id): the brand with the guidelines file as its source and, by default, both logos."""
    brand_id = _data(client.post("/api/brands", json={"name": name}), 201)["id"]
    source = _data(client.post(f"/api/brands/{brand_id}/sources/upload",
                               files={"file": ("guidelines.md", GUIDELINES.read_bytes(), "text/markdown")}), 201)
    assert source["status"] == "ready", source
    if logos:
        upload_logos(client, brand_id)
    return brand_id, source["id"]


def upload_logos(client: Any, brand_id: str) -> None:
    for ground, path in LOGOS.items():
        logo = _data(client.put(f"/api/brands/{brand_id}/logos/{ground}",
                                files={"file": (path.name, path.read_bytes(), "image/svg+xml")}), 200)
        assert logo["ground"] == ground and logo["format"] == "svg" and logo["width"] > logo["height"] > 0, logo


def extract(client: Any, brand_id: str, *, wait: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the extraction and return (finished job, proposal). ``wait(job_id)`` polls when jobs are not inline."""
    started = _data(client.post(f"/api/brands/{brand_id}/extract", json={}), 202)
    job = wait(started["job_id"]) if wait else _data(client.get(f"/api/jobs/{started['job_id']}"), 200)
    assert job["status"] == "succeeded", job.get("error")
    proposal = _data(client.get(f"/api/brands/{brand_id}/proposals/{job['result']['proposal_id']}"), 200)
    return job, proposal


def save_proposal(client: Any, brand_id: str, proposal: dict[str, Any]) -> dict[str, Any]:
    return _data(client.post(f"/api/brands/{brand_id}/versions", json={
        "profile": proposal["profile"], "design_system": proposal["design_system"],
        "provenance": proposal["provenance"], "proposal_id": proposal["id"]}), 201)


def import_brand(client: Any, name: str = BRAND_NAME, *, script: Any = None, wait: Any = None) -> Imported:
    """The whole import. ``script(source_id)`` is called before the extraction (the fake LLM is scripted with
    the recorded replies there); with the real LLM leave it out."""
    brand_id, source_id = create_and_upload(client, name)
    if script is not None:
        script(source_id)
    job, proposal = extract(client, brand_id, wait=wait)
    detail = save_proposal(client, brand_id, proposal)
    return Imported(brand_id=brand_id, source_id=source_id, proposal=proposal, detail=detail, job=job)


# --- what was really rendered ---------------------------------------------------------------------------------

class _RecordingSession:
    def __init__(self, inner: Any, stills: list[Any]) -> None:
        self._inner = inner
        self._stills = stills

    async def render_image(self, *args: Any, **kwargs: Any) -> Any:
        still = await self._inner.render_image(*args, **kwargs)
        self._stills.append(still)
        return still

    async def render_carousel(self, *args: Any, **kwargs: Any) -> Any:
        stills = await self._inner.render_carousel(*args, **kwargs)
        self._stills.extend(stills)
        return stills

    async def render_video(self, *args: Any, **kwargs: Any) -> Any:
        video = await self._inner.render_video(*args, **kwargs)
        self._stills.extend(video.scene_holds)
        return video

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class RecordingEngine:
    """The real renderer, remembering every still it returned (PNG bytes and measured page), so a test can
    hand the oracle the measured page of exactly the file the API serves."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.stills: list[Any] = []

    def open(self, ctx: Any) -> Any:
        return self._open(ctx)

    @asynccontextmanager
    async def _open(self, ctx: Any) -> AsyncIterator[_RecordingSession]:
        async with self.inner.open(ctx) as session:
            yield _RecordingSession(session, self.stills)

    def dom_of(self, png: bytes) -> Any:
        """The measured page of the still with exactly these bytes."""
        for still in reversed(self.stills):
            if still.png == png:
                return still.dom
        raise AssertionError("this PNG was not produced by the renderer in this run")


@dataclass
class Shown:
    """One picture of a post as the API serves it."""

    asset: dict[str, Any]
    rendition: dict[str, Any]
    slide: dict[str, Any]
    png: bytes

    @property
    def name(self) -> str:
        return f"option {self.asset['option_index']} {self.rendition['size_key']} slide {self.slide['index']}"

    @property
    def failed_rules(self) -> list[str]:
        return [f"{result['rule']}: {result['message']}" for result in self.slide["preflight"]["results"]
                if result["status"] == "fail"]


def shown_pictures(client: Any, detail: dict[str, Any], *, selected_only: bool = False) -> list[Shown]:
    """Every picture of every asset of a post, downloaded through the files route."""
    pictures = []
    for asset in detail["assets"]:
        if selected_only and not asset["selected"]:
            continue
        for rendition in asset["renditions"]:
            for slide in rendition["slides"]:
                response = client.get(slide["image"]["url"])
                assert response.status_code == 200, response.text
                pictures.append(Shown(asset=asset, rendition=rendition, slide=slide, png=response.content))
    return pictures


def produce(client: Any, body: dict[str, Any], *, wait: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create a post and return (its detail, the finished job)."""
    created = _data(client.post("/api/posts", json=body), 202)
    job = wait(created["job_id"]) if wait else _data(client.get(f"/api/jobs/{created['job_id']}"), 200)
    return _data(client.get(f"/api/posts/{created['post_id']}"), 200), job
