"""Fill the gaps an extraction leaves from the starter design system, so a proposal never carries a validation
error (A133).

Extraction proposes what the sources say. Whatever they leave out, or leave unusable, is completed here,
deterministically and without the model: too few colours, no mode, a mode without a background, text or
highlight colour (or one pointing at a colour that is not in the palette), no font family, a family with no
font file, a missing text style, size or layout part, an out-of-range option. Every group touched is reported
so its provenance can say so: groups taken whole from the starter are ``default``; groups the sources
described and this step completed are ``inferred`` with a note naming what was added.
"""

from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from content0.contracts.brand import FontRef
from content0.contracts.design_system import REQUIRED_COLOR_ROLES, REQUIRED_TEXT_ROLES
from content0.design.color import contrast_ratio, is_hex, parse_hex, relative_luminance
from content0.design.defaults import (
    VISUAL_OPTION_RANGES,
    VISUAL_OPTIONS,
    default_design_system,
    starter_design_system,
    starter_family,
)
from content0.design.validate import font_available

MIN_CONTRAST = 3.0
_TEXT_PARTS = ("series_label", "headline", "subhead", "cta", "footer", "page_indicator")
_ROLE_WORDS = {"ground": "background colour", "text": "text colour", "highlight": "highlight colour"}


@dataclass
class Gaps:
    """What ``fill_gaps`` changed, by group pointer into the design system ("/palette/3", "/modes/light")."""

    replaced: set[str] = field(default_factory=set)                # taken whole from the starter
    completed: dict[str, list[str]] = field(default_factory=dict)  # completed; what was added, in words

    @property
    def changed(self) -> bool:
        return bool(self.replaced or self.completed)

    def complete(self, pointer: str, what: str) -> None:
        added = self.completed.setdefault(pointer, [])
        if what not in added:
            added.append(what)

    def summary(self) -> str:
        """One sentence for the reviewer: which groups now use starter values."""
        names = sorted({pointer.split("/")[1].replace("_", " ") for pointer in [*self.replaced, *self.completed]})
        return ("Your sources did not cover everything, so these use the starter defaults until you change them: "
                + ", ".join(names) + ".")


def _chroma(value: str) -> int:
    red, green, blue = parse_hex(value)
    return max(red, green, blue) - min(red, green, blue)


def _hexes(design: dict[str, Any]) -> dict[str, str]:
    return {entry["token"]: entry["hex"] for entry in design.get("palette") or []
            if isinstance(entry.get("hex"), str) and is_hex(entry["hex"])}


def _pick(role: str, roles: dict[str, str], hexes: dict[str, str], ground: str) -> str | None:
    """A palette token for a missing required role of a mode whose logo sits on ``ground`` (light or dark)."""
    if not hexes:
        return None
    if role == "ground":
        ordered = sorted(hexes, key=lambda token: relative_luminance(hexes[token]))
        return ordered[-1] if ground == "light" else ordered[0]
    base = hexes.get(roles.get("ground", ""))
    if base is None:
        return None
    others = [token for token in hexes if token != roles.get("ground")]
    if role == "text":
        return max(others, key=lambda token: contrast_ratio(hexes[token], base), default=None)
    readable = [token for token in others if token != roles.get("text")
                and contrast_ratio(hexes[token], base) >= MIN_CONTRAST]
    if readable:
        return max(readable, key=lambda token: (_chroma(hexes[token]), contrast_ratio(hexes[token], base)))
    return roles.get("text")


