"""Colour rules: ``color_mode``, ``approved_colors``, ``contrast``, ``mark_share``."""

from __future__ import annotations

from content0.contracts.render import ShapeLayer, TextLayer
from content0.design.color import RGB, color_distance, contrast_ratio, nearest, normalize_hex, to_hex
from content0.preflight.common import (
    Check,
    Outcome,
    Skip,
    area,
    describe,
    hex_or_none,
    intersection,
    normalize_part,
    region_of,
    verdict,
)

_WCAG_LARGE_PX = 24.0
_WCAG_LARGE_BOLD_PX = 18.66


def _layer_colours(check: Check) -> list[tuple[str, str]]:
    """(what, colour) for every colour a text or shape layer uses."""
    used: list[tuple[str, str]] = []
    for text in check.dom.texts:
        used.append((describe(text), text.color))
        used.extend((f"highlight \"{run.text}\" in the {describe(text)}", run.color) for run in text.highlight_runs)
    for shape in check.dom.shapes:
        if shape.fill:
            used.append((f"fill of the {describe(shape)}", shape.fill))
        if shape.stroke and shape.stroke_width > 0:
            used.append((f"stroke of the {describe(shape)}", shape.stroke))
    return used


def color_mode(check: Check) -> Outcome:
    mode = check.dom.mode
    if mode not in check.design.modes:
        return Outcome(False, f"The page was drawn in the mode \"{mode}\", which the design system does not have.",
                       {"mode": mode})
    ground, text_colour = check.roles.get("ground"), check.roles.get("text")
    if ground is None or text_colour is None:
        raise Skip(f"The mode \"{mode}\" has no ground or text colour.")
    text_roles = check.list_param("text_roles", ["body", "headline"])
    problems: list[str] = []
    background = hex_or_none(check.dom.background)
    if background != ground:
        problems.append(f"The canvas ground is {check.dom.background}, the mode \"{mode}\" names {ground}")
    for layer in check.dom.texts:
        if layer.text_role in text_roles and hex_or_none(layer.color) != text_colour:
            problems.append(f"The {describe(layer)} is {layer.color}, the mode's text colour is {text_colour}")
    return verdict(problems, f"The ground and the body text are the colours of the mode \"{mode}\".",
                   {"mode": mode, "ground": ground, "text": text_colour, "background": check.dom.background})


def approved_colors(check: Check) -> Outcome:
    palette = [normalize_hex(entry.hex) for entry in check.design.palette]
    if not palette:
        raise Skip("The design system has no palette.")
    problems: list[str] = []
    used = [("canvas ground", check.dom.background), *_layer_colours(check)]
    for what, colour in used:
        value = hex_or_none(colour)
        if value is None or value not in palette:
            problems.append(f"The {what} uses {colour}, which is not in the palette")
    details: dict[str, object] = {"palette": palette, "layer_colours": sorted({c for _, c in used})}

    min_share = check.param("min_share", 0.005)
    max_distance = check.param("max_distance", 30.0)
    try:
        counts, total = check.pixels.colour_counts(check.logo_boxes, check.dom.width, check.dom.height)
    except Skip as skip:
        if problems:
            details["png"] = skip.reason
            return verdict(problems, "", details)
        raise
    dominant = []
    for colour, share in dominant_colours(counts, total, min_share):
        value = to_hex(colour)
        _, distance = nearest(value, palette) or (value, 0.0)
        dominant.append({"color": value, "share": round(share, 4), "distance": round(distance, 1)})
        if distance > max_distance:
            problems.append(f"{value} covers {share:.1%} of the image and is not a palette colour")
    details["dominant"] = dominant
    return verdict(problems, "Every colour on the image is a palette colour.", details)


def dominant_colours(counts: dict[RGB, int], total: int, min_share: float) -> list[tuple[RGB, float]]:
    """Colours covering at least ``min_share`` of the canvas, largest first. Near-identical colours are
    counted together (8 levels per channel) and named by their most frequent member."""
    buckets: dict[RGB, list[tuple[int, RGB]]] = {}
    for colour, count in counts.items():
        key = (colour[0] >> 3, colour[1] >> 3, colour[2] >> 3)
        buckets.setdefault(key, []).append((count, colour))
    found: list[tuple[RGB, float]] = []
    for members in buckets.values():
        share = sum(count for count, _ in members) / max(1, total)
        if share >= min_share:
            found.append((max(members)[1], share))
    return sorted(found, key=lambda item: (-item[1], item[0]))


def _behind(check: Check, layer: TextLayer) -> tuple[str, str]:
    """The colour behind a text layer: the smallest filled shape that covers most of it, else the ground."""
    best: ShapeLayer | None = None
    for shape in check.dom.shapes:
        if not shape.fill or shape.scene != layer.scene or area(layer.box) <= 0:
            continue
        if intersection(shape.box, layer.box) / area(layer.box) < 0.6:
            continue
        if best is None or area(shape.box) < area(best.box):
            best = shape
    if best is not None and best.fill and hex_or_none(best.fill):
        return hex_or_none(best.fill) or "", describe(best)
    return hex_or_none(check.dom.background) or "", "canvas ground"


