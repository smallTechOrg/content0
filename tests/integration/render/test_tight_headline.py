"""A brand with no logo place and a headline line height below the font's ascent plus descent: the headline
sits at the very top of the canvas, and its glyphs (measured by ``Range.getClientRects``, the font's content
area) still keep the safe margin (NOTES.md › Phase 2, slice J)."""

from __future__ import annotations

import asyncio

import pytest

from content0.contracts.preflight import PreflightContext
from content0.contracts.specs import SlideSpec
from content0.preflight.runner import run_preflight
from tests.support.design_fixtures import design_dict

pytestmark = pytest.mark.browser

SPEC = SlideSpec.model_validate({
    "series_label": "", "headline": "Teams that review within a day ship calmer releases",
    "highlight": ["calmer releases"],
    "visual": {"type": "quote", "text": "We stopped dreading release day once the checks ran themselves.",
               "attribution": "Head of engineering, logistics company"},
    "footer": {"source": None, "basis": None}})


def _tight_design(line_height: float) -> dict:
    design = design_dict()
    regions = design["anatomy"]["regions"]
    design["anatomy"]["regions"] = [r for r in regions if r["part"] not in ("logo", "series_label", "footer")]
    for role in design["text_roles"].values():
        role["line_height"] = line_height
    return design


@pytest.mark.parametrize("line_height", [0.9, 1.0])
def test_a_headline_at_the_top_with_a_tight_line_height_keeps_the_safe_margin(  # type: ignore[no-untyped-def]
        engine, ctx, make_brand, line_height: float) -> None:
    bundle = make_brand(ctx, design=_tight_design(line_height))

    async def run():  # type: ignore[no-untyped-def]
        async with engine.open(ctx) as session:
            return [await session.render_image(bundle, SPEC, size_key, mode="dark")
                    for size_key in ("linkedin_square", "linkedin_landscape", "instagram_story")]

    safe = bundle.design.margins.safe_px
    for still in asyncio.run(run()):
        where = still.dom.size_key
        assert not [image for image in still.dom.images if image.part == "logo"], where
        headline = next(text for text in still.dom.texts if text.part == "headline")
        assert headline.box.y >= safe - 0.5, (where, headline.box)          # glyphs inside the margin at the top
        if where == "linkedin_square":                                       # at the top, not pushed far down
            assert headline.box.y <= safe + 0.25 * headline.font_size_px, (where, headline.box)
        report = run_preflight(bundle, SPEC, still, PreflightContext(source_texts=[], kind="image"))
        margin = next(result for result in report.results if result.rule == "safe_margin")
        assert margin.status == "pass", (where, margin)
