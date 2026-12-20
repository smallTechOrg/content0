"""``check_spec``: the brand rules a spec breaks, before any render."""

from __future__ import annotations

import re

from content0.contracts.brand import BrandBundle
from content0.contracts.preflight import SpecViolation
from content0.contracts.specs import CarouselSpec, ImageSpec, SlideSpec, VideoSpec, slides_of
from content0.design.defaults import resolve_text_role
from content0.preflight.rules.data import visual_problems
from content0.preflight.text import (
    case_problem,
    count_words,
    numbers_missing_from,
    question_marks_in,
    same_phrase,
    share_stated,
    spec_texts,
    visual_texts,
)

__all__ = ["SpecViolation", "check_spec"]


def check_spec(bundle: BrandBundle, spec: ImageSpec | CarouselSpec | VideoSpec,
               source_texts: list[str]) -> list[SpecViolation]:
    """Same word, number and case logic as the preflight rules. Rule names are the preflight rule names
    (plus ``forbidden_words``), so a violation and the later preflight failure read the same."""
    violations: list[SpecViolation] = []
    for index, slide in enumerate(slides_of(spec)):
        violations.extend(SpecViolation(rule=rule, message=message, slide_index=index)
                          for rule, message in _slide_problems(bundle, slide, source_texts))
    return violations


def _slide_problems(bundle: BrandBundle, slide: SlideSpec, source_texts: list[str]) -> list[tuple[str, str]]:
    design, rules = bundle.design, bundle.design.copy_rules
    found: list[tuple[str, str]] = []
    on_image = [text for text in (slide.series_label, slide.headline, *visual_texts(slide.visual)) if text]

    found.extend(("visual_allowed", f"{problem}.") for problem in visual_problems(design, slide.visual)[0])

    region = design.region("headline")
    for phrase in slide.highlight:
        if not phrase.strip() or phrase.casefold() not in slide.headline.casefold():
            found.append(("headline", f"The highlighted phrase \"{phrase}\" does not occur in the headline."))
    if region is not None and region.highlight is not None:
        bounds = region.highlight
        if not bounds.min <= len(slide.highlight) <= bounds.max:
            allowed = str(bounds.min) if bounds.min == bounds.max else f"{bounds.min} to {bounds.max}"
            found.append(("headline", f"The headline has {len(slide.highlight)} highlighted phrase(s), "
                                      f"the brand asks for {allowed}."))

    if slide.visual.type == "stat_rows":
        for number, row in enumerate(slide.visual.rows, start=1):
            stated = share_stated(row.value)
            if stated is not None and abs(stated - row.percent) > 0.5:
                found.append(("numbers_match", f"Row {number} shows \"{row.value}\" but its filled share is "
                                               f"{row.percent:g}%."))
    if rules.numbers_verbatim or design.visuals.rules.only_numbers_from_copy:
        for number in numbers_missing_from(on_image, source_texts):
            found.append(("numbers_match", f"The number \"{number}\" does not occur in the copy."))

    if rules.max_words is not None:
        words = sum(count_words(text) for text in spec_texts(design, slide, list(rules.max_words_parts)))
        if words > rules.max_words:
            found.append(("max_words", f"The image has {words} words, the limit is {rules.max_words}."))

    if rules.forbid_question_marks or design.rule("question_marks") is not None:
        if any(question_marks_in(text) for text in on_image):
            found.append(("question_marks", "The on-image text contains a question mark."))

    for word in rules.forbidden_words:
        pattern = re.compile(rf"(?<!\w){re.escape(word.strip())}(?!\w)", re.IGNORECASE)
        if word.strip() and any(pattern.search(text) for text in on_image):
            found.append(("forbidden_words", f"The on-image text uses the forbidden word \"{word.strip()}\"."))

    headline_role = resolve_text_role(design, (region.text_role if region else None) or "headline")
    case = headline_role.case if headline_role and headline_role.case in ("sentence", "title") else None
    if case is None and rules.case == "sentence":
        case = "sentence"
    problem = case_problem(slide.headline, case) if case else None
    if problem:
        found.append(("text_case", f"The headline {problem}."))

    label_region = design.region("series_label")
    tagline = bundle.profile.tagline
    if (label_region is not None and label_region.forbid_tagline and tagline
            and same_phrase(slide.series_label, tagline)):
        found.append(("label_not_tagline", "The series label is the brand's tagline."))
    return found