def _sanctioned(check: Check, layer: TextLayer, colour: str) -> bool:
    """A brand that allows a role colour as text at display size (``text_color_min_role``) has accepted its
    contrast there."""
    for rule in check.design.color_rules:
        if (rule.kind == "text_color_min_role" and check.dom.mode in rule.modes
                and layer.text_role in rule.text_roles and check.roles.get(rule.role) == colour):
            return True
    return False


def contrast(check: Check) -> Outcome:
    normal = check.param("min_ratio", 4.5)
    display = check.param("display_min_ratio", 3.0)
    display_px = check.param("display_px", _WCAG_LARGE_PX)
    display_bold_px = check.param("display_bold_px", _WCAG_LARGE_BOLD_PX)
    problems: list[str] = []
    measured: list[dict[str, object]] = []
    accepted = 0
    for layer in check.dom.texts:
        behind, what = _behind(check, layer)
        if not behind:
            raise Skip("The colour behind the text could not be read.")
        is_display = (layer.font_size_px >= display_px
                      or (layer.font_size_px >= display_bold_px and layer.font_weight >= 700))
        needed = display if is_display else normal
        colours = [(layer.color, "")] + [(run.color, f" (highlight \"{run.text}\")") for run in layer.highlight_runs]
        for raw, suffix in colours:
            colour = hex_or_none(raw)
            if colour is None:
                problems.append(f"The colour {raw} of the {describe(layer)} could not be read")
                continue
            ratio = contrast_ratio(colour, behind)
            entry = {"layer": describe(layer) + suffix, "color": colour, "behind": behind, "on": what,
                     "ratio": round(ratio, 2), "needed": needed}
            measured.append(entry)
            if ratio + 1e-9 >= needed:
                continue
            if is_display and _sanctioned(check, layer, colour):
                entry["accepted_by"] = "text_color_min_role"
                accepted += 1
                continue
            problems.append(f"The {describe(layer)}{suffix} has contrast {ratio:.1f} against the {what} "
                            f"(needs {needed:g})")
    note = (f"{accepted} display-size use(s) of a role colour are accepted by the brand's colour rules."
            if accepted else None)
    return verdict(problems, "Every text has enough contrast against what is behind it.",
                   {"layers": measured}, note=note)


def mark_share(check: Check) -> Outcome:
    only_on = [rule for rule in check.design.color_rules if rule.kind == "roles_only_on"]
    shares = [rule for rule in check.design.color_rules if rule.kind == "max_area_share"]
    if not only_on and not shares:
        raise Skip("The design system reserves no colour for data marks.")
    roles = check.roles
    if not roles:
        raise Skip(f"The mode \"{check.dom.mode}\" is not in the design system.")
    problems: list[str] = []
    details: dict[str, object] = {}

    for rule in only_on:
        reserved = _reserved(roles, rule.roles)
        parts = {normalize_part(part) for part in rule.parts}
        for text in check.dom.texts:
            colours = {hex_or_none(text.color)} | {hex_or_none(run.color) for run in text.highlight_runs}
            if colours & reserved and normalize_part(text.part) not in parts:
                problems.append(f"The {describe(text)} uses a colour reserved for data marks")
        for shape in check.dom.shapes:
            colours = {hex_or_none(shape.fill), hex_or_none(shape.stroke) if shape.stroke_width > 0 else None}
            if colours & reserved and not ({normalize_part(shape.part), normalize_part(shape.role)} & parts):
                problems.append(f"The {describe(shape)} uses a colour reserved for data marks")

    if shares:
        tolerance = check.param("tolerance", 12.0)
        counts, total = check.pixels.colour_counts(check.logo_boxes, check.dom.width, check.dom.height)
        measured = []
        for rule in shares:
            reserved = _reserved(roles, rule.roles)
            covered = sum(count for colour, count in counts.items()
                          if any(color_distance(to_hex(colour), value) <= tolerance for value in reserved))
            share = covered / max(1, total)
            measured.append({"colors": sorted(reserved), "share": round(share, 4), "max_share": rule.max_share})
            if share > rule.max_share + 1e-9:
                problems.append(f"Data-mark colours cover {share:.1%} of the canvas (at most {rule.max_share:.0%})")
        details["shares"] = measured
    return verdict(problems, "Data-mark colours appear only on data marks and within their share.", details)


def _reserved(roles: dict[str, str], reserved_roles: list[str]) -> set[str | None]:
    """The hex values of the reserved roles that no other role of the mode shares."""
    others = {value for role, value in roles.items() if role not in reserved_roles}
    return {roles[role] for role in reserved_roles if role in roles and roles[role] not in others}


__all__ = ["approved_colors", "color_mode", "contrast", "dominant_colours", "mark_share", "region_of"]