def _palette_and_modes(design: dict[str, Any], gaps: Gaps) -> None:
    starter = starter_design_system().model_dump(mode="json")
    palette = design.setdefault("palette", [])
    from_sources = len(palette)
    if len(palette) < 2:
        tokens = {entry["token"] for entry in palette}
        colours = {entry["hex"].upper() for entry in palette if isinstance(entry.get("hex"), str)}
        for entry in starter["palette"]:
            if entry["token"] not in tokens and entry["hex"].upper() not in colours:
                palette.append(copy.deepcopy(entry))
                gaps.replaced.add(f"/palette/{len(palette) - 1}")

    modes = design.setdefault("modes", {})
    if not modes:
        if from_sources >= 2:
            # the sources gave colours but no mode: one mode built from them, light or dark by the lightest one
            hexes = _hexes(design)
            lightest = max(hexes.values(), key=relative_luminance)
            ground = "light" if relative_luminance(lightest) >= 0.5 else "dark"
            modes[ground] = {"label": ground.capitalize(), "logo_ground": ground, "roles": {}}
            gaps.complete(f"/modes/{ground}", "a mode built from the palette")
        else:
            for key, mode in starter["modes"].items():
                modes[key] = copy.deepcopy(mode)
                gaps.replaced.add(f"/modes/{key}")
            design["default_mode"] = starter["default_mode"]

    for extra in list(modes)[4:]:
        del modes[extra]
        gaps.complete("/modes", "modes beyond the fourth removed")
    hexes = _hexes(design)
    for key, mode in modes.items():
        roles = mode.setdefault("roles", {})
        for role, token in list(roles.items()):
            if token not in hexes:
                del roles[role]
                if role not in REQUIRED_COLOR_ROLES:
                    gaps.complete(f"/modes/{key}", f"the unknown {role.replace('_', ' ')} colour removed")
        for role in REQUIRED_COLOR_ROLES:
            if role not in roles:
                token = _pick(role, roles, hexes, mode.get("logo_ground") or "light")
                if token is not None:
                    roles[role] = token
                    gaps.complete(f"/modes/{key}", _ROLE_WORDS[role])
    if design.get("default_mode") is not None and design["default_mode"] not in modes:
        design["default_mode"] = None
    for rule in design.get("color_rules") or []:
        if rule.get("kind") == "text_color_min_role":
            rule["modes"] = [mode for mode in rule.get("modes") or [] if mode in modes]


def _fonts(design: dict[str, Any], gaps: Gaps, fonts: list[FontRef], bundled: set[str]) -> None:
    neutral = default_design_system().model_dump(mode="json")
    block = design.setdefault("fonts", {"families": [], "on_missing": "fail", "fallback_family": None})
    roles = design.setdefault("text_roles", {})
    families = block.setdefault("families", [])
    if not families:
        named = list(dict.fromkeys(role["family"] for role in roles.values() if role.get("family")))
        families.extend(named or [starter_family()])
        gaps.complete("/fonts", "the font family")
    for name in REQUIRED_TEXT_ROLES:
        if name not in roles:
            roles[name] = {**copy.deepcopy(neutral["text_roles"][name]), "family": families[0]}
            gaps.replaced.add(f"/text_roles/{name}")
    for name, role in roles.items():
        if not role.get("family"):
            role["family"] = families[0]
            gaps.complete(f"/text_roles/{name}", "the font family")
        elif role["family"] not in families:
            families.append(role["family"])
            gaps.complete("/fonts", f"{role['family']} added to the families")
        size = role.get("size") or {}
        if isinstance(size.get("min"), int | float) and isinstance(size.get("start"), int | float) \
                and size["min"] > size["start"]:
            size["min"] = size["start"]
            gaps.complete(f"/text_roles/{name}", "the smallest size")

    starter = starter_family()
    missing = [role["family"] for role in roles.values()
               if not font_available(role["family"], int(role.get("weight", 400)), role.get("style", "normal"),
                                     fonts, bundled)]
    fallback = block.get("fallback_family")
    fallback_ok = bool(fallback) and (fallback in bundled or any(font.family == fallback for font in fonts))
    if (missing or block.get("on_missing") == "fallback") and not fallback_ok:
        # a family the brand names has no font file yet: images use the starter family until it is uploaded
        block["on_missing"], block["fallback_family"] = "fallback", starter
        gaps.complete("/fonts", f"{starter} stands in until the font files are uploaded")


MIN_SAFE_PX = 16      # below this, text touches the edge of the canvas: treated as a gap (A133)


