"""Type rules: ``fonts``, ``text_fits``, ``text_case``."""

from __future__ import annotations

from content0.design.defaults import resolve_text_role
from content0.preflight.common import (
    Check,
    Outcome,
    area,
    box_dict,
    describe,
    intersection,
    region_of,
    shown_text,
    verdict,
)
from content0.preflight.text import case_problem


def family_key(value: str) -> str:
    """The first family of a computed ``font-family`` list, without quotes, case-folded."""
    first = value.split(",")[0]
    return " ".join(first.strip().strip("\"'").split()).casefold()


def fonts(check: Check) -> Outcome:
    design = check.design
    allowed = {family_key(family) for family in design.fonts.families}
    fallback = family_key(design.fonts.fallback_family or "") if design.fonts.on_missing == "fallback" else ""
    problems: list[str] = []
    measured: list[dict[str, object]] = []
    used_fallback = False
    for layer in check.dom.texts:
        family = family_key(layer.font_family)
        measured.append({"layer": describe(layer), "family": layer.font_family, "weight": layer.font_weight,
                         "loaded": layer.font_loaded, "text_role": layer.text_role})
        role = resolve_text_role(design, layer.text_role)
        is_fallback = bool(fallback) and family == fallback
        if family not in allowed and not is_fallback:
            problems.append(f"The {describe(layer)} uses \"{layer.font_family}\", which is not an allowed family")
        elif role is None:
            problems.append(f"The {describe(layer)} has the text role \"{layer.text_role}\", which the design "
                            "system does not define")
        else:
            if family != family_key(role.family):
                if is_fallback:
                    used_fallback = True
                else:
                    problems.append(f"The {describe(layer)} uses \"{layer.font_family}\", its role "
                                    f"\"{layer.text_role}\" names \"{role.family}\"")
            if layer.font_weight != role.weight:
                problems.append(f"The {describe(layer)} has weight {layer.font_weight}, its role "
                                f"\"{layer.text_role}\" names {role.weight}")
        if not layer.font_loaded:
            problems.append(f"The font \"{layer.font_family}\" of the {describe(layer)} did not load "
                            "(a fallback was drawn)")
    note = "The brand's fallback family was used, as its font policy allows." if used_fallback else None
    return verdict(problems, "Every text layer uses its role's family and weight, and the font loaded.",
                   {"allowed": list(design.fonts.families), "layers": measured}, note=note)


def text_fits(check: Check) -> Outcome:
    width, height = check.dom.width, check.dom.height
    slack = check.param("tolerance_px", 1.0)
    max_overlap = check.param("max_overlap", 0.2)
    problems: list[str] = []
    for layer in check.dom.texts:
        box = layer.box
        if layer.overflow:
            problems.append(f"The {describe(layer)} overflows its box")
        if box.x < -slack or box.y < -slack or box.x + box.w > width + slack or box.y + box.h > height + slack:
            problems.append(f"The {describe(layer)} is cut by the edge of the canvas")
    texts = [layer for layer in check.dom.texts if area(layer.box) > 0]
    overlaps: list[dict[str, object]] = []
    for index, first in enumerate(texts):
        for second in texts[index + 1:]:
            if first.scene != second.scene:
                continue
            shared = intersection(first.box, second.box) / min(area(first.box), area(second.box))
            if shared > max_overlap:
                problems.append(f"The {describe(first)} overlaps the {describe(second)}")
                overlaps.append({"a": box_dict(first.box), "b": box_dict(second.box), "share": round(shared, 3)})
    return verdict(problems, "No text overflows its box, is cut or overlaps other text.",
                   {"texts": len(check.dom.texts), "overlaps": overlaps})


def text_case(check: Check) -> Outcome:
    problems: list[str] = []
    checked = 0
    for layer in check.dom.texts:
        role = resolve_text_role(check.design, layer.text_role)
        if role is None or role.case == "as_given" or region_of(layer.part) == "logo":   # the wordmark: as given
            continue
        checked += 1
        problem = case_problem(shown_text(layer), role.case)
        if problem:
            problems.append(f"The {describe(layer)} {problem} (role \"{layer.text_role}\": {role.case} case)")
    return verdict(problems, "Every text layer follows its role's case.", {"checked": checked})
