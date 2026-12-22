"""``build_document``: the HTML page of one or more slides, from the design system. (Slice P1-C.)

The page is built only from the bundle: colours by role, fonts by text role, sizes and margins, the anatomy.
All text passes through Jinja2 autoescape. Fonts and logos are referenced as
``https://render.invalid/font/<file_id>`` and ``https://render.invalid/logo/<file_id>``; the engine answers
those from the tenant's files and nothing else is reachable.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from content0.contracts.brand import BrandBundle, FontRef, LogoRef
from content0.contracts.design_system import DesignSystem, Region, Size
from content0.contracts.specs import SlideSpec
from content0.design.color import is_hex
from content0.design.defaults import resolve_color_roles, resolve_text_role
from content0.errors import FontMissing, RenderError
from content0.render.video import Timeline, timeline_css
from content0.render.visuals import TextItem, Typography, build_visual, footer_text, highlight_segments

RENDER_ORIGIN = "https://render.invalid"
PAGE_URL = f"{RENDER_ORIGIN}/page"
_HERE = Path(__file__).resolve().parent
_BODY_SLOTS = ("upper", "middle", "lower")
_REQUIRED_COLORS = ("ground", "text", "highlight")
_ALL_TEXT_ROLES = ("headline", "label", "body", "footer", "caption", "hero_number", "stat_number",
                   "step_number", "axis", "quote")
HEADLINE_MAX_SHARE = 0.42     # stack flow: the headline may take this share of the height inside the margins


def font_url(file_id: str) -> str:
    return f"{RENDER_ORIGIN}/font/{file_id}"


def logo_url(file_id: str) -> str:
    return f"{RENDER_ORIGIN}/logo/{file_id}"


@dataclass(frozen=True)
class VideoPlan:
    timeline: Timeline
    motion_css: str
    transition: str = "fade"
    count_up: bool = True
    speed: float = 1.0


@lru_cache(maxsize=1)
def _html_env() -> Environment:
    return Environment(loader=FileSystemLoader(str(_HERE / "templates")),
                       autoescape=select_autoescape(default=True, default_for_string=True),
                       trim_blocks=False, lstrip_blocks=False)


@lru_cache(maxsize=1)
def _css_env() -> Environment:
    # The stylesheet takes only numbers, validated hex colours and CSS-escaped family names.
    return Environment(loader=FileSystemLoader(str(_HERE / "templates")), autoescape=False)  # noqa: S701


@lru_cache(maxsize=1)
def fit_script() -> tuple[str, str]:
    """The in-page fitting script and the base64 SHA-256 the page's content security policy allows."""
    source = (_HERE / "js" / "fit.js").read_text(encoding="utf-8")
    digest = base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")
    return source, digest


@lru_cache(maxsize=1)
def motion_script() -> tuple[str, str]:
    """The video pages' count-up and playback script and its base64 SHA-256 (Phase 3, P3-B)."""
    source = (_HERE / "js" / "motion.js").read_text(encoding="utf-8")
    digest = base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")
    return source, digest


@lru_cache(maxsize=1)
def collect_script() -> str:
    return (_HERE / "js" / "collect.js").read_text(encoding="utf-8")


def css_string(value: str) -> str:
    """A CSS string literal that cannot end the string or the style element."""
    out = []
    for ch in value:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ch in "<>&" or ord(ch) < 32 or ord(ch) == 127:
            out.append(f"\\{ord(ch):x} ")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def resolve_mode(design: DesignSystem, mode: str | None) -> str:
    """The given mode, else the default mode, else the first mode listed."""
    if mode:
        if mode not in design.modes:
            raise RenderError(f"This brand has no colour mode called {mode}.")
        return mode
    if design.default_mode and design.default_mode in design.modes:
        return design.default_mode
    for key in design.modes:
        return key
    raise RenderError("This brand has no colour mode, so nothing can be rendered.",
                      hint="Add a palette and at least one mode to the design system.")


def resolve_size(design: DesignSystem, size_key: str) -> Size:
    size = design.size(size_key)
    if size is None:
        raise RenderError(f"This brand has no size called {size_key}.")
    return size


def resolve_families(bundle: BrandBundle) -> dict[str, str]:
    """Family named by a text role -> the family used. Raises ``FontMissing`` for a family with no font
    file when the policy is ``fail``; with ``fallback`` the fallback family stands in when it has a file."""
    design = bundle.design
    have = {ref.family.casefold() for ref in bundle.fonts}
    mapping: dict[str, str] = {}
    for role in _ALL_TEXT_ROLES:
        found = resolve_text_role(design, role)
        if found is None or found.family in mapping:
            continue
        family = found.family
        if family.casefold() in have:
            mapping[family] = family
            continue
        fallback = design.fonts.fallback_family
        if design.fonts.on_missing == "fallback" and fallback and fallback.casefold() in have:
            mapping[family] = fallback
            continue
        if design.fonts.on_missing == "fail" or not family:
            raise FontMissing(family or "A font family")
        mapping[family] = family
    return mapping


