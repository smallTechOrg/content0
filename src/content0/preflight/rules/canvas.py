"""Canvas rules: ``canvas_size``, ``safe_margin``, ``effects``, ``render_clean``."""

from __future__ import annotations

from content0.contracts.render import Box
from content0.preflight.common import Check, Outcome, Skip, area, box_dict, describe, region_of, verdict

_EFFECT_FIELDS = {"gradient": "gradients", "shadow": "shadows", "outline": "outlines", "photo": "photos"}


def canvas_size(check: Check) -> Outcome:
    size = check.size
    if size is None:
        raise Skip(f"The size \"{check.dom.size_key}\" is not in the design system.")
    pixels = check.pixels
    details = {"expected": [size.width, size.height], "png": [pixels.width, pixels.height],
               "page": [check.dom.width, check.dom.height]}
    problems: list[str] = []
    note = None
    extra_w, extra_h = pixels.width - size.width, pixels.height - size.height
    padding_ok = (check.context.kind == "video_scene"
                  and extra_w in (0, size.width % 2) and extra_h in (0, size.height % 2))
    if (extra_w, extra_h) == (0, 0):
        if check.context.padded:
            note = "The video file has one pixel of padding on an odd dimension."
    elif padding_ok:
        note = "One pixel of padding on an odd dimension was accepted."
        details["padded"] = True
    else:
        problems.append(f"The PNG is {pixels.width}x{pixels.height}, the size \"{size.key}\" is "
                        f"{size.width}x{size.height}")
    if (check.dom.width, check.dom.height) != (size.width, size.height):
        problems.append(f"The page measured {check.dom.width}x{check.dom.height}, not {size.width}x{size.height}")
    return verdict(problems, f"The image is exactly {size.width}x{size.height}.", details, note=note)


def safe_margin(check: Check) -> Outcome:
    margin = check.design.margins.safe_px
    tolerance = check.param("tolerance_px", 0.5)
    width, height = check.dom.width, check.dom.height
    problems: list[str] = []
    offenders: list[dict[str, object]] = []
    layers = [*check.dom.texts, *check.dom.shapes, *(i for i in check.dom.images if region_of(i.part) == "logo")]
    for layer in layers:
        if region_of(layer.part) is None or area(layer.box) <= 0:
            continue
        distance = _edge_distance(layer.box, width, height)
        if distance < margin - tolerance:
            problems.append(f"The {describe(layer)} is {distance:g} px from the edge (safe margin {margin} px)")
            offenders.append({"layer": describe(layer), "distance_px": round(distance, 2), "box": box_dict(layer.box)})
    details = {"safe_px": margin, "checked": len(layers), "offenders": offenders}
    return verdict(problems, f"Every text, shape and logo is at least {margin} px inside the canvas.", details)


def _edge_distance(box: Box, width: float, height: float) -> float:
    return round(min(box.x, box.y, width - (box.x + box.w), height - (box.y + box.h)), 2)


def effects(check: Check) -> Outcome:
    found = sorted({effect.strip().lower() for effect in check.dom.effects})
    logo_files = {logo.file_id for logo in check.bundle.logos.values()}
    foreign = [image for image in check.dom.images
               if region_of(image.part) != "logo" and image.file_id not in logo_files]
    if foreign and "photo" not in found:
        found.append("photo")
    problems = []
    for effect in found:
        attribute = _EFFECT_FIELDS.get(effect)
        if attribute is not None and not getattr(check.design.effects, attribute):
            problems.append(f"A {effect} was found, which the brand does not allow")
    details = {"found": found, "images": [describe(image) for image in foreign]}
    return verdict(problems, "No effect the brand forbids was found.", details)


def render_clean(check: Check) -> Outcome:
    problems = [f"Script error: {message}" for message in check.dom.console_errors]
    problems += [f"Blocked request: {url}" for url in check.dom.blocked_requests]
    details = {"console_errors": list(check.dom.console_errors), "blocked_requests": list(check.dom.blocked_requests)}
    return verdict(problems, "The page loaded with no script error and no blocked request.", details)
