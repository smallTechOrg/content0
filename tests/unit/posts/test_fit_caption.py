"""A191: the pack's caption is the approved one when it fits, else a fitted copy that keeps the hashtags."""

from __future__ import annotations

from content0.posts.pack import extract_hashtags, fit_caption


def test_a_caption_that_fits_is_unchanged() -> None:
    text = "Ship faster.\n\nFewer meetings. #DevTools #AI"
    assert fit_caption(text, "x") == text and fit_caption(text, "linkedin") == text


def test_a_long_caption_is_cut_at_a_sentence_and_keeps_its_hashtags() -> None:
    text = " ".join(f"Sentence number {n} says something useful." for n in range(20)) + "\n\n#AI #DevTools"
    fitted = fit_caption(text, "x")
    assert len(fitted) <= 280
    assert fitted.endswith("\n\n#AI #DevTools")
    assert fitted.split("\n\n")[0].endswith("useful.")       # a whole sentence, not a cut word


def test_one_long_sentence_is_cut_at_a_word_with_an_ellipsis() -> None:
    fitted = fit_caption("word " * 100, "x")
    assert len(fitted) <= 280 and fitted.endswith("…") and not fitted.endswith(" …")


def test_hashtags_beyond_the_channel_limit_are_dropped() -> None:
    text = "Thirty-one tags. " + " ".join(f"#t{n}a" for n in range(31))
    fitted = fit_caption(text, "instagram")
    assert len(extract_hashtags(fitted)) == 30 and "#t30a" not in fitted