def used_file_ids(bundle: BrandBundle) -> tuple[dict[str, FontRef], dict[str, LogoRef]]:
    """The font and logo files a page of this bundle may ask for."""
    return ({ref.file_id: ref for ref in bundle.fonts}, {ref.file_id: ref for ref in bundle.logos.values()})


def _font_faces(bundle: BrandBundle, families: dict[str, str]) -> list[dict[str, Any]]:
    wanted = {family.casefold(): family for family in families.values()}
    faces = []
    for ref in bundle.fonts:
        family = wanted.get(ref.family.casefold())
        if family is None:
            continue
        low, high = sorted((int(ref.weight_min), int(ref.weight_max)))
        faces.append({"family_css": css_string(family), "url": font_url(_safe_id(ref.file_id)),
                      "weight": str(low) if low == high else f"{low} {high}",
                      "style": "italic" if ref.style == "italic" else "normal"})
    return faces


def _safe_id(file_id: str) -> str:
    if not file_id or any(not (ch.isalnum() or ch in "_-") for ch in file_id):
        raise RenderError("A font or logo file has an id that cannot be used in a page.")
    return file_id


def _num(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _css(design: DesignSystem, size: Size, colors: dict[str, str], typo: Typography,
         faces: list[dict[str, Any]]) -> str:
    short = min(size.width, size.height)
    gutter = design.margins.gutter_px
    roles = []
    for role in _ALL_TEXT_ROLES:
        if resolve_text_role(design, role) is None:
            continue
        style = typo.style(role)
        roles.append({"role": role, "family_css": css_string(style.family), "weight": int(style.weight),
                      "style": "italic" if style.style == "italic" else "normal",
                      "tracking_em": _num(style.tracking_em), "transform": style.transform,
                      "line_height": _num(style.line_height)})
    shapes = design.shapes
    return _css_env().get_template("render.css.j2").render(
        width=size.width, height=size.height, short=short, safe=design.margins.safe_px, gutter=gutter,
        slot_gap=_num(gutter + short * 0.014), part_gap=_num(max(gutter * 0.5, short * 0.01)),
        col_gap=_num(max(gutter * 2, short * 0.05)),
        rule_w=_num(shapes.rule_width_px), bar_r=_num(shapes.bar_radius_px),
        card_bw=_num(shapes.card.border_width_px), card_r=_num(shapes.card.radius_px),
        dot=_num(shapes.dot.size_ratio * short), dot_r="50%" if shapes.dot.shape == "circle" else "0",
        colors=colors, font_faces=faces, roles=roles,
    )


def _logo_view(region: Region, logo: LogoRef, size: Size, design: DesignSystem) -> dict[str, Any]:
    short = min(size.width, size.height)
    safe = design.margins.safe_px
    height = max((region.height_ratio or 0.05) * short, float(region.min_height_px or 0))
    ratio = logo.width / logo.height if logo.width > 0 and logo.height > 0 else 1.0
    width = height * ratio
    room = size.width - 2 * safe
    if width > room > 0:
        width, height = room, room / ratio
    clear = (region.clear_space_ratio or 0) * height
    outer = max(0.0, clear - safe)
    inner = max(0.0, clear - max(design.margins.gutter_px * 0.5, short * 0.01))
    return {"part": "logo", "align": region.align, "file_id": _safe_id(logo.file_id),
            "url": logo_url(_safe_id(logo.file_id)), "width": _num(width), "height": _num(height),
            "clear_top": _num(outer if region.slot == "top" else inner),
            "clear_bottom": _num(outer if region.slot == "bottom" else inner), "clear_x": _num(outer)}


WORDMARK_ROLE = "headline"


def _wordmark_view(region: Region, name: str, size: Size, typo: Typography) -> dict[str, Any] | None:
    """The brand name as text in the logo's place, while no logo is uploaded for this ground (A132): the
    headline role's family and weight, the text colour, about as tall as the logo would be, one line."""
    text = " ".join(name.split())
    if not text:
        return None
    short = min(size.width, size.height)
    height = max((region.height_ratio or 0.05) * short, float(region.min_height_px or 0))
    style = replace(typo.style(WORDMARK_ROLE), start_px=height * 0.8, min_px=height * 0.4, max_lines=1)
    item = TextItem(part="logo", layer="logo", style=style, text=text, color="text", kind="logo", max_lines=1)
    return {"part": "wordmark", "align": region.align, "text": item}


def _text_region(region: Region, item: TextItem) -> dict[str, Any]:
    return {"part": region.part, "align": region.align, "text": item}


def _slide_view(bundle: BrandBundle, slide: SlideSpec, size: Size, mode: str, typo: Typography, *,
                scene: int, page: tuple[int, int] | None, t0: int) -> dict[str, Any]:
    design = bundle.design
    logo = bundle.logos.get(design.modes[mode].logo_ground)
    slots: dict[str, list[dict[str, Any]]] = {}
    regions = list(design.anatomy.regions)
    if page is not None and design.anatomy.carousel.page_indicator and design.region("page_indicator") is None:
        regions.append(Region(part="page_indicator", slot="bottom", align="right", required=False))
    for region in regions:
        view: dict[str, Any] | None = None
        if region.part == "logo":
            if logo is not None:
                view = _logo_view(region, logo, size, design)
            else:
                view = _wordmark_view(region, bundle.brand_name, size, typo)
        elif region.part == "series_label":
            if slide.series_label.strip():
                role = region.text_role or "label"
                view = _text_region(region, typo.text("series_label", role, slide.series_label.strip(),
                                                      "muted_text", layer="series_label", max_lines=1))
        elif region.part == "headline":
            role = region.text_role or "headline"
            bounds = region.highlight
            segments = highlight_segments(slide.headline, slide.highlight, bounds.max if bounds else 0)
            color = typo.color(bounds.role if bounds else "highlight", role)
            for segment in segments:
                segment["color"] = color
            lines = min(region.max_lines or 99, typo.style(role).max_lines)
            view = _text_region(region, typo.text("headline", role, slide.headline, "text", layer="headline",
                                                  max_lines=lines, segments=segments))
        elif region.part == "hero_visual":
            view = {"part": "hero_visual", "align": region.align,
                    "visual": build_visual(design, typo, slide, flow=size.flow, align=region.align,
                                           canvas=(size.width, size.height))}
        elif region.part == "footer":
            text = footer_text(region.template, region.missing_text, slide.footer)
            if text:
                role = region.text_role or "footer"
                view = _text_region(region, typo.text("footer", role, text, "muted_text", layer="footer"))
        elif region.part == "page_indicator":
            if page is not None and design.anatomy.carousel.page_indicator:
                role = region.text_role or "footer"
                view = _text_region(region, typo.text("page_indicator", role, f"{page[0]} / {page[1]}",
                                                      "muted_text", layer="page_indicator", max_lines=1,
                                                      nowrap=True))
        if view is not None:
            slots.setdefault(region.slot, []).append(view)

    def is_row(items: list[dict[str, Any]]) -> bool:
        aligns = [item["align"] for item in items]
        return len(items) > 1 and len(set(aligns)) == len(aligns)

    body_regions = [(slot, item) for slot in _BODY_SLOTS for item in slots.get(slot, [])]
    inner_height = size.height - 2 * design.margins.safe_px
    return {
        "scene": scene, "t0": t0, "flow": size.flow,
        "headline_max": _num(inner_height * HEADLINE_MAX_SHARE) if size.flow == "stack" else "0",
        "top": slots.get("top", []), "top_row": is_row(slots.get("top", [])),
        "bottom": slots.get("bottom", []), "bottom_row": is_row(slots.get("bottom", [])),
        "body_slots": [{"name": slot, "regions": slots[slot],
                        "has_visual": any(item["part"] == "hero_visual" for item in slots[slot])}
                       for slot in _BODY_SLOTS if slots.get(slot)],
        "text_col": [item for _, item in body_regions if item["part"] != "hero_visual"],
        "visual_col": [item for _, item in body_regions if item["part"] == "hero_visual"],
    }


def build_page(bundle: BrandBundle, slides: list[SlideSpec], size_key: str, mode: str | None, *,
               pages: list[tuple[int, int]] | None = None, video: VideoPlan | None = None) -> str:
    """The page of ``slides``. ``pages`` gives each slide its (number, total) for the carousel page
    indicator; ``video`` stacks the slides as scenes on one canvas and adds the timeline and the motion."""
    design = bundle.design
    mode_key = resolve_mode(design, mode)
    size = resolve_size(design, size_key)
    colors = resolve_color_roles(design, mode_key)
    missing = [role for role in _REQUIRED_COLORS if role not in colors]
    if missing or any(not is_hex(value) for value in colors.values()):
        raise RenderError("This brand's colours are incomplete: " + ", ".join(missing or ["a palette value"]) + ".")
    families = resolve_families(bundle)
    typo = Typography(design, min(size.width, size.height), mode_key, families)
    try:
        views = [
            _slide_view(bundle, slide, size, mode_key, typo, scene=index,
                        page=pages[index] if pages else None,
                        t0=video.timeline.scenes[index].start_ms if video else 0)
            for index, slide in enumerate(slides)
        ]
        css = _css(design, size, colors, typo, _font_faces(bundle, families))
    except ValueError as exc:
        raise RenderError(f"This brand's design system cannot be rendered: {exc}.") from exc
    fit_js, fit_hash = fit_script()
    video_view = None
    if video is not None:
        motion_js, motion_hash = motion_script()
        video_view = {"timeline_css": timeline_css(video.timeline, video.transition), "motion_css": video.motion_css,
                      "motion_js": motion_js, "motion_hash": motion_hash, "count_up": video.count_up,
                      "speed": f"{video.speed:g}"}
    return _html_env().get_template("base.html.j2").render(
        lang=bundle.profile.language or "en", mode=mode_key, size_key=size.key, title=bundle.brand_name,
        css=css, slides=views, fit_js=fit_js, fit_hash=fit_hash, video=video_view,
    )


def build_document(bundle: BrandBundle, slides: list[SlideSpec], size_key: str, mode: str) -> str:
    """The HTML page of one or more slides, one under the other, each the exact size of ``size_key``."""
    return build_page(bundle, slides, size_key, mode)
