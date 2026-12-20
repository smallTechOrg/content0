"""An independent checker for the demo renders.

It reads the guidelines fixture itself (the colour table, the mode lines, the sizes line, the margin, the
typography and copy sentences) and checks a rendered picture against what that document says. It imports
nothing from ``content0``: no preflight rule, no design-system model, no colour helper. So the product's
preflight and this oracle can disagree, and a test that asserts both catches a rule that is wrong in the same
way as the renderer.

    oracle = Oracle.from_guidelines(path)
    problems = oracle.problems(png_bytes, dom_report)      # [] when the picture follows the document

``dom_report`` is the renderer's measured page (``DomReport`` or the same data as a dict).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

_HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")
_TABLE_ROW = re.compile(r"^\|\s*([^|#]+?)\s*\|\s*(#[0-9A-Fa-f]{6})\s*\|", re.M)
_MODE_LINE = re.compile(r"^- (\w+) mode: ground ([^,]+), text ([^,]+),", re.M)
_SIZE = re.compile(r"([A-Za-z][A-Za-z ]*?)\s+(\d{3,4})×(\d{3,4})")
_MARGIN = re.compile(r"(\d+) px safe margin")
_FONT = re.compile(r"^(\w+) only, on every text element", re.M)
_MAX_WORDS = re.compile(r"About (\d+) words at most on the image")
_HEADLINE_LINES = re.compile(r"Headline: left-aligned, (?:\d+[–-])?(\d+) lines at most")
_FOOTER = re.compile(r'Footer, small, centred: "([^\[\"]+)')
_WORD = re.compile(r"[^\W_]+(?:['’.,%-][^\W_]+)*%?", re.UNICODE)

CENTRE_TOLERANCE_PX = 2.0
EDGE_TOLERANCE_PX = 0.5
DOMINANT_SHARE = 0.004          # a colour covering at least 0.4% of the picture outside the logo is "dominant"
CHANNEL_TOLERANCE = 2           # PNG colours within two levels of a listed value are that value


def _section(text: str, title: str) -> str:
    found = re.search(rf"^## {re.escape(title)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not found:
        raise ValueError(f"the guidelines have no section '{title}'")
    return found.group(1)


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


@dataclass
class Guide:
    """What the guidelines document says, as read by this module."""

    colours: set[str]                              # every hex value the Colour section lists
    named: dict[str, str]                          # colour name -> hex, from the table
    modes: dict[str, tuple[str, str]]              # mode -> (ground hex, text hex)
    sizes: dict[str, tuple[int, int]]              # label -> (width, height)
    margin: int
    font: str
    max_words: int
    headline_max_lines: int
    footer_prefix: str
    order: list[str] = field(default_factory=lambda: ["logo", "series_label", "headline", "hero_visual", "footer"])

    @classmethod
    def read(cls, path: Path) -> Guide:
        text = Path(path).read_text(encoding="utf-8")
        colour = _section(text, "Colour")
        named = {name.strip(): value.upper() for name, value in _TABLE_ROW.findall(colour)}
        modes = {}
        for mode, ground, ink in _MODE_LINE.findall(colour):
            modes[mode.lower()] = (named[ground.strip()], named[ink.strip()])
        sizes = {label.strip(): (int(width), int(height))
                 for label, width, height in _SIZE.findall(_section(text, "Social sizes"))}
        anatomy = _section(text, "Anatomy")
        leads = [line[2:].split(":")[0].split(",")[0].strip().lower()
                 for line in anatomy.splitlines() if line.startswith("- ")]
        if leads != ["top", "headline", "middle", "footer"]:
            raise ValueError(f"the anatomy section lists {leads}; this oracle expects top, headline, middle, footer")
        guide = cls(
            colours={value.upper() for value in _HEX.findall(colour)}, named=named, modes=modes, sizes=sizes,
            margin=int(_MARGIN.search(text).group(1)),                                  # type: ignore[union-attr]
            font=_FONT.search(_section(text, "Typography")).group(1),                  # type: ignore[union-attr]
            max_words=int(_MAX_WORDS.search(text).group(1)),                            # type: ignore[union-attr]
            headline_max_lines=int(_HEADLINE_LINES.search(anatomy).group(1)),          # type: ignore[union-attr]
            footer_prefix=_FOOTER.search(anatomy).group(1).strip(),                    # type: ignore[union-attr]
        )
        if len(guide.named) < 6 or set(guide.modes) != {"dark", "light"} or len(guide.sizes) != 6:
            raise ValueError("the guidelines could not be read: colour table, mode lines or sizes are missing")
        return guide


def _box(layer: dict[str, Any]) -> tuple[float, float, float, float]:
    box = layer["box"]
    return float(box["x"]), float(box["y"]), float(box["x"] + box["w"]), float(box["y"] + box["h"])


def count_words(text: str) -> int:
    return len(_WORD.findall(text))


@dataclass
class Oracle:
    guide: Guide

    @classmethod
    def from_guidelines(cls, path: Path) -> Oracle:
        return cls(Guide.read(path))

    # ------------------------------------------------------------------------------------------- checks

    def problems(self, png: bytes, dom: Any) -> list[str]:
        """Everything about this picture that the guidelines document does not allow."""
        report: dict[str, Any] = dom.model_dump(mode="json") if hasattr(dom, "model_dump") else dict(dom)
        image = Image.open(io.BytesIO(png)).convert("RGB")
        found: list[str] = []
        found += self._size(image, report)
        found += self._fonts(report)
        found += self._dom_colours(report)
        found += self._margins(report)
        found += self._anatomy(report)
        found += self._copy(report)
        found += self._png_colours(image, report)
        return found

    def assert_follows(self, png: bytes, dom: Any, name: str = "the picture") -> None:
        found = self.problems(png, dom)
        assert not found, f"{name} does not follow the guidelines document: " + "; ".join(found)

    def _size(self, image: Image.Image, report: dict[str, Any]) -> list[str]:
        found = []
        if image.size not in set(self.guide.sizes.values()):
            found.append(f"the PNG is {image.size[0]}×{image.size[1]}, which is none of the listed platform sizes")
        if image.size != (report["width"], report["height"]):
            found.append(f"the PNG is {image.size} but the page was measured at {report['width']}×{report['height']}")
        return found

    def _fonts(self, report: dict[str, Any]) -> list[str]:
        found = []
        if not report["texts"]:
            found.append("the picture has no text layer")
        for layer in report["texts"]:
            if layer["font_family"] != self.guide.font:
                found.append(f"\"{layer['text'][:30]}\" is set in {layer['font_family']}, not {self.guide.font}")
            elif not layer["font_loaded"]:
                found.append(f"{self.guide.font} did not load for \"{layer['text'][:30]}\"")
        return found

    def _dom_colours(self, report: dict[str, Any]) -> list[str]:
        used: dict[str, str] = {}
        used[str(report["background"]).upper()] = "the ground"
        for layer in report["texts"]:
            used.setdefault(str(layer["color"]).upper(), f"the text \"{layer['text'][:30]}\"")
            for run in layer.get("highlight_runs", []):
                used.setdefault(str(run["color"]).upper(), f"the highlight \"{run['text'][:30]}\"")
        for shape in report["shapes"]:
            for key in ("fill", "stroke"):
                if shape.get(key):
                    used.setdefault(str(shape[key]).upper(), f"a {shape['part']} shape")
        found = [f"{where} uses {value or 'no colour'}, which the colour section does not list"
                 for value, where in used.items() if value not in self.guide.colours]
        ground = str(report["background"]).upper()
        mode = next((name for name, (mode_ground, _) in self.guide.modes.items() if mode_ground == ground), None)
        if mode is None:
            found.append(f"the ground {ground} is the ground of neither mode")
        else:
            ink = self.guide.modes[mode][1]
            for layer in report["texts"]:
                if layer["part"] == "headline" and str(layer["color"]).upper() != ink:
                    found.append(f"the headline is {layer['color']} but {mode} mode sets text in {ink}")
        return found

    def _margins(self, report: dict[str, Any]) -> list[str]:
        width, height, margin = report["width"], report["height"], self.guide.margin
        found = []
        layers = [("text", layer) for layer in report["texts"]] + [("shape", layer) for layer in report["shapes"]] + [
            ("logo", layer) for layer in report["images"]]
        for kind, layer in layers:
            left, top, right, bottom = _box(layer)
            if right - left <= 0 or bottom - top <= 0:
                continue
            inside = min(left, top, width - right, height - bottom)
            if inside < margin - EDGE_TOLERANCE_PX:
                label = layer.get("text", layer.get("part", ""))[:30]
                found.append(f"the {kind} \"{label}\" is {inside:.1f} px from the edge "
                             f"(the safe margin is {margin} px)")
        return found

    def _one(self, layers: list[dict[str, Any]], part: str, found: list[str]) -> dict[str, Any] | None:
        matching = [layer for layer in layers if layer["part"] == part]
        if len(matching) != 1:
            found.append(f"the picture has {len(matching)} {part.replace('_', ' ')} layers, not one")
            return None
        return matching[0]

    def _anatomy(self, report: dict[str, Any]) -> list[str]:
        found: list[str] = []
        width, height = report["width"], report["height"]
        parts = {
            "logo": self._one(report["images"], "logo", found),
            "series_label": self._one(report["texts"], "series_label", found),
            "headline": self._one(report["texts"], "headline", found),
            "hero_visual": self._one(report["shapes"], "hero_visual", found),
            "footer": self._one(report["texts"], "footer", found),
        }
        if any(layer is None for layer in parts.values()):
            return found
        boxes = {name: _box(layer) for name, layer in parts.items()}                 # type: ignore[arg-type]
        if not any(layer["part"] == "hero_visual" for layer in report["texts"]):
            found.append("the hero visual shows no text")

        def above(first: str, second: str) -> None:
            if boxes[first][3] > boxes[second][1] + EDGE_TOLERANCE_PX:
                found.append(f"the {first.replace('_', ' ')} is not above the {second.replace('_', ' ')}")

        above("logo", "series_label")
        above("series_label", "headline")
        above("series_label", "hero_visual")
        above("headline", "footer")
        above("hero_visual", "footer")
        if height >= width:                       # tall formats stack
            above("headline", "hero_visual")
        elif boxes["headline"][2] > boxes["hero_visual"][0] + EDGE_TOLERANCE_PX:    # wide formats: two columns
            found.append("on a wide format the headline is not in the column left of the hero visual")

        for name in ("logo", "series_label", "footer"):
            centre = (boxes[name][0] + boxes[name][2]) / 2
            if abs(centre - width / 2) > CENTRE_TOLERANCE_PX:
                found.append(f"the {name.replace('_', ' ')} is not centred ({centre:.1f} px, the middle is "
                             f"{width / 2:.1f})")
        content_left = min(_box(layer)[0] for layer in [*report["texts"], *report["shapes"]])
        if boxes["headline"][0] - content_left > CENTRE_TOLERANCE_PX:
            found.append("the headline does not start at the left edge of the content")
        if boxes["headline"][0] >= width / 2:
            found.append("the headline is not left-aligned")
        footer_text = str(parts["footer"]["text"]).strip()                              # type: ignore[index]
        if not footer_text.startswith(self.guide.footer_prefix):
            found.append(f"the footer reads \"{footer_text[:40]}\", it must start with \"{self.guide.footer_prefix}\"")
        return found

    def _copy(self, report: dict[str, Any]) -> list[str]:
        found = []
        for layer in report["texts"]:
            if "?" in layer["text"] or "？" in layer["text"]:
                found.append(f"\"{layer['text'][:40]}\" has a question mark")
        words = sum(count_words(layer["text"]) for layer in report["texts"]
                    if layer["part"] in ("headline", "hero_visual"))
        if words > self.guide.max_words:
            found.append(f"headline and visual have {words} words (at most {self.guide.max_words})")
        for layer in report["texts"]:
            if layer["part"] == "headline" and layer["lines"] > self.guide.headline_max_lines:
                found.append(f"the headline runs over {layer['lines']} lines (at most {self.guide.headline_max_lines})")
        return found

    def dominant_colours(self, image: Image.Image, report: dict[str, Any]) -> dict[tuple[int, int, int], float]:
        """Exact colours covering at least ``DOMINANT_SHARE`` of the picture outside the logo box."""
        picture = image.copy()
        ground = _rgb(str(report["background"])) if _HEX.fullmatch(str(report["background"])) else (0, 0, 0)
        for logo in report["images"]:
            left, top, right, bottom = _box(logo)
            picture.paste(ground, (int(left) - 1, int(top) - 1, int(right) + 2, int(bottom) + 2))
        total = picture.size[0] * picture.size[1]
        counted = picture.getcolors(maxcolors=total) or []
        return {colour: count / total for count, colour in counted if count / total >= DOMINANT_SHARE}

    def _png_colours(self, image: Image.Image, report: dict[str, Any]) -> list[str]:
        listed = [_rgb(value) for value in self.guide.colours]
        found = []
        dominant = self.dominant_colours(image, report)
        for colour, share in sorted(dominant.items(), key=lambda item: -item[1]):
            if not any(max(abs(a - b) for a, b in zip(colour, known, strict=True)) <= CHANNEL_TOLERANCE
                       for known in listed):
                shown = "#{:02X}{:02X}{:02X}".format(*colour)
                found.append(f"the PNG shows {shown} on {share * 100:.1f}% of the picture, which the colour "
                             "section does not list")
        if _HEX.fullmatch(str(report["background"])):
            ground = _rgb(str(report["background"]))
            top = max(dominant, key=dominant.get) if dominant else None                 # type: ignore[arg-type]
            if top is None or max(abs(a - b) for a, b in zip(top, ground, strict=True)) > CHANNEL_TOLERANCE:
                found.append(f"the most common colour of the PNG is not the ground {report['background']}")
        return found
