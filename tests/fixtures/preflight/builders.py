"""Hand-built pages for the preflight tests: a made-up brand, a clean ``DomReport`` and a matching PNG.

Nothing here comes from the renderer; the tests state exactly what was "measured".
"""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

from PIL import Image, ImageDraw

from content0.contracts.brand import BrandBundle, BrandProfile
from content0.contracts.design_system import PREFLIGHT_RULES, DesignSystem
from content0.contracts.preflight import PreflightContext, PreflightReport, RuleResult
from content0.contracts.render import Box, DomReport, HighlightRun, ImageLayer, RenderedStill, ShapeLayer, TextLayer
from content0.contracts.specs import SlideSpec
from content0.preflight.runner import run_preflight
from tests.support.design_fixtures import FAMILY, design_dict, font_refs, logo_refs

INK, PAPER, SIGNAL, MIST, LEAF = "#101820", "#F7F5F0", "#C8702A", "#8A9099", "#3E7B4F"
OFF_PALETTE = "#FF00AA"
WIDTH, HEIGHT, SAFE = 1080, 1350, 48
TAGLINE = "Small batches, big results"
SOURCES = ["68% of teams ship faster when they work in small batches (n=1,200)."]


def make_design(mutate: Callable[[dict[str, Any]], None] | None = None) -> DesignSystem:
    data = design_dict()
    data["palette"].append({"token": "leaf", "name": "Leaf", "hex": LEAF, "usage": "data marks"})
    for mode in data["modes"].values():
        mode["roles"]["positive_mark"] = "leaf"
    data["color_rules"] = [
        {"kind": "roles_only_on", "roles": ["positive_mark"], "parts": ["data_mark"]},
        {"kind": "max_area_share", "roles": ["positive_mark"], "max_share": 0.05},
    ]
    data["text_roles"]["headline"]["case"] = "sentence"
    data["copy_rules"]["max_words"] = 35
    data["copy_rules"]["forbid_question_marks"] = True
    for region in data["anatomy"]["regions"]:
        region["required"] = True
    data["preflight"] = [{"rule": rule, "severity": "fail", "params": {}} for rule in PREFLIGHT_RULES]
    if mutate:
        mutate(data)
    return DesignSystem.model_validate(data)


def make_bundle(mutate: Callable[[dict[str, Any]], None] | None = None, *,
                tagline: str | None = TAGLINE) -> BrandBundle:
    return BrandBundle(brand_id="br_test", brand_name="Example Co", version_id="bv_test", version=1,
                       profile=BrandProfile(name="Example Co", tagline=tagline), design=make_design(mutate),
                       fonts=font_refs(), logos=logo_refs())


def text(part: str, value: str, box: tuple[float, float, float, float], *, role: str | None = None,
         weight: int = 400, size: float = 32, color: str = PAPER, lines: int = 1, **extra: Any) -> TextLayer:
    fields: dict[str, Any] = {
        "part": part, "text_role": role or part, "text": value, "font_family": FAMILY, "font_weight": weight,
        "font_loaded": True, "font_size_px": size, "letter_spacing_em": 0, "text_transform": "none",
        "color": color, "box": Box(x=box[0], y=box[1], w=box[2], h=box[3]), "lines": lines, "overflow": False,
    }
    fields.update(extra)
    return TextLayer(**fields)


def shape(part: str, role: str, box: tuple[float, float, float, float], *, fill: str | None = LEAF,
          stroke: str | None = None, stroke_width: float = 0) -> ShapeLayer:
    return ShapeLayer(part=part, role=role, fill=fill, stroke=stroke, stroke_width=stroke_width, radius=0,
                      box=Box(x=box[0], y=box[1], w=box[2], h=box[3]))


def good_dom() -> DomReport:
    """A page that breaks no rule of ``make_design()``: dark mode, portrait, a hero number."""
    content = WIDTH - 2 * SAFE
    return DomReport(
        width=WIDTH, height=HEIGHT, background=INK, mode="dark", size_key="linkedin_portrait",
        texts=[
            text("series_label", "Field notes", (SAFE, 140, content, 30), role="label", weight=600, size=26,
                 text_transform="uppercase"),
            text("headline", "Teams ship 68% faster with small batches", (SAFE, 220, content, 270), weight=700,
                 size=92, lines=3, highlight_runs=[HighlightRun(text="68% faster", color=SIGNAL)]),
            text("hero_number", "68%", (SAFE, 560, 400, 200), weight=700, size=180, color=SIGNAL),
            text("caption", "of teams ship faster in small batches", (SAFE, 780, content, 40)),
            text("footer", "Source: Example Survey 2024 · Data: n=1,200", (SAFE, 1260, content, 30), size=22),
        ],
        shapes=[shape("bar", "data_mark", (SAFE, 860, 300, 60))],
        images=[ImageLayer(part="logo", file_id="f_logo_dark", box=Box(x=432, y=SAFE, w=216, h=54),
                           natural_ratio=4.0)],
    )


def good_spec() -> SlideSpec:
    return SlideSpec.model_validate({
        "series_label": "Field notes", "headline": "Teams ship 68% faster with small batches",
        "highlight": ["68% faster"],
        "visual": {"type": "hero_number", "value": "68%", "caption": "of teams ship faster in small batches"},
        "footer": {"source": "Example Survey 2024", "basis": "n=1,200"},
    })


def make_png(width: int = WIDTH, height: int = HEIGHT, ground: str = INK,
             rects: list[tuple[tuple[float, float, float, float], str]] | None = None) -> bytes:
    """A flat PNG: the ground plus filled boxes ``((x, y, w, h), colour)``."""
    image = Image.new("RGB", (width, height), ground)
    draw = ImageDraw.Draw(image)
    for (x, y, w, h), colour in rects or []:
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def good_png() -> bytes:
    """The ground, a block of text colour, the data mark, and a logo in colours of its own."""
    return make_png(rects=[((SAFE, 240, 700, 120), PAPER), ((SAFE, 860, 300, 60), LEAF),
                           ((432, SAFE, 216, 54), OFF_PALETTE)])


def context(**fields: Any) -> PreflightContext:
    return PreflightContext(**{"source_texts": list(SOURCES), "kind": "image", **fields})


def run(bundle: BrandBundle | None = None, dom: DomReport | None = None, *, png: bytes | None = None,
        spec: SlideSpec | None = None, ctx: PreflightContext | None = None) -> PreflightReport:
    still = RenderedStill(png=png if png is not None else good_png(), html="<html></html>", dom=dom or good_dom())
    return run_preflight(bundle or make_bundle(), spec or good_spec(), still, ctx or context())


def result(report: PreflightReport, rule: str) -> RuleResult:
    found = [item for item in report.results if item.rule == rule]
    assert len(found) == 1, f"expected one result for {rule}, got {len(found)}"
    return found[0]


def layer(dom: DomReport, part: str) -> TextLayer:
    return next(item for item in dom.texts if item.part == part)
