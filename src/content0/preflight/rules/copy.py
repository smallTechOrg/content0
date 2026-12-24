"""Copy rules: ``numbers_match``, ``source_footer``, ``question_marks``, ``max_words``, ``headline``,
``label_not_tagline``."""

from __future__ import annotations

import re

from content0.contracts.render import ShapeLayer, TextLayer
from content0.design.defaults import resolve_text_role, visual_options
from content0.preflight.common import (
    Check,
    Outcome,
    Skip,
    describe,
    hex_or_none,
    normalize_part,
    region_of,
    shown_text,
    verdict,
)
from content0.preflight.text import (
    count_words,
    numbers_missing_from,
    question_marks_in,
    same_phrase,
    share_stated,
)

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_GENERATED_TEXT_ROLES = ["step_number"]


def _generated(layer: TextLayer, skip_roles: list[str]) -> bool:
    """Ordinals the renderer writes itself (step numbers) are not copy."""
    return layer.text_role in skip_roles or normalize_part(layer.part) in skip_roles


def numbers_match(check: Check) -> Outcome:
    skip_parts = check.list_param("skip_parts", ["footer", "page_indicator", "logo"])   # logo: the wordmark
    skip_roles = check.list_param("skip_text_roles", _GENERATED_TEXT_ROLES)
    texts = [layer.text for layer in check.dom.texts
             if region_of(layer.part) not in skip_parts and not _generated(layer, skip_roles)]
    missing = numbers_missing_from(texts, check.context.source_texts)
    problems = [f"The number \"{number}\" on the image does not occur in the copy" for number in missing]
    rows = []
    visual = check.spec.visual
    if visual.type == "stat_rows":
        dots = int(visual_options(check.design, "stat_rows").get("dots", 0) or 0)
        drawn = _filled_per_row(check, len(visual.rows), dots)
        for index, row in enumerate(visual.rows):
            stated = share_stated(row.value)
            entry = {"row": index + 1, "value": row.value, "percent": row.percent, "stated": stated}
            rows.append(entry)
            if stated is not None and abs(stated - row.percent) > 0.5:
                problems.append(f"Row {index + 1} shows \"{row.value}\" but its filled share is {row.percent:g}%")
            if drawn is not None:
                share = stated if stated is not None else row.percent
                entry.update(filled=drawn[index], dots=dots)
                if abs(drawn[index] - share / 100 * dots) > 0.5 + 1e-9:
                    problems.append(f"Row {index + 1} shows \"{row.value}\" but {drawn[index]} of {dots} marks "
                                    "are filled")
    return verdict(problems, "Every number on the image occurs in the copy.",
                   {"missing": missing, "texts_checked": len(texts), "stat_rows": rows})


def _filled_per_row(check: Check, row_count: int, dots: int) -> list[int] | None:
    """Filled data marks per stat row, top to bottom, as drawn; None when the page does not show exactly
    ``dots`` marks per row (then only the stated numbers are compared)."""
    names = {normalize_part(part) for rule in check.design.color_rules if rule.kind == "roles_only_on"
             for part in rule.parts} or {"data_mark"}
    marks = sorted((shape for shape in check.dom.shapes if normalize_part(shape.part) in names and shape.box.h > 0),
                   key=lambda shape: (shape.box.y, shape.box.x))
    empty = check.roles.get("empty_mark")
    if not dots or not empty or len(marks) != row_count * dots:
        return None
    rows: list[list[ShapeLayer]] = []
    for mark in marks:
        if rows and abs(rows[-1][0].box.y - mark.box.y) <= mark.box.h / 2:
            rows[-1].append(mark)
        else:
            rows.append([mark])
    if len(rows) != row_count or any(len(row) != dots for row in rows):
        return None
    # an empty mark is drawn in the empty colour, or as an outline with no fill at all
    return [sum(1 for mark in row if hex_or_none(mark.fill) not in (None, empty)) for row in rows]


def footer_patterns(template: str) -> list[re.Pattern[str]]:
    """The full template, and the template cut after each placeholder but the last (a footer with a source
    and no basis shows only the first clause)."""
    patterns: list[re.Pattern[str]] = []
    pieces = _PLACEHOLDER.split(template)       # literal, name, literal, name, ..., literal
    literals, count = pieces[0::2], len(pieces) // 2
    for used in range(count, 0, -1):
        body = "".join(_literal(literals[index]) + r"(\S.*?)" for index in range(used))
        tail = _literal(literals[count]) if used == count else ""
        patterns.append(re.compile(rf"^\s*{body}{tail}\s*$", re.IGNORECASE | re.DOTALL))
    return patterns


