"""The demo renders: with the imported brand, one image per visual type in both modes, one carousel and one
video go through the normal production path (``POST /api/posts``; the fake LLM "designs" the sample specs).
Every picture the API serves must pass content0's own preflight AND the independent oracle."""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image

from tests.fixtures.smalltech import demo
from tests.integration.demo.conftest import Demo

pytestmark = pytest.mark.browser

VISUAL_TYPES = ["hero_number", "stat_rows", "compare_bars", "ranked_bars", "steps", "quote"]
SIZES = {"linkedin_portrait": (1080, 1350), "x_landscape": (1600, 900), "instagram_feed": (1080, 1350)}


def check_every_picture(studio: Demo, detail: dict[str, Any], *, expect: int) -> list[demo.Shown]:
    """Preflight (as stored and served) and the oracle (over the measured page of the very same bytes)."""
    pictures = demo.shown_pictures(studio.client, detail)
    assert len(pictures) == expect, [picture.name for picture in pictures]
    for picture in pictures:
        report = picture.slide["preflight"]
        assert picture.failed_rules == [] and report["passed"] is True, (picture.name, picture.failed_rules)
        assert len(report["results"]) == 21 and not [r for r in report["results"] if r["status"] == "warn"]
        skipped = {result["rule"] for result in report["results"] if result["status"] == "skipped"}
        assert skipped <= {"motion"}, (picture.name, skipped)
        size = (picture.rendition["width"], picture.rendition["height"])
        assert Image.open(io.BytesIO(picture.png)).size == size == SIZES[picture.rendition["size_key"]]
        studio.oracle.assert_follows(picture.png, studio.engine.dom_of(picture.png), picture.name)
    return pictures


def test_the_sample_specs_cover_every_visual_type_the_document_allows(studio: Demo) -> None:
    imported = studio.import_brand()
    allowed = [visual["type"] for visual in imported.design["visuals"]["allowed"]]
    assert sorted(allowed) == sorted(VISUAL_TYPES) == sorted(demo.image_samples())
    kinds = sorted(sample.kind for sample in demo.samples())
    assert kinds == ["carousel"] + ["image"] * 6 + ["video"]


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_type", VISUAL_TYPES)
def test_an_image_of_every_visual_type_in_both_modes_passes_preflight_and_the_oracle(
        studio: Demo, visual_type: str, mode: str) -> None:
    imported = studio.import_brand()
    sample = demo.image_samples()[visual_type]

    detail, job = studio.produce(imported.brand_id, sample, channels=["linkedin", "x"], mode=mode)

    assert job["status"] == "succeeded" and job["result"]["failed"] == [], job
    assert [asset["status"] for asset in detail["assets"]] == ["ready"], detail["assets"][0].get("error")
    asset = detail["assets"][0]
    assert (asset["kind"], asset["mode"], asset["spec"]["visual"]["type"]) == ("image", mode, visual_type)
    assert asset["spec"]["headline"] == sample.spec["headline"]         # drawn as given: nothing "fixed" it
    assert [rendition["size_key"] for rendition in asset["renditions"]] == ["linkedin_portrait", "x_landscape"]
    pictures = check_every_picture(studio, detail, expect=2)
    ground = studio.oracle.guide.modes[mode][0]
    assert all(studio.engine.dom_of(picture.png).background == ground for picture in pictures)


def test_without_a_fixed_visual_the_brand_gets_the_two_options_its_document_asks_for(studio: Demo) -> None:
    imported = studio.import_brand()
    samples = demo.image_samples()
    first, second = samples["hero_number"], samples["quote"]
    studio.script_design(first)
    from tests.fakes import replies_production
    studio.llm.replies["design_image"] = replies_production.design_image_reply([first.spec, second.spec])
    direction = {key: value for key, value in first.direction(mode="light").items() if key != "visual_type"}

    detail, job = demo.produce(studio.client, {
        "brand_id": imported.brand_id, "topic": first.topic + " " + second.topic, "channels": ["linkedin"],
        "format": "auto", "direction": direction})

    assert job["status"] == "succeeded", job
    assert "Options to return: 2" in studio.llm.prompts("design_image")[0]
    assert [(asset["option_index"], asset["selected"], asset["status"], asset["spec"]["visual"]["type"])
            for asset in detail["assets"]] == [(0, True, "ready", "hero_number"), (1, False, "ready", "quote")]
    check_every_picture(studio, detail, expect=2)


