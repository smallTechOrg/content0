"""Layout rules: ``anatomy``, ``logo``."""

from __future__ import annotations

from content0.contracts.design_system import SLOTS, Region
from content0.contracts.render import Box
from content0.preflight.common import (
    Check,
    Outcome,
    area,
    box_dict,
    contains,
    describe,
    region_of,
    union,
    verdict,
)

_SINGLE_TEXT_PARTS = ("series_label", "headline", "footer")
_SIDE_BY_SIDE_SLOTS = ("upper", "middle", "lower")


def _region_boxes(check: Check) -> dict[str, list[Box]]:
    boxes: dict[str, list[Box]] = {}
    for layer in (*check.dom.texts, *check.dom.shapes, *check.dom.images):
        part = region_of(layer.part)
        if part is not None and area(layer.box) > 0:
            boxes.setdefault(part, []).append(layer.box)
    return boxes


def anatomy(check: Check) -> Outcome:
    design, dom = check.design, check.dom
    boxes = _region_boxes(check)
    regions = sorted(design.anatomy.regions, key=lambda region: SLOTS.index(region.slot))   # stable
    flow = check.size.flow if check.size else "stack"
    problems: list[str] = []

    for region in regions:
        name = region.part.replace("_", " ")
        if region.part not in boxes:
            if region.required and not (region.part == "page_indicator" and check.context.kind != "carousel_slide"):
                problems.append(f"The {name} is missing")
            continue
        if region.part in _SINGLE_TEXT_PARTS:
            count = sum(1 for layer in dom.texts if layer.part.strip().lower().replace("-", "_") == region.part)
            if count > 1:
                problems.append(f"The {name} appears {count} times")
        if region.part == "logo":
            count = sum(1 for image in dom.images if region_of(image.part) == "logo")
            if count > 1:
                problems.append(f"The logo appears {count} times")
    hero_roots = sum(1 for shape in dom.shapes if shape.part.strip().lower().replace("-", "_") == "hero_visual")
    hero_count = max(hero_roots, 1 if "hero_visual" in boxes else 0)
    if hero_count > design.visuals.rules.max_hero_visuals:
        problems.append(f"There are {hero_count} hero visuals, the brand allows "
                        f"{design.visuals.rules.max_hero_visuals}")

    tolerance = check.param("order_tolerance_px", 1.0)
    present = [(region, union(boxes[region.part])) for region in regions if region.part in boxes]
    for (above, above_box), (below, below_box) in zip(present, present[1:], strict=False):
        if (flow == "split" and above.slot != below.slot
                and above.slot in _SIDE_BY_SIDE_SLOTS and below.slot in _SIDE_BY_SIDE_SLOTS):
            continue
        if above_box.y > below_box.y + tolerance:
            problems.append(f"The {below.part.replace('_', ' ')} is above the {above.part.replace('_', ' ')}; "
                            f"the anatomy puts it below")

    align_tolerance = check.param("align_tolerance_px", 4.0 + 0.005 * dom.width)
    aligned: dict[str, str] = {}
    for region, box in present:
        if region.part == "hero_visual" or (flow == "split" and region.slot in _SIDE_BY_SIDE_SLOTS):
            continue
        problem = _alignment_problem(region, box, dom.width, align_tolerance)
        aligned[region.part] = region.align
        if problem:
            problems.append(problem)
    details = {
        "order": [region.part for region, _ in present],
        "boxes": {region.part: box_dict(box) for region, box in present},
        "aligned": aligned, "flow": flow, "hero_visuals": hero_count,
    }
    return verdict(problems, "Every required region is present, in order and aligned as declared.", details)


def _alignment_problem(region: Region, box: Box, width: float, tolerance: float) -> str | None:
    """A box as wide as the content area is aligned every way; a narrower one must sit on its side."""
    left, right = box.x, width - (box.x + box.w)
    ok = {"left": left <= right + tolerance, "right": right <= left + tolerance,
          "center": abs(left - right) <= tolerance}[region.align]
    if ok:
        return None
    return (f"The {region.part.replace('_', ' ')} is not aligned {region.align} "
            f"({left:g} px from the left, {right:g} px from the right)")


def logo(check: Check) -> Outcome:
    design, dom = check.design, check.dom
    region = design.region("logo")
    images = [image for image in dom.images if region_of(image.part) == "logo"]
    mode = design.modes.get(dom.mode)
    expected = check.bundle.logos.get(mode.logo_ground) if mode else None
    details: dict[str, object] = {"logos": len(images), "expected_file": expected.file_id if expected else None}
    wordmarks = [text for text in dom.texts if region_of(text.part) == "logo"]
    if not images and wordmarks and mode is not None and expected is None:
        # no logo uploaded for this ground yet: the brand name stands in as a wordmark (A132)
        details["wordmark"] = " ".join(wordmarks[0].text.split())
        return Outcome(False, f"No logo is uploaded for {mode.logo_ground} backgrounds yet, so the brand name is "
                              "drawn as text in its place. Upload the logo on the brand page.", details,
                       warn_only=True)
    if not images:
        if region is not None and region.required:
            return Outcome(False, "The logo is missing; the anatomy requires it.", details)
        return verdict([], "The anatomy does not require a logo.", details, note="No logo is on the image.")
    if mode is None:
        return Outcome(False, f"The mode \"{dom.mode}\" is not in the design system, so its logo is unknown.", details)
    if expected is None:
        return Outcome(False, f"The brand has no uploaded logo for a {mode.logo_ground} ground.", details)

    problems: list[str] = []
    ratio = expected.width / expected.height if expected.height else 0.0
    for image in images:
        box = image.box
        if image.file_id != expected.file_id:
            problems.append(f"The logo is not the brand's file for a {mode.logo_ground} ground")
        if ratio and abs(image.natural_ratio - ratio) / ratio > 0.01:
            problems.append(f"The logo file has proportions {image.natural_ratio:.3f}, the uploaded logo {ratio:.3f}")
        drawn = box.w / box.h if box.h > 0 else 0.0
        if not drawn or (image.natural_ratio > 0 and abs(drawn - image.natural_ratio) / image.natural_ratio > 0.01):
            problems.append(f"The logo is drawn {box.w:g}x{box.h:g} px, which is not its own proportions "
                            f"({image.natural_ratio:.3f})")
        if box.x < 0 or box.y < 0 or box.x + box.w > dom.width or box.y + box.h > dom.height:
            problems.append("The logo is cut by the edge of the canvas")
        if region is not None and region.min_height_px and box.h < region.min_height_px - 0.5:
            problems.append(f"The logo is {box.h:g} px high, the minimum is {region.min_height_px} px")
        if region is not None and region.clear_space_ratio:
            needed = region.clear_space_ratio * box.h
            slack = check.param("clear_space_tolerance_px", 2.0)
            for layer in (*dom.texts, *dom.shapes):
                if region_of(layer.part) in (None, "logo") or area(layer.box) <= 0 or contains(layer.box, box):
                    continue
                gap = _gap(box, layer.box)
                if gap < needed - slack:
                    problems.append(f"The {describe(layer)} is {gap:g} px from the logo "
                                    f"(clear space {needed:g} px)")
        details.setdefault("boxes", []).append(box_dict(box))  # type: ignore[union-attr]
    return verdict(problems, "The logo is the brand's file for this ground, in its own proportions.", details)


def _gap(a: Box, b: Box) -> float:
    dx = max(b.x - (a.x + a.w), a.x - (b.x + b.w), 0.0)
    dy = max(b.y - (a.y + a.h), a.y - (b.y + b.h), 0.0)
    return round(max(dx, dy), 2)
