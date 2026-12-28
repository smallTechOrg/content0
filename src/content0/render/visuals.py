"""Per visual type: the view model built from a ``Visual`` spec, its motion parts, and sample specs.

Everything here is structure. Colours are named by role, fonts by text role, and sizes come from the text
roles of the design system; nothing about any brand lives in this file.

Names used in the page (``data-part``), also what the motion prompt and the preset address:

=============  ==========================================================================================
anatomy        ``logo``, ``series_label``, ``headline``, ``footer``, ``page_indicator``
hero_number    ``value``, ``caption``
stat_rows      ``stat_value``, ``stat_dots``, ``stat_caption`` (one item per row), ``rule``
compare_bars   ``card``, ``bar_label``, ``bar``, ``bar_value`` (one item per bar), ``arrow``, ``axis``
ranked_bars    ``bar_label``, ``bar``, ``bar_value`` (one item per bar)
steps          ``step_number``, ``step_title``, ``step_detail`` (one item per step), ``rule``
quote          ``quote_mark``, ``quote``, ``attribution``
=============  ==========================================================================================

``data-item`` counts from 1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import DesignSystem, TextRole
from content0.contracts.render import OutlinePart
from content0.contracts.specs import (
    CompareBarsVisual,
    Footer,
    HeroNumberVisual,
    ImageSpec,
    QuoteVisual,
    RankedBarsVisual,
    SlideSpec,
    StatRowsVisual,
    StepsVisual,
)
from content0.design.defaults import resolve_text_role, visual_options

# When a display role is not defined by the design system it inherits the typography of its fallback role;
# its size is then this multiple of the fallback's size (start, min), because a hero number set at headline
# size is not a hero. A role the design system defines is used exactly as given.
_DERIVED_SCALE: dict[str, tuple[float, float]] = {
    "hero_number": (3.2, 1.6),
    "stat_number": (1.0, 1.0),
    "quote": (0.8, 0.75),
    "step_number": (2.0, 1.5),
    "caption": (1.0, 1.0),
    "axis": (0.85, 0.9),
}
_DERIVED_MAX_LINES: dict[str, int] = {"hero_number": 2, "stat_number": 1, "quote": 8, "step_number": 1}


@dataclass
class TextStyle:
    """A text role resolved to pixels for one canvas."""

    role: str
    family: str
    weight: int
    style: str
    tracking_em: float
    case: str
    line_height: float
    start_px: float
    min_px: float
    max_lines: int

    @property
    def transform(self) -> str:
        return {"upper": "uppercase", "title": "capitalize"}.get(self.case, "none")


@dataclass
class TextItem:
    """One text layer of the page."""

    part: str                    # data-part (motion)
    layer: str                   # the anatomy part reported in the DOM report
    style: TextStyle
    text: str
    color: str                   # colour role
    kind: str = "text"           # motion kind: text | number
    item: int | None = None
    scale: float = 1.0           # layout factor on the role's size
    max_lines: int | None = None
    nowrap: bool = False
    segments: list[dict[str, Any]] = field(default_factory=list)

    @property
    def start(self) -> float:
        return round(self.style.start_px * self.scale, 2)

    @property
    def min(self) -> float:
        return round(min(self.style.min_px * self.scale, self.style.start_px * self.scale), 2)

    @property
    def lines(self) -> int:
        return self.max_lines if self.max_lines is not None else self.style.max_lines

    @property
    def parts(self) -> list[dict[str, Any]]:
        return self.segments or [{"text": self.text, "hl": False}]


class Typography:
    """Resolves text roles and text colours for one design system, canvas and mode."""

    def __init__(self, design: DesignSystem, short_side: int, mode: str,
                 families: dict[str, str] | None = None) -> None:
        self.design = design
        self.short = short_side
        self.mode = mode
        self.families = families or {}      # family named by a role -> the family really used
        self._cache: dict[str, TextStyle] = {}

    def style(self, role: str) -> TextStyle:
        if role in self._cache:
            return self._cache[role]
        found: TextRole | None = resolve_text_role(self.design, role)
        if found is None:
            raise ValueError(f"the design system defines no text role for {role}")
        derived = role not in self.design.text_roles
        start_k, min_k = _DERIVED_SCALE.get(role, (1.0, 1.0)) if derived else (1.0, 1.0)
        max_lines = _DERIVED_MAX_LINES.get(role, found.max_lines) if derived else found.max_lines
        style = TextStyle(role=role, family=self.families.get(found.family, found.family),
                          weight=found.weight, style=found.style,
                          tracking_em=found.tracking_em, case=found.case, line_height=found.line_height,
                          start_px=found.size.start * self.short * start_k,
                          min_px=found.size.min * self.short * min_k, max_lines=max_lines)
        self._cache[role] = style
        return style

    def color(self, wanted: str, text_role: str) -> str:
        """The colour role a text layer may use: a role the brand reserves for other text roles in this
        mode (``text_color_min_role``) falls back to ``text``."""
        for rule in self.design.color_rules:
            if (rule.kind == "text_color_min_role" and rule.role == wanted and self.mode in rule.modes
                    and text_role not in rule.text_roles):
                return "text"
        return wanted

    def text(self, part: str, role: str, text: str, color: str, **extra: Any) -> TextItem:
        return TextItem(part=part, layer=extra.pop("layer", "hero_visual"), style=self.style(role), text=text,
                        color=self.color(color, role), **extra)


def highlight_segments(headline: str, phrases: list[str], limit: int) -> list[dict[str, Any]]:
    """Split a headline into plain and highlighted runs. Phrases are matched case-insensitively, first
    occurrence, never overlapping; phrases that do not occur are ignored; at most ``limit`` are marked."""
    spans: list[tuple[int, int]] = []
    lowered = headline.casefold()
    for phrase in phrases:
        wanted = phrase.strip().casefold()
        if not wanted or len(spans) >= limit:
            continue
        at = lowered.find(wanted)
        while at != -1 and any(at < end and start < at + len(wanted) for start, end in spans):
            at = lowered.find(wanted, at + 1)
        if at != -1 and len(lowered) == len(headline):
            spans.append((at, at + len(wanted)))
    segments: list[dict[str, Any]] = []
    cursor = 0
    for start, end in sorted(spans):
        if start > cursor:
            segments.append({"text": headline[cursor:start], "hl": False})
        segments.append({"text": headline[start:end], "hl": True})
        cursor = end
    if cursor < len(headline):
        segments.append({"text": headline[cursor:], "hl": False})
    return segments or [{"text": headline, "hl": False}]


def footer_text(template: str | None, missing_text: str | None, footer: Footer) -> str:
    """The footer line: the template filled with what was given; the brand's wording when no source was
    given. A template segment whose value is absent is dropped; nothing is ever invented."""
    source = (footer.source or "").strip()
    basis = (footer.basis or "").strip()
    if not source:
        return (missing_text or "").strip()
    values = {"source": source, "basis": basis}
    if not template:
        return " · ".join(v for v in (source, basis) if v)
    kept: list[str] = []
    for piece in _split_keep(template):
        names = [name for name in values if "{" + name + "}" in piece["text"]]
        if any(not values[name] for name in names):
            continue
        text = piece["text"]
        for name in names:
            text = text.replace("{" + name + "}", values[name])
        kept.append((piece["sep"] if kept else "") + text)
    return "".join(kept).strip()


_SEPARATORS = (" · ", " | ", " • ", " — ", " – ", "; ", " / ")


def _split_keep(template: str) -> list[dict[str, str]]:
    pieces = [{"sep": "", "text": template}]
    for sep in _SEPARATORS:
        split: list[dict[str, str]] = []
        for piece in pieces:
            chunks = piece["text"].split(sep)
            split.append({"sep": piece["sep"], "text": chunks[0]})
            split.extend({"sep": sep, "text": chunk} for chunk in chunks[1:])
        pieces = split
    return pieces


def _percent(value: float, top: float) -> float:
    if top <= 0:
        return 0.0
    return round(max(0.0, min(100.0, value / top * 100.0)), 3)


# The share of the content width a bar can take at most: the whole width when stacked, the visual's column
# when the canvas is split in two.
_BAR_ROOM = {"stack": 1.0, "split": 0.55}
_SHARE_HEADROOM = 0.8        # aim below the limit: the measured share includes anti-aliased edges


def _track_cap(design: DesignSystem, bars: list[dict[str, Any]], flow: str,
               canvas: tuple[int, int] | None) -> float | None:
    """The tallest a bar may be (px) so that marks in a colour with an area limit (a ``max_area_share``
    colour rule) stay inside it at this canvas size; None when no bar uses such a colour."""
    if canvas is None:
        return None
    width, height = canvas
    room = max(1.0, (width - 2 * design.margins.safe_px) * _BAR_ROOM.get(flow, 1.0))
    caps = []
    for rule in design.color_rules:
        if rule.kind != "max_area_share":
            continue
        length = sum(bar["percent"] for bar in bars if bar["role"] in rule.roles) / 100 * room
        if length > 0:
            caps.append(_SHARE_HEADROOM * rule.max_share * width * height / length)
    return round(min(caps), 1) if caps else None


def build_visual(design: DesignSystem, typo: Typography, slide: SlideSpec, *, flow: str,
                 align: str, canvas: tuple[int, int] | None = None) -> dict[str, Any]:
    """The view model of a slide's hero visual for the template ``visuals/<type>.html.j2``. ``canvas`` is
    the size in pixels; with it, bars in a colour that has an area limit are kept inside that limit."""
    visual = slide.visual
    options = visual_options(design, visual.type)
    view: dict[str, Any] = {"type": visual.type, "align": align, "options": options}
    if isinstance(visual, HeroNumberVisual):
        lines = int(options.get("caption_lines", 1))
        long_value = len(visual.value.strip()) > 9 and " " in visual.value.strip()
        view["value"] = typo.text("value", "hero_number", visual.value, "highlight", kind="number",
                                  max_lines=2 if long_value else 1, nowrap=not long_value)
        view["caption"] = (typo.text("caption", "caption", visual.caption, "text", max_lines=max(lines, 1),
                                     scale=1.25)
                           if visual.caption.strip() and lines > 0 else None)
    elif isinstance(visual, StatRowsVisual):
        dots = int(options.get("dots", 5))
        many = len(visual.rows) > 3
        rows = []
        for index, row in enumerate(visual.rows, start=1):
            filled = max(0, min(dots, round(row.percent / 100 * dots)))
            rows.append({
                "item": index,
                "value": typo.text("stat_value", "stat_number", row.value, "highlight", kind="number",
                                   item=index, nowrap=True, max_lines=1, scale=0.8 if many else 1.0),
                "dots": [position < filled for position in range(dots)],
                "caption": (typo.text("stat_caption", "caption", row.caption, "text", item=index, max_lines=3)
                            if row.caption.strip() else None),
            })
        view["rows"] = rows
    elif isinstance(visual, CompareBarsVisual):
        allowed_roles = list(options.get("changed_roles") or ["highlight"])
        changed_role = visual.changed_role if visual.changed_role in allowed_roles else allowed_roles[0]
        unchanged_role = str(options.get("unchanged_role") or "neutral_mark")
        top = max((abs(bar.value) for bar in visual.bars), default=0)
        bars = []
        for index, bar in enumerate(visual.bars, start=1):
            changed = visual.moved and index - 1 == visual.changed_index
            bars.append({
                "item": index,
                "role": changed_role if changed else unchanged_role,
                "percent": _percent(abs(bar.value), top),
                "label": typo.text("bar_label", "caption", bar.label, "text", item=index, max_lines=2),
                "value": typo.text("bar_value", "stat_number", bar.value_text, "text", kind="number",
                                   item=index, nowrap=True, max_lines=1, scale=0.62),
            })
        view["bars"] = bars
        view["track_cap"] = _track_cap(design, bars, flow, canvas)
        view["card"] = bool(options.get("card", True))
        view["labels"] = str(options.get("labels", "above"))
        low, high = sorted(bar["percent"] for bar in bars)
        show_arrow = bool(options.get("dashed_arrow_if_moved", True)) and visual.moved and high - low >= 4
        other = bars[1 - visual.changed_index]["percent"] if len(bars) == 2 else 0.0
        changed_percent = bars[visual.changed_index]["percent"] if len(bars) == 2 else 0.0
        view["arrow"] = ({"from": low, "width": round(high - low, 3), "forward": changed_percent >= other}
                         if show_arrow else None)
        axis = (visual.axis_label or "").strip()
        view["axis"] = (typo.text("axis", "axis", axis, "muted_text", max_lines=2)
                        if axis and options.get("axis", "below") != "none" else None)
    elif isinstance(visual, RankedBarsVisual):
        order = list(range(len(visual.bars)))
        sort = options.get("sort", "desc")
        if sort in ("desc", "asc"):
            order.sort(key=lambda i: visual.bars[i].value, reverse=sort == "desc")
        top = max((abs(bar.value) for bar in visual.bars), default=0)
        highlight_key = bool(options.get("highlight_key", True))
        longest = max(len(bar.label) for bar in visual.bars)
        dense = len(visual.bars) > 6
        bars = []
        for position, source_index in enumerate(order, start=1):
            bar = visual.bars[source_index]
            key = highlight_key and source_index == visual.key_index
            bars.append({
                "item": position,
                "key": key,
                "role": "highlight" if key else "neutral_mark",
                "percent": _percent(abs(bar.value), top),
                "label": typo.text("bar_label", "caption", bar.label, "text", item=position, max_lines=2),
                "value": typo.text("bar_value", "stat_number", bar.value_text,
                                   "highlight" if key else "text", kind="number", item=position, nowrap=True,
                                   max_lines=1, scale=0.36 if dense else 0.44),
            })
        view["bars"] = bars
        view["labels"] = "above" if longest > (14 if flow == "split" else 24) else "side"
    elif isinstance(visual, StepsVisual):
        numbered = bool(options.get("numbered", True))
        steps = []
        for index, step in enumerate(visual.steps, start=1):
            detail = (step.detail or "").strip()
            steps.append({
                "item": index,
                "number": (typo.text("step_number", "step_number", f"{index:02d}", "highlight", kind="number",
                                     item=index, nowrap=True, max_lines=1) if numbered else None),
                "title": typo.text("step_title", "body", step.title, "text", item=index, max_lines=2,
                                   scale=1.2),
                "detail": (typo.text("step_detail", "caption", detail, "muted_text", item=index, max_lines=3)
                           if detail else None),
            })
        view["steps"] = steps
        view["rule_between"] = bool(options.get("rule_between", True))
    elif isinstance(visual, QuoteVisual):
        attribution = (visual.attribution or "").strip()
        view["quote"] = typo.text("quote", "quote", visual.text, "text")
        view["attribution"] = (typo.text("attribution", "caption", attribution, "muted_text", max_lines=2)
                               if attribution and options.get("attribution", True) else None)
    return view


def visual_parts(slide: SlideSpec) -> list[OutlinePart]:
    """The motion parts of a slide's hero visual, in reading order (independent of any design system)."""
    visual = slide.visual
    if isinstance(visual, HeroNumberVisual):
        parts = [OutlinePart(part="value", kind="number")]
        if visual.caption.strip():
            parts.append(OutlinePart(part="caption", kind="text"))
        return parts
    if isinstance(visual, StatRowsVisual):
        count = len(visual.rows)
        parts = [OutlinePart(part="stat_value", kind="number", items=count),
                 OutlinePart(part="stat_dots", kind="dot_row", items=count)]
        if any(row.caption.strip() for row in visual.rows):
            parts.append(OutlinePart(part="stat_caption", kind="text", items=count))
        if count > 1:
            parts.append(OutlinePart(part="rule", kind="rule", items=count - 1))
        return parts
    if isinstance(visual, CompareBarsVisual):
        parts = [OutlinePart(part="card", kind="card"),
                 OutlinePart(part="bar_label", kind="text", items=2),
                 OutlinePart(part="bar", kind="bar", items=2),
                 OutlinePart(part="bar_value", kind="number", items=2)]
        if visual.moved:
            parts.append(OutlinePart(part="arrow", kind="rule"))
        if (visual.axis_label or "").strip():
            parts.append(OutlinePart(part="axis", kind="text"))
        return parts
    if isinstance(visual, RankedBarsVisual):
        count = len(visual.bars)
        return [OutlinePart(part="bar_label", kind="text", items=count),
                OutlinePart(part="bar", kind="bar", items=count),
                OutlinePart(part="bar_value", kind="number", items=count)]
    if isinstance(visual, StepsVisual):
        count = len(visual.steps)
        parts = [OutlinePart(part="step_number", kind="number", items=count),
                 OutlinePart(part="step_title", kind="text", items=count)]
        if any((step.detail or "").strip() for step in visual.steps):
            parts.append(OutlinePart(part="step_detail", kind="text", items=count))
        if count > 1:
            parts.append(OutlinePart(part="rule", kind="rule", items=count - 1))
        return parts
    parts = [OutlinePart(part="quote_mark", kind="rule"), OutlinePart(part="quote", kind="text")]
    if isinstance(visual, QuoteVisual) and (visual.attribution or "").strip():
        parts.append(OutlinePart(part="attribution", kind="text"))
    return parts


