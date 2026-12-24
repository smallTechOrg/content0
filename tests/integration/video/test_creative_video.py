"""Creative video (P3-B) end to end with the real renderer: a post becomes a video, the live preview and the
variants, and prompt to animation with one scripted fix round (the model is a fake; the browser is real)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0 import db as _db  # noqa: F401
from content0.contracts.specs import SlideSpec
from content0.db import models
from content0.db.session import tenant_session
from content0.render.document import RENDER_ORIGIN
from tests.fakes import replies_brand
from tests.fixtures.smalltech import demo
from tests.unit.posts.helpers import install_deps

pytestmark = pytest.mark.browser

GOOD_CSS = ("#stage .t{font-family:var(--font-headline);font-size:72px;margin:0;color:var(--text)}"
            "#stage .dot{width:70%;aspect-ratio:1;border-radius:50%;background:var(--highlight);"
            "animation:pulse 2000ms ease-in-out infinite}"
            "@keyframes pulse{0%,100%{transform:scale(.5)}50%{transform:scale(1)}}")
GOOD = {"loop_ms": 4000, "html": '<h1 class="t">68% ship</h1><div class="dot"></div>', "css": GOOD_CSS, "js": ""}
OFF_PALETTE = {**GOOD, "html": GOOD["html"] + '<div class="panel"></div>',
               "css": GOOD_CSS + "#stage .panel{width:600px;height:400px;background:#00FF00}"}


def _data(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text[:500]
    return response.json()["data"]


@pytest.fixture
def setup(ctx):  # type: ignore[no-untyped-def]
    wiring = install_deps()
    fake = wiring.llm
    from content0.api.app import create_app

    with TestClient(create_app()) as client:
        imported = demo.import_brand(client, "Video brand", script=lambda source: replies_brand.install(fake, source))
        yield client, fake, imported.brand_id


def _image_post(ctx, brand_id: str) -> str:  # type: ignore[no-untyped-def]
    spec = SlideSpec.model_validate(demo.load_sample("image-hero_number").spec)
    with tenant_session(ctx) as session:
        post = models.Post(brand_id=brand_id, title="Pilots", topic=demo.load_sample("image-hero_number").topic,
                           format="image", requested_format="image", channels=["linkedin"], status="draft")
        session.add(post)
        session.flush()
        session.add(models.Asset(post_id=post.id, kind="image", option_index=0, selected=True, mode="",
                                 spec=spec.model_dump(mode="json"), status="ready"))
        session.add(models.PostCaption(post_id=post.id, channel="linkedin", text="68% of enterprises shipped."))
        return post.id


def test_a_post_becomes_a_brand_motion_video_with_preview_and_variants(setup, ctx) -> None:  # type: ignore[no-untyped-def]
    client, _fake, brand_id = setup
    source = _image_post(ctx, brand_id)
    made = _data(client.post(f"/api/posts/{source}/video"), 202)
    job = _data(client.get(f"/api/jobs/{made['job_id']}"))
    assert job["status"] == "succeeded", job.get("error")
    post = _data(client.get(f"/api/posts/{made['post_id']}"))
    assert post["format"] == "video" and post["title"].endswith("(video)")
    assert [caption["text"] for caption in post["captions"]] == ["68% of enterprises shipped."]
    asset = post["assets"][0]
    assert asset["kind"] == "video" and asset["status"] == "ready", asset["design_note"]
    assert len(asset["spec"]["scenes"]) == 1 and asset["spec"]["motion"]["source"] == "brand"
    rendition = asset["renditions"][0]
    assert rendition["video"]["mp4"] and rendition["video"]["gif"], rendition
    assert rendition["preflight"]["passed"], rendition["preflight"]

    preview = _data(client.post(f"/api/posts/{made['post_id']}/assets/{asset['id']}/video/preview", json={}))
    assert f"{RENDER_ORIGIN}/" not in preview["html"] and "data:font/ttf;base64," in preview["html"]
    assert 'data-count-up="1"' in preview["html"] and preview["duration_ms"] >= 6000
    variants = _data(client.post(f"/api/posts/{made['post_id']}/assets/{asset['id']}/video/variants", json={}))
    looks = {(item["style"], item["transition"]) for item in variants["items"]}
    assert len(variants["items"]) == 3 and len(looks) == 3

    # the editor's save: faster, another look, a new export size
    spec = {**asset["spec"], "speed": 1.5, "style": "wipe", "transition": "slide"}
    started = _data(client.put(f"/api/posts/{made['post_id']}/assets/{asset['id']}/spec", json={"spec": spec}), 202)
    assert _data(client.get(f"/api/jobs/{started['job_id']}"))["status"] == "succeeded"
    started = _data(client.put(f"/api/posts/{made['post_id']}/assets/{asset['id']}/video/export-sizes",
                               json={"size_keys": ["instagram_story", "x_landscape"]}), 202)
    assert _data(client.get(f"/api/jobs/{started['job_id']}"))["status"] == "succeeded"
    asset = _data(client.get(f"/api/posts/{made['post_id']}"))["assets"][0]
    sizes = {(item["width"], item["height"]) for item in asset["renditions"]}
    assert {(1080, 1920), (1600, 900)} <= sizes, sizes
    assert asset["spec"]["speed"] == 1.5 and asset["spec"]["style"] == "wipe"


def test_prompt_to_animation_checks_fixes_and_goes_to_review(setup) -> None:  # type: ignore[no-untyped-def]
    client, fake, brand_id = setup
    fake.replies["animation"] = {**OFF_PALETTE, "title": "Pilots that ship", "note": "A pulse for each pilot.",
                                 "footer": "", "captions": {"linkedin": "68% of pilots now ship. Here is how."}}
    fake.replies["animation_fix"] = {**GOOD, "note": "Used the highlight colour."}
    made = _data(client.post("/api/posts", json={"brand_id": brand_id, "topic": "68% of AI pilots ship in 2026",
                                                 "channels": ["linkedin"], "format": "animation"}), 202)
    job = _data(client.get(f"/api/jobs/{made['job_id']}"))
    assert job["status"] == "succeeded", job.get("error")
    assert len(fake.calls_for("animation")) == 1 and len(fake.calls_for("animation_fix")) == 1
    assert "off_palette" in fake.calls_for("animation_fix")[0].user
    post = _data(client.get(f"/api/posts/{made['post_id']}"))
    assert post["format"] == "video" and post["status"] == "draft" and post["title"] == "Pilots that ship"
    asset = post["assets"][0]
    assert asset["kind"] == "animation" and asset["status"] == "ready", asset
    assert asset["spec"]["attempts"] == 2 and asset["spec"]["issues"] == []
    rendition = asset["renditions"][0]
    assert rendition["preflight"]["passed"] and rendition["video"]["mp4"]
    rules = {result["rule"] for result in rendition["slides"][0]["preflight"]["results"]}
    assert {"anim_loop", "anim_palette", "anim_fonts", "anim_safe_area", "anim_errors"} <= rules

    # the live preview plays the same page; a remix and three new takes are their own runs
    preview = _data(client.post(f"/api/posts/{made['post_id']}/assets/{asset['id']}/video/preview",
                                json={"speed": 2.0}))
    assert "window.__c0seek" in preview["html"] and f"{RENDER_ORIGIN}/" not in preview["html"]
    assert preview["speed"] == 2.0 and preview["duration_ms"] == 2000
    variants = _data(client.post(f"/api/posts/{made['post_id']}/animation/variants"), 202)
    assert [item["label"] for item in variants["items"]] == ["Variant 1", "Variant 2", "Variant 3"]
    assert all(_data(client.get(f"/api/jobs/{item['job_id']}"))["status"] == "succeeded" for item in variants["items"])
    assert "calmer" in fake.calls_for("animation")[2].user

    # the normal review flow: submit, approve, the pack has the MP4
    _data(client.post(f"/api/posts/{made['post_id']}/status", json={"status": "in_review"}))
    _data(client.post(f"/api/posts/{made['post_id']}/status", json={"status": "approved"}))
    pack = _data(client.get(f"/api/posts/{made['post_id']}/pack"))
    names = [file["name"] for channel in pack["channels"] for file in channel["files"]]
    assert "video.mp4" in names, json.dumps(pack)[:400]


def test_an_animation_that_never_passes_is_flagged_not_lost(setup) -> None:  # type: ignore[no-untyped-def]
    client, fake, brand_id = setup
    fake.replies["animation"] = {**OFF_PALETTE, "title": "Off", "captions": {"linkedin": "Off brand."}}
    fake.replies["animation_fix"] = OFF_PALETTE
    made = _data(client.post("/api/posts", json={"brand_id": brand_id, "topic": "A green pulse",
                                                 "channels": ["linkedin"], "format": "animation"}), 202)
    assert _data(client.get(f"/api/jobs/{made['job_id']}"))["status"] == "succeeded"
    assert len(fake.calls_for("animation_fix")) == 2              # at most two repairs
    asset = _data(client.get(f"/api/posts/{made['post_id']}"))["assets"][0]
    assert asset["status"] == "flagged" and asset["spec"]["attempts"] == 3
    assert any(issue.startswith("off_palette") for issue in asset["spec"]["issues"])
    assert not asset["renditions"][0]["preflight"]["passed"]
