from __future__ import annotations

import pytest

from content0.design.color import (
    BLACK,
    WHITE,
    color_distance,
    contrast_ratio,
    css_to_hex,
    is_hex,
    nearest,
    normalize_hex,
    parse_hex,
    readable_on,
    relative_luminance,
    to_hex,
)

MID_GREY = "#777777"
NAVY = "#102040"
CREAM = "#F4F0E6"


def test_hex_parsing_accepts_long_short_and_unprefixed_forms() -> None:
    assert parse_hex("#102040") == (16, 32, 64)
    assert parse_hex("102040") == (16, 32, 64)
    assert parse_hex("#abc") == (170, 187, 204)
    assert to_hex((16, 32, 64)) == "#102040"
    assert normalize_hex("#f4f0e6") == CREAM


@pytest.mark.parametrize("bad", ["", "#12", "#GGGGGG", "red", "#1234567"])
def test_hex_parsing_refuses_anything_else(bad: str) -> None:
    assert is_hex(bad) is False
    with pytest.raises(ValueError):
        parse_hex(bad)


def test_luminance_of_black_and_white() -> None:
    assert relative_luminance(BLACK) == pytest.approx(0.0)
    assert relative_luminance(WHITE) == pytest.approx(1.0)


def test_contrast_ratio_matches_the_wcag_reference_values() -> None:
    assert contrast_ratio(BLACK, WHITE) == pytest.approx(21.0)
    assert contrast_ratio(WHITE, BLACK) == pytest.approx(21.0)
    assert contrast_ratio(MID_GREY, MID_GREY) == pytest.approx(1.0)
    assert contrast_ratio(MID_GREY, WHITE) == pytest.approx(4.48, abs=0.01)   # the classic "just fails AA" grey


def test_readable_on_picks_the_candidate_with_more_contrast() -> None:
    assert readable_on(NAVY) == WHITE
    assert readable_on(CREAM) == BLACK
    assert readable_on(NAVY, [CREAM, BLACK]) == CREAM
    with pytest.raises(ValueError):
        readable_on(NAVY, [])


def test_colour_distance_is_zero_for_equal_colours_and_symmetric() -> None:
    assert color_distance(NAVY, NAVY) == 0
    assert color_distance(NAVY, CREAM) == pytest.approx(color_distance(CREAM, NAVY))
    assert color_distance(BLACK, WHITE) > color_distance(BLACK, MID_GREY) > color_distance(BLACK, "#010101")


def test_nearest_finds_the_closest_palette_colour() -> None:
    assert nearest("#112141", [CREAM, NAVY])[0] == NAVY  # type: ignore[index]
    assert nearest(NAVY, []) is None


def test_computed_css_colours_become_hex() -> None:
    assert css_to_hex("rgb(16, 32, 64)") == NAVY
    assert css_to_hex("rgba(16, 32, 64, 0.5)") == NAVY
    assert css_to_hex("rgba(0, 0, 0, 0)") is None
    assert css_to_hex("transparent") is None
    assert css_to_hex("#abc") == "#AABBCC"
    assert css_to_hex("not a colour") is None
