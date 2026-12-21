"""What every rule shares: the check context, outcomes, and how a measured layer maps to the anatomy."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from PIL import Image, ImageDraw

from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import ANATOMY_PARTS, DesignSystem, PreflightRuleConfig, Size
from content0.contracts.preflight import PreflightContext
from content0.contracts.render import Box, DomReport, ImageLayer, RenderedStill, ShapeLayer, TextLayer
from content0.contracts.specs import SlideSpec
from content0.design.color import RGB, css_to_hex, to_hex
from content0.design.defaults import resolve_color_roles

# data-part values that describe the page itself, not a region of the anatomy
STRUCTURAL_PARTS = frozenset({"scene", "canvas", "background", "ground", "slide", "page", "root"})
_PART_SEPARATORS = "._:/"
_SAMPLE_LONG_SIDE = 600


class Skip(Exception):
    """The rule cannot be evaluated; the reason is shown."""

    def __init__(self, reason: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.details = details or {}


@dataclass
class Outcome:
    ok: bool
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    warn_only: bool = False      # a finding that is never worse than a warning, whatever the rule's severity


def verdict(problems: list[str], passed: str, details: dict[str, Any] | None = None, *,
            note: str | None = None) -> Outcome:
    """Pass with ``passed`` (plus an optional note) when there is no problem, else fail naming them."""
    info = dict(details or {})
    if problems:
        info["problems"] = problems
        shown = "; ".join(problems[:3])
        more = f" (and {len(problems) - 3} more)" if len(problems) > 3 else ""
        return Outcome(False, f"{shown}{more}.", info)
    if note:
        info["note"] = note
        return Outcome(True, f"{passed} {note}", info)
    return Outcome(True, passed, info)


def normalize_part(part: str) -> str:
    return part.strip().lower().replace("-", "_")


def region_of(part: str) -> str | None:
    """The anatomy part a ``data-part`` belongs to.

    An anatomy part name, or one followed by a separator (``footer.source``), is that part. A structural
    part is none. Anything else is a piece of the hero visual (numbers, bars, rows, captions, cards).
    """
    name = normalize_part(part)
    if name in STRUCTURAL_PARTS:
        return None
    for anatomy_part in sorted(ANATOMY_PARTS, key=len, reverse=True):
        if name == anatomy_part:
            return anatomy_part
        if name.startswith(anatomy_part) and name[len(anatomy_part)] in _PART_SEPARATORS + "_":
            return anatomy_part
    return "hero_visual"


def hex_or_none(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return css_to_hex(value)
    except ValueError:
        return None


def box_dict(box: Box) -> dict[str, float]:
    return {"x": round(box.x, 2), "y": round(box.y, 2), "w": round(box.w, 2), "h": round(box.h, 2)}


def area(box: Box) -> float:
    return max(0.0, box.w) * max(0.0, box.h)


def intersection(a: Box, b: Box) -> float:
    w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    return w * h if w > 0 and h > 0 else 0.0


def contains(outer: Box, inner: Box, slack: float = 0.5) -> bool:
    return (outer.x - slack <= inner.x and outer.y - slack <= inner.y
            and outer.x + outer.w + slack >= inner.x + inner.w
            and outer.y + outer.h + slack >= inner.y + inner.h)


def union(boxes: list[Box]) -> Box:
    left = min(box.x for box in boxes)
    top = min(box.y for box in boxes)
    right = max(box.x + box.w for box in boxes)
    bottom = max(box.y + box.h for box in boxes)
    return Box(x=left, y=top, w=right - left, h=bottom - top)


def shown_text(layer: TextLayer) -> str:
    """The text as displayed: the layer's text with its computed ``text-transform`` applied."""
    transform = layer.text_transform.strip().lower()
    if transform == "uppercase":
        return layer.text.upper()
    if transform == "lowercase":
        return layer.text.lower()
    if transform == "capitalize":
        return " ".join(word[:1].upper() + word[1:] for word in layer.text.split(" "))
    return layer.text


def describe(layer: TextLayer | ShapeLayer | ImageLayer) -> str:
    if isinstance(layer, TextLayer):
        text = " ".join(layer.text.split())
        short = text if len(text) <= 40 else text[:37] + "..."
        return f"{layer.part} text \"{short}\""
    if isinstance(layer, ShapeLayer):
        return f"{layer.part} shape ({layer.role})"
    return f"{layer.part} image"


class Pixels:
    """The PNG, read once. Colour counts are taken on a nearest-neighbour sample (no blending)."""

    def __init__(self, png: bytes) -> None:
        with Image.open(io.BytesIO(png)) as image:
            image.load()
            self.image = image.convert("RGB")
        self.width, self.height = self.image.size

    def colour_counts(self, exclude: list[Box], dom_width: int, dom_height: int) -> tuple[dict[RGB, int], int]:
        """Pixel count per exact colour outside the ``exclude`` boxes (page coordinates), and the number of
        sampled pixels of the whole canvas."""
        step = max(1, math.ceil(max(self.width, self.height) / _SAMPLE_LONG_SIDE))
        sample = self.image
        if step > 1:
            sample = self.image.resize((max(1, self.width // step), max(1, self.height // step)),
                                       Image.Resampling.NEAREST)
        mask = Image.new("L", sample.size, 255)
        draw = ImageDraw.Draw(mask)
        scale_x = sample.width / max(1, dom_width)
        scale_y = sample.height / max(1, dom_height)
        for box in exclude:
            draw.rectangle((math.floor(box.x * scale_x) - 1, math.floor(box.y * scale_y) - 1,
                            math.ceil((box.x + box.w) * scale_x) + 1, math.ceil((box.y + box.h) * scale_y) + 1),
                           fill=0)
        sample = sample.copy()
        sample.putalpha(mask)
        total = sample.width * sample.height
        counts: dict[RGB, int] = {}
        for count, (red, green, blue, alpha) in sample.getcolors(maxcolors=total) or []:
            if alpha:
                counts[(red, green, blue)] = counts.get((red, green, blue), 0) + count
        return counts, total


@dataclass
class Check:
    """Everything one rule may read."""

    bundle: BrandBundle
    spec: SlideSpec
    still: RenderedStill
    context: PreflightContext
    config: PreflightRuleConfig

    @property
    def design(self) -> DesignSystem:
        return self.bundle.design

    @property
    def dom(self) -> DomReport:
        return self.still.dom

    @cached_property
    def roles(self) -> dict[str, str]:
        """Colour role -> hex for the measured mode (empty when the mode is unknown)."""
        return resolve_color_roles(self.design, self.dom.mode)

    @cached_property
    def size(self) -> Size | None:
        return self.design.size(self.dom.size_key)

    @cached_property
    def pixels(self) -> Pixels:
        try:
            return Pixels(self.still.png)
        except Exception as error:  # noqa: BLE001 - any unreadable image is the same answer
            raise Skip(f"The PNG could not be read ({type(error).__name__}).") from error

    def param(self, name: str, default: float) -> float:
        value = self.config.params.get(name, default)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return default
        return float(value)

    def list_param(self, name: str, default: list[str]) -> list[str]:
        value = self.config.params.get(name)
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return list(value)
        return default

    @cached_property
    def logo_boxes(self) -> list[Box]:
        return [image.box for image in self.dom.images if region_of(image.part) == "logo"]

    def texts_of(self, part: str) -> list[TextLayer]:
        return [layer for layer in self.dom.texts if region_of(layer.part) == part]


def rgb_hex(rgb: RGB) -> str:
    return to_hex(rgb)