def _literal(value: str) -> str:
    """A template literal as a pattern that does not care how much white space surrounds its words."""
    return r"\s*" + r"\s+".join(re.escape(token) for token in value.split()) + r"\s*"


def source_footer(check: Check) -> Outcome:
    region = check.design.region("footer")
    if region is None or not (region.template or region.missing_text):
        raise Skip("The anatomy has no footer template.")
    layers = [layer for layer in check.dom.texts if region_of(layer.part) == "footer"]
    text = " ".join(" ".join(layer.text.split()) for layer in layers).strip()
    details = {"footer": text, "template": region.template, "missing_text": region.missing_text}
    if not text:
        return Outcome(False, "The source footer is missing.", details)
    if region.missing_text and text.casefold() == " ".join(region.missing_text.split()).casefold():
        if check.spec.footer.source:
            return Outcome(False, f"The footer says no source was given, but the source is "
                                  f"\"{check.spec.footer.source}\".", details)
        return verdict([], "The footer uses the brand's wording for a missing source.", details,
                       note="No source was given.")
    if not region.template or not any(pattern.match(text) for pattern in footer_patterns(region.template)):
        return Outcome(False, f"The footer \"{text}\" does not follow the template \"{region.template}\".", details)
    problems = [f"The footer does not show the {name} \"{value}\""
                for name, value in (("source", check.spec.footer.source), ("basis", check.spec.footer.basis))
                if value and " ".join(value.split()).casefold() not in text.casefold()]
    return verdict(problems, "The source footer is present and follows the template.", details)


def question_marks(check: Check) -> Outcome:
    problems = [f"The {describe(layer)} contains a question mark"
                for layer in check.dom.texts
                if region_of(layer.part) != "logo" and question_marks_in(layer.text)]
    return verdict(problems, "No question mark appears on the image.", {"texts_checked": len(check.dom.texts)})


def max_words(check: Check) -> Outcome:
    rules = check.design.copy_rules
    if rules.max_words is None:
        raise Skip("The brand sets no word limit.")
    counted = [layer for layer in check.dom.texts
               if region_of(layer.part) in rules.max_words_parts and not _generated(layer, _GENERATED_TEXT_ROLES)]
    words = sum(count_words(layer.text) for layer in counted)
    details = {"words": words, "limit": rules.max_words, "parts": list(rules.max_words_parts)}
    if words > rules.max_words:
        return Outcome(False, f"The image has {words} words, the limit is {rules.max_words}.", details)
    return Outcome(True, f"The image has {words} words (limit {rules.max_words}).", details)


def headline(check: Check) -> Outcome:
    region = check.design.region("headline")
    if region is None:
        raise Skip("The anatomy has no headline.")
    layers = [layer for layer in check.dom.texts if region_of(layer.part) == "headline"]
    if not layers:
        return Outcome(False, "There is no headline on the image.", {})
    problems: list[str] = []
    lines = sum(layer.lines for layer in layers)
    role = resolve_text_role(check.design, region.text_role or layers[0].text_role)
    limit = region.max_lines or (role.max_lines if role else None)
    if limit is not None and lines > limit:
        problems.append(f"The headline runs over {lines} lines, the limit is {limit}")
    runs = [run for layer in layers for run in layer.highlight_runs]
    details: dict[str, object] = {"lines": lines, "max_lines": limit, "highlights": [run.text for run in runs]}
    bounds = region.highlight
    if bounds is not None:
        details["highlight_bounds"] = [bounds.min, bounds.max]
        if not bounds.min <= len(runs) <= bounds.max:
            allowed = str(bounds.min) if bounds.min == bounds.max else f"{bounds.min} to {bounds.max}"
            problems.append(f"The headline has {len(runs)} highlighted phrase(s), the brand asks for {allowed}")
        expected = check.roles.get(bounds.role)
        for run in runs:
            if expected is not None and hex_or_none(run.color) != expected:
                problems.append(f"The highlighted phrase \"{run.text}\" is {run.color}, not the "
                                f"{bounds.role} colour {expected}")
    return verdict(problems, "The headline is within its line limit and highlight bounds.", details)


def label_not_tagline(check: Check) -> Outcome:
    region = check.design.region("series_label")
    if region is None or not region.forbid_tagline:
        raise Skip("The brand does not forbid the tagline as series label.")
    tagline = check.bundle.profile.tagline
    if not tagline or not tagline.strip():
        return verdict([], "The series label is not the tagline.", {}, note="The brand has no tagline.")
    problems = [f"The series label \"{shown_text(layer)}\" is the brand's tagline"
                for layer in check.dom.texts
                if region_of(layer.part) == "series_label" and same_phrase(layer.text, tagline)]
    return verdict(problems, "The series label is not the tagline.", {})
