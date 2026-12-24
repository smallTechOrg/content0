"""Word, number and case logic shared by the preflight rules and ``check_spec``."""

from __future__ import annotations

import re
from dataclasses import dataclass

from content0.contracts.design_system import DesignSystem
from content0.contracts.specs import SlideSpec, Visual

QUESTION_MARKS = "?？¿؟⁈⁉‽"

_NUMBER = re.compile(
    r"(?<![\d.,])"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)"
    r"(?P<unit>\s?%|\s?(?:percent|per\s?cent|pct)\b|\s?(?:×|times\b)|[A-Za-z]{1,3}\b)?",
    re.IGNORECASE,
)
_OF = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:/|of|out of|in)\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_PERCENT_WORDS = {"percent", "per cent", "pct", "%"}


@dataclass(frozen=True)
class Number:
    raw: str        # as written, with its unit
    value: str      # canonical digits, "." as decimal point
    unit: str       # "%", a short attached unit in lower case, or ""


def count_words(text: str) -> int:
    """Whitespace-separated tokens that hold at least one letter or digit."""
    return sum(1 for token in text.split() if any(ch.isalnum() for ch in token))


def question_marks_in(text: str) -> int:
    return sum(text.count(mark) for mark in QUESTION_MARKS)


def _canonical(number: str) -> str:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", number):
        number = number.replace(",", "")
    else:
        number = number.replace(",", ".")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    number = number.lstrip("0")
    if not number or number.startswith("."):
        number = "0" + number
    return number


def _unit(raw: str | None) -> str:
    unit = " ".join((raw or "").lower().split())
    if unit in _PERCENT_WORDS:
        return "%"
    if unit in ("×", "times", "x"):
        return "x"
    return unit


def extract_numbers(text: str) -> list[Number]:
    """Every number in ``text`` with its percent sign or short attached unit."""
    return [Number(raw=match.group(0).strip(), value=_canonical(match.group("num")),
                   unit=_unit(match.group("unit")))
            for match in _NUMBER.finditer(text)]


def numbers_missing_from(texts: list[str], sources: list[str]) -> list[str]:
    """The numbers of ``texts`` (as written) that do not occur in ``sources``.

    A number with a unit must occur with the same unit; a bare number may occur with any unit.
    """
    known = [number for source in sources for number in extract_numbers(source)]
    values = {number.value for number in known}
    pairs = {(number.value, number.unit) for number in known}
    missing: list[str] = []
    for text in texts:
        for number in extract_numbers(text):
            found = (number.value, number.unit) in pairs if number.unit else number.value in values
            if not found and number.raw not in missing:
                missing.append(number.raw)
    return missing


def share_stated(value: str) -> float | None:
    """The share (0-100) a stat value states: "68%" is 68, "3 of 5" is 60. None when it states none."""
    for number in extract_numbers(value):
        if number.unit == "%":
            return float(number.value)
    match = _OF.search(value)
    if match:
        whole = float(match.group(2).replace(",", "."))
        if whole > 0:
            return float(match.group(1).replace(",", ".")) / whole * 100
    return None


def case_problem(text: str, case: str) -> str | None:
    """Why ``text`` does not follow ``case`` (``sentence``, ``upper``, ``title``, ``as_given``), or None."""
    words = _WORD.findall(text)
    if not words or case == "as_given":
        return None
    if case == "upper":
        return None if text == text.upper() else "is not uppercase"
    if case == "sentence":
        stripped = text.lstrip(" \t\n\"'“‘([")
        first = stripped[:1]
        if first.isalpha() and first.islower() and not any(ch.isupper() for ch in words[0]):
            return "does not start with a capital letter"
        if len(words) >= 2 and sum(len(word) for word in words) >= 6 and text == text.upper():
            return "is all capitals, not sentence case"
        rest = [word for word in words[1:] if len(word) >= 4 and word != word.upper()]
        if len(rest) >= 3 and all(word[0].isupper() for word in rest):
            return "is title case, not sentence case"
        return None
    if case == "title":
        lower = [word for word in words if len(word) >= 4 and word[0].islower()]
        return f"is not title case (\"{lower[0]}\")" if lower else None
    return None


def visual_texts(visual: Visual) -> list[str]:
    """Every text a visual puts on the image."""
    texts: list[str | None]
    if visual.type == "hero_number":
        texts = [visual.value, visual.caption]
    elif visual.type == "stat_rows":
        texts = [part for row in visual.rows for part in (row.value, row.caption)]
    elif visual.type == "compare_bars":
        texts = [part for bar in visual.bars for part in (bar.label, bar.value_text)] + [visual.axis_label]
    elif visual.type == "ranked_bars":
        texts = [part for bar in visual.bars for part in (bar.label, bar.value_text)]
    elif visual.type == "steps":
        texts = [part for step in visual.steps for part in (step.title, step.detail)]
    else:
        texts = [visual.text, visual.attribution]
    return [text for text in texts if text]


def footer_text(design: DesignSystem, slide: SlideSpec) -> str:
    """The footer the template gives for a slide (the "missing source" wording without a source)."""
    region = design.region("footer")
    if region is None:
        return ""
    if not slide.footer.source:
        return region.missing_text or ""
    template = region.template or ""
    return template.replace("{source}", slide.footer.source).replace("{basis}", slide.footer.basis or "")


def spec_texts(design: DesignSystem, slide: SlideSpec, parts: list[str]) -> list[str]:
    """The on-image texts of the named anatomy parts, from the spec."""
    texts: list[str] = []
    for part in parts:
        if part == "headline":
            texts.append(slide.headline)
        elif part == "series_label":
            texts.append(slide.series_label)
        elif part == "hero_visual":
            texts.extend(visual_texts(slide.visual))
        elif part == "footer":
            texts.append(footer_text(design, slide))
    return [text for text in texts if text]


def same_phrase(a: str, b: str) -> bool:
    """Equal apart from case, punctuation and spacing."""
    def key(value: str) -> str:
        return "".join(ch for ch in value.casefold() if ch.isalnum())
    return bool(key(a)) and key(a) == key(b)