def test_a_carousel_passes_preflight_and_the_oracle_on_every_slide(studio: Demo) -> None:
    imported = studio.import_brand()
    sample = demo.load_sample("carousel")

    detail, job = studio.produce(imported.brand_id, sample, channels=["linkedin", "instagram"], mode="light")

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert (asset["kind"], asset["status"], asset["mode"]) == ("carousel", "ready", "light"), asset.get("error")
    assert [slide["visual"]["type"] for slide in asset["spec"]["slides"]] == [
        "hero_number", "stat_rows", "steps", "quote"]
    # both channels take 1080×1350: one rendition serves the two of them
    assert [(rendition["size_key"], rendition["channels"]) for rendition in asset["renditions"]] == [
        ("linkedin_portrait", ["linkedin", "instagram"])]
    check_every_picture(studio, detail, expect=4)
    pdf = studio.client.get(asset["renditions"][0]["pdf"]["url"])
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")


@pytest.mark.video
def test_a_video_passes_preflight_and_the_oracle_on_every_scene(studio: Demo) -> None:
    imported = studio.import_brand()
    sample = demo.load_sample("video")

    detail, job = studio.produce(imported.brand_id, sample, channels=["linkedin"], mode="dark")

    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]].count("motion") == 1
    asset = detail["assets"][0]
    assert (asset["kind"], asset["status"], asset["mode"]) == ("video", "ready", "dark"), asset.get("error")
    rendition = asset["renditions"][0]
    pictures = check_every_picture(studio, detail, expect=2)
    for picture in pictures:                                   # the scene frames carry the motion verdict
        motion = [result for result in picture.slide["preflight"]["results"] if result["rule"] == "motion"]
        assert [result["status"] for result in motion] == ["pass"]
    video = rendition["video"]
    assert video["motion_source"] == "llm" and video["duration_ms"] > 4000 and video["fps"] == 30
    mp4 = studio.client.get(video["mp4"]["url"]).content
    assert mp4[4:8] == b"ftyp" and (video["mp4"]["width"], video["mp4"]["height"]) == (1080, 1350)
    assert studio.client.get(video["gif"]["url"]).content[:4] == b"GIF8"


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_preview_of_every_visual_type_passes_every_check_of_the_imported_brand(studio: Demo, mode: str) -> None:
    """What the wizard's "Render preview" shows: neutral sample copy drawn with the brand's design system.
    Its placeholder numbers are its own copy, so no check may fail on a sample."""
    imported = studio.import_brand()
    for visual_type in VISUAL_TYPES:
        response = studio.client.post(f"/api/brands/{imported.brand_id}/preview", json={
            "visual_type": visual_type, "mode": mode, "size_key": "linkedin_portrait"})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        failed = [f"{result['rule']}: {result['message']}" for result in data["preflight"]["results"]
                  if result["status"] == "fail"]
        assert failed == [] and data["preflight"]["passed"] is True, (visual_type, mode, failed)
        png = studio.client.get(data["image"]["url"]).content
        studio.oracle.assert_follows(png, studio.engine.dom_of(png), f"preview {visual_type} {mode}")


def test_a_changed_bar_in_a_data_mark_colour_stays_inside_its_area_limit_at_every_size(studio: Demo) -> None:
    """"Data-mark colours ... under 5% of the layout": the sample's changed bar is the long one, the worst
    case for that limit. The renderer keeps it inside the limit on every platform size, in both flows."""
    imported = studio.import_brand()
    sizes = [(size["key"], size["width"], size["height"]) for size in imported.design["sizes"]]
    assert len(sizes) == 6
    for key, width, height in sizes:
        response = studio.client.post(f"/api/brands/{imported.brand_id}/preview", json={
            "visual_type": "compare_bars", "mode": "light", "size_key": key})
        assert response.status_code == 200, response.text
        report = response.json()["data"]["preflight"]
        share = next(result for result in report["results"] if result["rule"] == "mark_share")
        assert share["status"] == "pass", (key, share["message"])
        assert [result["rule"] for result in report["results"] if result["status"] == "fail"] == [], key
        png = studio.client.get(response.json()["data"]["image"]["url"]).content
        dom = studio.engine.dom_of(png)
        assert (dom.width, dom.height) == (width, height)
        marks = [shape for shape in dom.shapes if shape.part == "data_mark" and shape.role == "positive_mark"]
        assert len(marks) == 1 and marks[0].box.h >= 20, (key, marks)          # still a bar, not a hairline
        assert marks[0].box.w * marks[0].box.h <= 0.05 * width * height
        studio.oracle.assert_follows(png, dom, f"compare bars at {key}")