def _clamp(value: int, low: Any, high: Any) -> int:
    return max(int(low), min(int(high), value))


def sample_spec(bundle: BrandBundle, visual_type: str) -> ImageSpec:
    """Neutral placeholder content for previews (built from the profile's name and series; no claims)."""
    design = bundle.design
    options = visual_options(design, visual_type)
    name = (bundle.profile.name or bundle.brand_name or "Brand").strip()
    label = bundle.profile.series[0].label if bundle.profile.series else "Preview"
    headline = f"A sample headline for {name}"[:140]
    region = design.region("headline")
    bounds = region.highlight if region is not None else None
    wanted = 1 if bounds is None else max(bounds.min, min(bounds.max, 1))
    highlight = ["sample headline"] if wanted >= 1 else []
    visual: dict[str, Any]
    if visual_type == "hero_number":
        visual = {"type": "hero_number", "value": "00%", "caption": "Placeholder figure for the preview"}
    elif visual_type == "stat_rows":
        count = _clamp(3, options["min_rows"], options["max_rows"])
        shares = [80, 60, 40, 20, 100, 0]
        visual = {"type": "stat_rows", "rows": [
            {"value": f"{shares[i]}%", "percent": shares[i], "caption": f"Placeholder figure {i + 1}"}
            for i in range(count)]}
    elif visual_type == "compare_bars":
        roles = list(options.get("changed_roles") or ["highlight"])
        visual = {"type": "compare_bars", "changed_index": 1, "changed_role": roles[0], "moved": True,
                  "axis_label": "Placeholder values", "bars": [
                      {"label": "Before", "value_text": "40", "value": 40},
                      {"label": "After", "value_text": "80", "value": 80}]}
    elif visual_type == "ranked_bars":
        count = _clamp(4, options["min_bars"], options["max_bars"])
        visual = {"type": "ranked_bars", "key_index": 0, "bars": [
            {"label": f"Item {i + 1}", "value_text": str(100 - i * 15), "value": 100 - i * 15}
            for i in range(count)]}
    elif visual_type == "steps":
        count = _clamp(3, options["min_steps"], options["max_steps"])
        visual = {"type": "steps", "steps": [
            {"title": f"Step {i + 1}", "detail": "Placeholder detail for the preview"} for i in range(count)]}
    elif visual_type == "quote":
        visual = {"type": "quote", "text": "A placeholder sentence that shows how a quote is set.",
                  "attribution": name if options.get("attribution", True) else None}
    else:
        raise ValueError(f"unknown visual type: {visual_type}")
    return SlideSpec.model_validate({"series_label": label[:40], "headline": headline, "highlight": highlight,
                                     "visual": visual, "footer": {"source": None, "basis": None}})
