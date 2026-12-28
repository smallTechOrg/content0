"""The renderer's face: every visual type in both modes at landscape, square and portrait sizes, with
ordinary and with awkward content, measured on the real page. Set ``RENDER_SAMPLES_DIR=<dir>`` to keep
the pictures for a person to look at."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest
from PIL import Image

from content0.contracts.brand import BrandBundle
from content0.contracts.render import Box, DomReport, RenderedStill
from content0.contracts.specs import SlideSpec
from content0.design.defaults import resolve_color_roles
from content0.render.engine import RenderEngine
from tests.support.design_fixtures import FAMILY

pytestmark = pytest.mark.browser

SIZES = ("linkedin_portrait", "linkedin_square", "linkedin_landscape", "x_landscape", "instagram_story")
FOOTER = {"source": "Example Co customer survey 2026", "basis": "412 teams"}


def slide(headline: str, highlight: list[str], visual: dict, *, label: str = "Field notes",
          footer: dict | None = None) -> SlideSpec:
    return SlideSpec.model_validate({"series_label": label, "headline": headline, "highlight": highlight,
                                     "visual": visual, "footer": FOOTER if footer is None else footer})


ORDINARY: dict[str, SlideSpec] = {
    "hero_number": slide("Most teams still ship on Fridays", ["ship on Fridays"],
                         {"type": "hero_number", "value": "68%", "caption": "of teams deploy at the end of the week"}),
    "stat_rows": slide("Where the review time goes", ["review time"], {"type": "stat_rows", "rows": [
        {"value": "68%", "percent": 68, "caption": "waiting for a first reviewer"},
        {"value": "21%", "percent": 21, "caption": "back and forth on comments"},
        {"value": "11%", "percent": 11, "caption": "the merge itself"}]}),
    "compare_bars": slide("Review time fell by half in one quarter", ["fell by half"], {
        "type": "compare_bars", "changed_index": 1, "changed_role": "highlight", "moved": True,
        "axis_label": "Median hours from open to merge",
        "bars": [{"label": "Q1 2026", "value_text": "41 h", "value": 41},
                 {"label": "Q2 2026", "value_text": "19 h", "value": 19}]}),
    "ranked_bars": slide("What slows a release down", ["slows a release"], {
        "type": "ranked_bars", "key_index": 0, "bars": [
            {"label": "Manual testing", "value_text": "34%", "value": 34},
            {"label": "Waiting for review", "value_text": "27%", "value": 27},
            {"label": "Flaky pipelines", "value_text": "18%", "value": 18},
            {"label": "Unclear ownership", "value_text": "12%", "value": 12}]}),
    "steps": slide("Three steps to a calmer release", ["calmer release"], {"type": "steps", "steps": [
        {"title": "Freeze the scope", "detail": "Agree on what ships two days before."},
        {"title": "Test the real path", "detail": "Run the journey a customer takes."},
        {"title": "Release on a Tuesday", "detail": "Keep the week to watch and fix."}]}),
    "quote": slide("What our customers tell us", ["customers"], {
        "type": "quote", "text": "We stopped dreading release day once the checks ran themselves.",
        "attribution": "Head of engineering, logistics company"}),
}

LONG_HEADLINE = "Teams that review code within one working day ship more reliable software"
AWKWARD: dict[str, SlideSpec] = {
    "hero_number_long": slide(LONG_HEADLINE, ["one working day"], {
        "type": "hero_number", "value": "1,204,518",
        "caption": "pull requests analysed in the study this year"}),
    "hero_number_words": slide("The size of the market", ["market"], {
        "type": "hero_number", "value": "₹1.2 lakh crore", "caption": "by 2030"}),
    "hero_number_short": slide("Up", [], {"type": "hero_number", "value": "7", "caption": ""}, label="",
                               footer={"source": None, "basis": None}),
    "stat_rows_two": slide("Two numbers", ["Two"], {"type": "stat_rows", "rows": [
        {"value": "9%", "percent": 9, "caption": "before"},
        {"value": "100%", "percent": 100, "caption": "after"}]}),
    "stat_rows_six": slide(LONG_HEADLINE, ["more reliable software"], {"type": "stat_rows", "rows": [
        {"value": f"{value}%", "percent": value,
         "caption": "a caption that is long enough to need a second line in a narrow column"}
        for value in (96, 81, 64, 47, 23, 5)]}),
    "compare_bars_long": slide(LONG_HEADLINE, ["one working day"], {
        "type": "compare_bars", "changed_index": 0, "changed_role": "positive_mark", "moved": True,
        "axis_label": "Average number of incidents reported by customers in the first thirty days",
        "bars": [{"label": "Teams that review every change within one working day", "value_text": "1,204,518",
                  "value": 1204518},
                 {"label": "Teams that leave reviews waiting for longer than a week", "value_text": "88,400",
                  "value": 88400}]}),
    "compare_bars_unmoved": slide("No change this year", ["No change"], {
        "type": "compare_bars", "changed_index": 1, "moved": False, "axis_label": None,
        "bars": [{"label": "2025", "value_text": "41%", "value": 41},
                 {"label": "2026", "value_text": "41%", "value": 41}]}),
    "ranked_bars_six_long": slide("Where the hours of a release week really go", ["hours"], {
        "type": "ranked_bars", "key_index": 2, "bars": [
            {"label": "Manual regression testing before every release", "value_text": "1,340 h", "value": 1340},
            {"label": "Waiting for somebody to review", "value_text": "1,120 h", "value": 1120},
            {"label": "Re-running pipelines that failed for no reason", "value_text": "980 h", "value": 980},
            {"label": "Finding out who owns the service", "value_text": "410 h", "value": 410},
            {"label": "Writing the release notes", "value_text": "150 h", "value": 150},
            {"label": "Other", "value_text": "12 h", "value": 12}]}),
    "ranked_bars_short": slide("Top", [], {"type": "ranked_bars", "key_index": 0, "bars": [
        {"label": "A", "value_text": "3", "value": 3}, {"label": "B", "value_text": "2", "value": 2},
        {"label": "C", "value_text": "1", "value": 1}]}),
    "steps_five_long": slide("How a change travels from an idea to production", ["idea to production"], {
        "type": "steps", "steps": [
            {"title": f"{name} the change with the whole team in the room",
             "detail": "A sentence of detail that explains what happens in this step and why it matters."}
            for name in ("Plan", "Build", "Review", "Test", "Release")]}),
    "steps_two_plain": slide("Start small", ["small"], {"type": "steps", "steps": [
        {"title": "Pick one team", "detail": None}, {"title": "Measure a month", "detail": None}]}),
    "quote_long": slide("In their own words", ["own words"], {
        "type": "quote",
        "text": ("Before we changed how we review, a release meant a late evening for six people and a "
                 "nervous weekend for everyone else. Now it is a Tuesday morning, a checklist that runs by "
                 "itself, and nobody remembers the last time something had to be rolled back in a hurry."),
        "attribution": "Director of platform engineering at a mid-sized logistics company in Rotterdam"}),
    "quote_short": slide("Said simply", [], {"type": "quote", "text": "It just works.", "attribution": None}),
}


def boxes_overlap(a: Box, b: Box, slack: float = 1.0) -> bool:
    return (a.x + slack < b.x + b.w and b.x + slack < a.x + a.w
            and a.y + slack < b.y + b.h and b.y + slack < a.y + a.h)


def assert_clean(still: RenderedStill, bundle: BrandBundle, size_key: str, mode: str, name: str) -> None:
    dom: DomReport = still.dom
    size = bundle.design.size(size_key)
    assert size is not None
    where = f"{name} {size_key} {mode}"
    with Image.open(io.BytesIO(still.png)) as image:
        assert image.size == (size.width, size.height), where
    assert (dom.width, dom.height, dom.mode, dom.size_key) == (size.width, size.height, mode, size_key), where
    assert dom.blocked_requests == [] and dom.console_errors == [] and dom.effects == [], where

    colors = resolve_color_roles(bundle.design, mode)
    palette = {entry.hex.upper() for entry in bundle.design.palette}
    assert dom.background == colors["ground"], where
    assert dom.texts, where
    for text in dom.texts:
        label = f"{where}: {text.part}/{text.text_role} {text.text[:40]!r}"
        assert text.font_family == FAMILY and text.font_loaded, label
        assert not text.overflow, label
        assert text.lines >= 1 and text.box.w > 0 and text.box.h > 0, label
        assert text.color in palette, label
        role = bundle.design.text_roles.get(text.text_role)  # type: ignore[call-overload]
        if role is not None:
            assert text.font_weight == role.weight, label
    headline = next(text for text in dom.texts if text.part == "headline")
    assert headline.lines <= 3, where

    safe = bundle.design.margins.safe_px
    measured = ([(f"text {t.text[:30]!r}", t.box) for t in dom.texts]
                + [(f"shape {s.part}", s.box) for s in dom.shapes]
                + [(f"image {i.part}", i.box) for i in dom.images])
    for label, box in measured:
        assert box.x >= safe - 0.6 and box.y >= safe - 0.6, f"{where}: {label} {box}"
        assert box.x + box.w <= size.width - safe + 0.6, f"{where}: {label} {box}"
        assert box.y + box.h <= size.height - safe + 0.6, f"{where}: {label} {box}"

    solid = ([(f"text {t.text[:30]!r}", t.box) for t in dom.texts]
             + [(f"image {i.part}", i.box) for i in dom.images]
             + [(f"mark {s.part}", s.box) for s in dom.shapes if s.part == "data_mark"])
    for index, (first_label, first) in enumerate(solid):
        for second_label, second in solid[index + 1:]:
            assert not boxes_overlap(first, second), f"{where}: {first_label} overlaps {second_label}"
    for shape in dom.shapes:
        for value in (shape.fill, shape.stroke):
            assert value is None or value in palette, f"{where}: {shape.part} {value}"
    logo = next(image for image in dom.images if image.part == "logo")
    assert abs(logo.box.w / logo.box.h - logo.natural_ratio) / logo.natural_ratio < 0.01, where


def save(samples_dir: Path | None, name: str, png: bytes) -> None:
    if samples_dir is not None:
        (samples_dir / name).write_bytes(png)


def render_all(engine: RenderEngine, ctx, bundle: BrandBundle, specs: dict[str, SlideSpec],  # type: ignore[no-untyped-def]
               sizes: tuple[str, ...], modes: tuple[str, ...]) -> dict[tuple[str, str, str], RenderedStill]:
    async def run() -> dict[tuple[str, str, str], RenderedStill]:
        out = {}
        async with engine.open(ctx) as session:
            for name, spec in specs.items():
                for size_key in sizes:
                    for mode in modes:
                        out[(name, size_key, mode)] = await session.render_image(bundle, spec, size_key,
                                                                                 mode=mode)
        return out

    return asyncio.run(run())


def test_every_visual_type_in_both_modes_at_every_size_is_clean(engine, ctx, brand, samples_dir) -> None:  # type: ignore[no-untyped-def]
    stills = render_all(engine, ctx, brand, ORDINARY, SIZES, ("light", "dark"))
    assert len(stills) == 6 * len(SIZES) * 2
    for (name, size_key, mode), still in stills.items():
        save(samples_dir, f"{name}__{size_key}__{mode}.png", still.png)
    for (name, size_key, mode), still in stills.items():
        assert_clean(still, brand, size_key, mode, name)


def test_awkward_content_still_fits_at_landscape_square_and_portrait(engine, ctx, brand, samples_dir) -> None:  # type: ignore[no-untyped-def]
    sizes = ("linkedin_portrait", "linkedin_square", "linkedin_landscape")
    stills = render_all(engine, ctx, brand, AWKWARD, sizes, ("dark",))
    for (name, size_key, mode), still in stills.items():
        save(samples_dir, f"awkward__{name}__{size_key}__{mode}.png", still.png)
    for (name, size_key, mode), still in stills.items():
        assert_clean(still, brand, size_key, mode, name)
