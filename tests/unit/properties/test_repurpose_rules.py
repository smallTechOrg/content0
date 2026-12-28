"""Code checks of repurposing: windows, the verbatim passage, numbers, the format heuristic."""

from __future__ import annotations

from content0.properties import repurpose
from content0.properties.repurpose import RawCandidate
from tests.fakes.replies_properties import ARTICLE_CANDIDATES, article_text


def test_windows_are_at_most_20000_characters_cut_at_a_break_and_cover_the_text() -> None:
    text = "\n\n".join(f"Paragraph {n}. " + "word " * 300 for n in range(60))        # about 95,000 characters
    windows = repurpose.windows_of(text)
    assert [w.id for w in windows] == [f"w{n}" for n in range(1, len(windows) + 1)]
    assert len(windows) == 5 and all(len(w.text) <= repurpose.WINDOW_CHARS for w in windows)
    assert all(w.text.startswith("Paragraph") for w in windows)
    assert sum(len(w.text.split()) for w in windows) == len(text.split())
    assert repurpose.windows_of("short") == [repurpose.Window("w1", "short")]
    assert repurpose.windows_of("   ") == []


def test_a_passage_must_occur_in_the_item_up_to_whitespace_and_the_item_text_is_kept() -> None:
    text = "We measured it.\nOnly 2 of the 14 days\nwere spent building."
    assert repurpose.find_verbatim("Only 2 of the 14 days were spent building.", text) == \
        "Only 2 of the 14 days\nwere spent building."
    assert repurpose.find_verbatim('"We measured it."', text) == "We measured it."
    assert repurpose.find_verbatim("Only 3 of the 14 days", text) is None
    assert repurpose.find_verbatim("", text) is None


def test_numbers_are_normalised() -> None:
    assert repurpose.numbers_in("1,200 teams, 42% and 3.5 days. Year 2026.") == {"1200", "42", "3.5", "2026"}


def test_verify_keeps_verbatim_candidates_and_drops_invented_passages_and_numbers() -> None:
    raw = [RawCandidate(window="w1", **candidate) for candidate in ARTICLE_CANDIDATES]
    verdict = repurpose.verify(raw, article_text(), allow_video=False)
    assert len(verdict.kept) == 4
    assert (verdict.dropped_passage, verdict.dropped_number, verdict.dropped_other) == (1, 1, 0)
    assert [c.format for c in verdict.kept] == ["image", "carousel", "image", "image"]
    assert all(c.passage in article_text() for c in verdict.kept)
    assert verdict.kept[0].slide_points == []


def test_repeats_too_short_passages_and_the_per_window_bound_are_dropped() -> None:
    text = " ".join(f"Sentence number {n} says something useful about shipping." for n in range(20))
    raw = [RawCandidate(window="w1", point=f"Point {n}", passage=f"Sentence number {n} says something useful")
           for n in range(8)]
    raw.append(RawCandidate(window="w1", point="Again", passage="Sentence number 0 says something useful"))
    raw.append(RawCandidate(window="w2", point="Short", passage="Sentence"))
    raw.append(RawCandidate(window="w2", point="", passage="Sentence number 9 says something useful"))
    verdict = repurpose.verify(raw, text, allow_video=False)
    assert len(verdict.kept) == repurpose.MAX_PER_WINDOW
    assert (verdict.dropped_passage, verdict.dropped_other) == (1, 3 + 1 + 1)


def test_the_format_heuristic() -> None:
    assert repurpose.suggested_format("image", ["a", "b", "c"], False) == "carousel"
    assert repurpose.suggested_format("carousel", ["a", "b"], False) == "image"
    assert repurpose.suggested_format("video", [], False) == "image"
    assert repurpose.suggested_format("video", [], True) == "video"
    assert repurpose.suggested_format("image", [], True) == "image"
