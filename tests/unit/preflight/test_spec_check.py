"""``check_spec`` and the word, number and case logic it shares with the rules."""

from __future__ import annotations

from typing import Any

import pytest

from content0.contracts.specs import CarouselSpec, SlideSpec, VideoSpec
from content0.preflight.spec_check import check_spec
from content0.preflight.text import case_problem, count_words, extract_numbers, numbers_missing_from, share_stated
from tests.fixtures.preflight.builders import SOURCES, TAGLINE, good_spec, make_bundle


def spec_with(**changes: Any) -> SlideSpec:
    return SlideSpec.model_validate({**good_spec().model_dump(), **changes})


def rules_of(spec: Any, bundle: Any = None, sources: list[str] | None = None) -> list[str]:
    return [item.rule for item in check_spec(bundle or make_bundle(), spec, SOURCES if sources is None else sources)]


def test_a_spec_that_follows_the_brand_has_no_violation() -> None:
    assert check_spec(make_bundle(), good_spec(), SOURCES) == []


@pytest.mark.parametrize(("changes", "rule", "needle"), [
    ({"headline": "Do teams ship 68% faster?"}, "question_marks", "question mark"),
    ({"headline": "Teams ship 72% faster", "highlight": []}, "numbers_match", "72%"),
    ({"highlight": ["much quicker"]}, "headline", "much quicker"),
    ({"highlight": ["68% faster", "small batches"]}, "headline", "2 highlighted"),
    ({"series_label": TAGLINE.lower()}, "label_not_tagline", "tagline"),
    ({"headline": "teams ship 68% faster with small batches"}, "text_case", "capital letter"),
    ({"headline": " ".join(["Word"] + ["word"] * 27), "highlight": []}, "max_words", "36 words"),
    ({"visual": {"type": "stat_rows", "rows": [{"value": "68%", "percent": 40},
                                                {"value": "68%", "percent": 68}]}}, "numbers_match", "Row 1"),
    ({"visual": {"type": "steps", "steps": [{"title": f"Step {n}"} for n in "abcdef"]}}, "visual_allowed",
     "6 steps"),
])
def test_each_broken_brand_rule_is_named(changes: dict[str, Any], rule: str, needle: str) -> None:
    violations = check_spec(make_bundle(), spec_with(**changes), SOURCES)
    assert [item.rule for item in violations] == [rule]
    assert needle in violations[0].message and violations[0].slide_index == 0


def test_forbidden_words_match_whole_words_only() -> None:
    def forbid(data: dict[str, Any]) -> None:
        data["copy_rules"]["forbidden_words"] = ["ship", "synergy"]
    bundle = make_bundle(forbid)
    violations = check_spec(bundle, good_spec(), SOURCES)
    assert [(item.rule, "\"ship\"" in item.message) for item in violations] == [("forbidden_words", True)]
    assert rules_of(spec_with(headline="Teams get 68% faster with small batches",
                              visual={"type": "hero_number", "value": "68%", "caption": "of all shipments"}),
                    bundle) == []


def test_rules_the_brand_does_not_have_are_not_applied() -> None:
    def relaxed(data: dict[str, Any]) -> None:
        data["copy_rules"].update(forbid_question_marks=False, max_words=None, numbers_verbatim=False)
        data["visuals"]["rules"]["only_numbers_from_copy"] = False
        data["preflight"] = []
        data["text_roles"]["headline"]["case"] = "as_given"
        data["anatomy"]["regions"][1]["forbid_tagline"] = False
    spec = spec_with(headline="why do 99 teams " + " ".join(["go"] * 33) + "?", highlight=[],
                     series_label=TAGLINE)
    assert rules_of(spec, make_bundle(relaxed)) == []
    assert set(rules_of(spec)) == {"question_marks", "numbers_match", "max_words", "text_case", "label_not_tagline"}


def test_a_visual_type_the_brand_does_not_allow_is_a_violation() -> None:
    def quotes_only(data: dict[str, Any]) -> None:
        data["visuals"]["allowed"] = [v for v in data["visuals"]["allowed"] if v["type"] == "quote"]
    violations = check_spec(make_bundle(quotes_only), good_spec(), SOURCES)
    assert violations[0].rule == "visual_allowed" and "allowed: quote" in violations[0].message


def test_carousel_and_video_violations_carry_their_slide_index() -> None:
    bad = spec_with(headline="Is it 68% faster?", highlight=[])
    carousel = CarouselSpec(slides=[good_spec(), good_spec(), bad])
    assert [(item.rule, item.slide_index) for item in check_spec(make_bundle(), carousel, SOURCES)] == [
        ("question_marks", 2)]
    video = VideoSpec.model_validate({"scenes": [{"slide": good_spec().model_dump()}, {"slide": bad.model_dump()}]})
    assert [(item.rule, item.slide_index) for item in check_spec(make_bundle(), video, SOURCES)] == [
        ("question_marks", 1)]


def test_numbers_need_a_source_and_xss_shaped_text_is_only_data() -> None:
    assert rules_of(good_spec(), sources=[]) == ["numbers_match"]
    spec = spec_with(headline="Teams ship <img src=x onerror=alert(document.cookie)> faster", highlight=[])
    assert check_spec(make_bundle(), spec, SOURCES) == []


@pytest.mark.parametrize(("text", "expected"), [
    ("68% of 1,200 teams", [("68", "%"), ("1200", "")]),
    ("68 percent, 4.50x, 3 times, 10k and 2,5 per cent", [("68", "%"), ("4.5", "x"), ("3", "x"), ("10", "k"),
                                                         ("2.5", "%")]),
    ("no digits here", []),
    ("Q3 grew 007 points", [("3", ""), ("7", "")]),
])
def test_numbers_are_read_with_their_unit(text: str, expected: list[tuple[str, str]]) -> None:
    assert [(number.value, number.unit) for number in extract_numbers(text)] == expected


def test_number_matching_word_counting_shares_and_case() -> None:
    assert numbers_missing_from(["68%", "1,200 teams", "3x"], ["68 percent of 1200; 3 times"]) == []
    assert numbers_missing_from(["68%", "68%", "5"], ["68 of them"]) == ["68%", "5"]
    assert count_words("  One, two — three: 4 · five!  ") == 5
    assert count_words("") == 0
    assert share_stated("68%") == 68 and share_stated("3 of 5") == 60 and share_stated("1 in 4") == 25
    assert share_stated("EUR 4m") is None
    assert case_problem("FIELD NOTES", "upper") is None and case_problem("Field notes", "upper")
    assert case_problem("Field Notes From Many Teams", "title") is None
    assert case_problem("Field notes from teams", "title")
    assert case_problem("anything Goes", "as_given") is None and case_problem("68%", "upper") is None
    assert case_problem("iOS teams ship faster", "sentence") is None
