"""End to end on the real renderer, the real preflight and (for video) the real ffmpeg: an image, a carousel
and a video produced through ``POST /api/posts`` with the fake LLM, then the post detail and the
ready-to-post pack read what was persisted."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from content0.deps import Deps
from content0.tenancy.context import TenantContext
from tests.fakes.replies_production import install
from tests.integration.agent.conftest import Studio, add_knowledge, make_real_brand
from tests.support.design_fixtures import design_dict
from tests.unit.posts.helpers import install_deps

pytestmark = pytest.mark.browser


@pytest.fixture
def real(alpha: TenantContext, client_as: Callable[[TenantContext], TestClient]) -> Studio:
    """Fake LLM (happy path scripted); everything else is the real wiring."""
    deps: Deps = install_deps()
    install(deps.llm)  # type: ignore[arg-type]
    design = design_dict()
    design["process"] = {**design["process"], "design_options": 2}
    brand_id = make_real_brand(alpha, deps, design=design)
    add_knowledge(alpha, brand_id)
    return Studio(ctx=alpha, deps=deps, llm=deps.llm, renderer=None, client=client_as(alpha),  # type: ignore[arg-type]
                  brand_id=brand_id)


def _failures(asset: dict[str, Any]) -> list[str]:
    return [f"{rendition['size_key']}[{slide['index']}] {result['rule']}: {result['message']}"
            for rendition in asset["renditions"] for slide in rendition["slides"]
            for result in slide["preflight"]["results"] if result["status"] == "fail"]


def _approve(studio: Studio, post_id: str) -> dict[str, Any]:
    studio.post(f"/api/posts/{post_id}/status", {"status": "in_review"}, expect=200)
    return studio.post(f"/api/posts/{post_id}/status", {"status": "approved"}, expect=200)


def _pack(studio: Studio, post_id: str) -> tuple[dict[str, Any], zipfile.ZipFile]:
    pack = studio.client.get(f"/api/posts/{post_id}/pack")
    assert pack.status_code == 200, pack.text
    archive = studio.client.get(f"/api/posts/{post_id}/pack.zip")
    assert archive.status_code == 200, archive.text
    return pack.json()["data"], zipfile.ZipFile(io.BytesIO(archive.content))


def test_an_image_post_renders_at_every_size_passes_preflight_and_packs(real: Studio) -> None:
    detail, job = real.produce(channels=["linkedin", "x"])

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert _failures(asset) == []
    assert (asset["kind"], asset["status"], asset["mode"]) == ("image", "ready", "dark")
    sizes = {rendition["size_key"]: (rendition["width"], rendition["height"], rendition["channels"])
             for rendition in asset["renditions"]}
    assert sizes == {"linkedin_portrait": (1080, 1350, ["linkedin"]), "x_landscape": (1600, 900, ["x"])}
    for rendition in asset["renditions"]:
        png = real.client.get(rendition["slides"][0]["image"]["url"])
        assert png.status_code == 200
        assert Image.open(io.BytesIO(png.content)).size == (rendition["width"], rendition["height"])
        rules = {result["rule"] for result in rendition["slides"][0]["preflight"]["results"]}
        assert {"canvas_size", "fonts", "logo", "numbers_match", "text_fits"} <= rules
    assert detail["assets"][1]["status"] == "ready" and _failures(detail["assets"][1]) == []

    _approve(real, detail["id"])
    pack, archive = _pack(real, detail["id"])
    assert [channel["channel"] for channel in pack["channels"]] == ["linkedin", "x"]
    assert [(channel["size_key"], channel["width"]) for channel in pack["channels"]] == [
        ("linkedin_portrait", 1080), ("x_landscape", 1600)]
    assert {"linkedin/caption.txt", "linkedin/image.png", "x/caption.txt", "x/image.png"} <= set(archive.namelist())
    assert Image.open(io.BytesIO(archive.read("x/image.png"))).size == (1600, 900)


def test_a_carousel_renders_every_slide_with_a_pdf_and_packs_as_a_document(real: Studio) -> None:
    detail, job = real.produce(format="carousel", channels=["linkedin"])

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert _failures(asset) == []
    assert (asset["kind"], asset["status"]) == ("carousel", "ready")
    rendition = asset["renditions"][0]
    assert [slide["index"] for slide in rendition["slides"]] == [0, 1, 2, 3]
    assert real.client.get(rendition["pdf"]["url"]).content.startswith(b"%PDF-1.4")

    _approve(real, detail["id"])
    pack, archive = _pack(real, detail["id"])
    names = [file["name"] for file in pack["channels"][0]["files"]]
    assert names == ["slide-01.png", "slide-02.png", "slide-03.png", "slide-04.png", "carousel.pdf"]
    assert "linkedin/carousel.pdf" in archive.namelist()


@pytest.mark.video
def test_a_video_gets_checked_motion_real_files_and_packs(real: Studio) -> None:
    detail, job = real.produce(format="video", channels=["linkedin"])

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert _failures(asset) == []
    assert (asset["kind"], asset["status"]) == ("video", "ready")
    assert asset["spec"]["motion"]["source"] == "llm"           # the scripted motion passed the real check
    rendition = asset["renditions"][0]
    video = rendition["video"]
    assert video["motion_source"] == "llm" and video["fps"] == 30 and 6000 <= video["duration_ms"] <= 20000
    assert (video["mp4"]["width"], video["mp4"]["height"]) == (1080, 1350)
    mp4 = real.client.get(video["mp4"]["url"]).content
    assert mp4[4:8] == b"ftyp" and len(mp4) > 10_000
    assert real.client.get(video["gif"]["url"]).content[:6] in (b"GIF89a", b"GIF87a")
    assert Image.open(io.BytesIO(real.client.get(video["poster"]["url"]).content)).size == (1080, 1350)
    motion = [result for slide in rendition["slides"] for result in slide["preflight"]["results"]
              if result["rule"] == "motion"]
    assert len(motion) == 2 and all(result["status"] == "pass" for result in motion)

    _approve(real, detail["id"])
    pack, archive = _pack(real, detail["id"])
    assert [file["name"] for file in pack["channels"][0]["files"]] == ["video.mp4", "video.gif"]
    assert archive.read("linkedin/video.mp4") == mp4