def _structure(design: dict[str, Any], gaps: Gaps) -> None:
    neutral = default_design_system().model_dump(mode="json")
    margins = design.setdefault("margins", copy.deepcopy(neutral["margins"]))
    if not isinstance(margins.get("safe_px"), int) or margins["safe_px"] < MIN_SAFE_PX:
        margins["safe_px"] = neutral["margins"]["safe_px"]
        gaps.complete("/margins", "the safe margin")
    if not design.get("sizes"):
        design["sizes"] = copy.deepcopy(neutral["sizes"])
        design["default_size"] = neutral["default_size"]
        gaps.replaced.update(f"/sizes/{index}" for index in range(len(design["sizes"])))
    keys = [size["key"] for size in design["sizes"]]
    if design.get("default_size") not in keys:
        design["default_size"] = keys[0]
        gaps.complete("/default_size", "the default size")

    anatomy = design.setdefault("anatomy", copy.deepcopy(neutral["anatomy"]))
    regions = anatomy.setdefault("regions", [])
    seen: set[str] = set()
    kept = []
    for region in regions:
        if region.get("part") not in seen:
            seen.add(region.get("part"))
            kept.append(region)
    if len(kept) != len(regions):
        anatomy["regions"] = regions = kept
        gaps.complete("/anatomy", "a part listed twice removed")
    defaults = {region["part"]: region for region in neutral["anatomy"]["regions"]}
    if "logo" not in seen:
        # the sources say nothing about where the logo goes: the starter's place, first at the top (the brand
        # name is drawn there as a wordmark until a logo is uploaded, A132)
        regions.insert(0, copy.deepcopy(defaults["logo"]))
        gaps.replaced.add("/anatomy/regions/0")
    for part in ("headline", "hero_visual"):
        if part not in seen:
            regions.append(copy.deepcopy(defaults[part]))
            gaps.replaced.add(f"/anatomy/regions/{len(regions) - 1}")
    roles = design.get("text_roles") or {}
    for index, region in enumerate(regions):
        if region.get("part") in _TEXT_PARTS and (not region.get("text_role") or region["text_role"] not in roles):
            wanted = (defaults.get(region["part"]) or {}).get("text_role") or "body"
            region["text_role"] = wanted if wanted in roles else "body"
            gaps.complete(f"/anatomy/regions/{index}", "the text style")

    visuals = design.setdefault("visuals", copy.deepcopy(neutral["visuals"]))
    allowed = visuals.setdefault("allowed", [])
    if not allowed:
        visuals["allowed"] = copy.deepcopy(neutral["visuals"]["allowed"])
        gaps.replaced.update(f"/visuals/allowed/{index}" for index in range(len(visuals["allowed"])))
        return
    counts: Counter[str] = Counter()
    unique = []
    for visual in allowed:
        counts[visual.get("type")] += 1
        if counts[visual.get("type")] == 1:
            unique.append(visual)
    visuals["allowed"] = unique
    for index, visual in enumerate(unique):
        known = VISUAL_OPTIONS.get(visual.get("type"), {})
        options = visual.setdefault("options", {})
        for name, spec in known.items():
            value = options.get(name, spec[0])
            if _option_bad(spec, value):
                options[name] = copy.deepcopy(spec[0])
                gaps.complete(f"/visuals/allowed/{index}", f"the option {name.replace('_', ' ')}")
        ordered = VISUAL_OPTION_RANGES.get(visual.get("type"))
        if ordered and options.get(ordered[0], known[ordered[0]][0]) > options.get(ordered[1], known[ordered[1]][0]):
            options[ordered[0]], options[ordered[1]] = known[ordered[0]][0], known[ordered[1]][0]
            gaps.complete(f"/visuals/allowed/{index}", "the smallest and largest counts")


def _option_bad(spec: tuple[Any, ...], value: Any) -> bool:
    if len(spec) == 3 and not isinstance(spec[0], bool):
        return isinstance(value, bool) or not isinstance(value, int | float) or not spec[1] <= value <= spec[2]
    if len(spec) == 2 and isinstance(spec[1], tuple):
        return value not in spec[1]
    return False


def fill_gaps(design: dict[str, Any], fonts: list[FontRef], bundled: set[str]) -> Gaps:
    """Complete ``design`` (a design-system dict, changed in place) from the starter; returns what changed."""
    gaps = Gaps()
    _palette_and_modes(design, gaps)
    _fonts(design, gaps, fonts, bundled)
    _structure(design, gaps)
    return gaps
