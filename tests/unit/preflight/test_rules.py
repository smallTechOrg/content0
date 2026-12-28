"""Every preflight rule: it passes on a clean page and names the failure on a broken one."""

from __future__ import annotations

from typing import Any

import pytest

from content0.contracts.design_system import PREFLIGHT_RULES
from content0.contracts.render import Box, DomReport, HighlightRun, ImageLayer
from content0.contracts.specs import SlideSpec
from content0.design.color import contrast_ratio, to_hex
from tests.fixtures.preflight.builders import (
    HEIGHT,
    INK,
    LEAF,
    MIST,
    OFF_PALETTE,
    PAPER,
    SAFE,
    SIGNAL,
    TAGLINE,
    WIDTH,
    context,
    good_dom,
    good_spec,
    layer,
    make_bundle,
    make_png,
    result,
    run,
    shape,
    text,
)

CONTENT = WIDTH - 2 * SAFE


def failed(rule: str, dom: DomReport | None = None, **kwargs: Any):
    report = run(kwargs.pop("bundle", None), dom, **kwargs)
    found = result(report, rule)
    assert found.status == "fail", f"{rule}: {found.status}: {found.message}"
    assert not report.passed
    return found


def passed(rule: str, dom: DomReport | None = None, **kwargs: Any):
    found = result(run(kwargs.pop("bundle", None), dom, **kwargs), rule)
    assert found.status == "pass", f"{rule}: {found.status}: {found.message}"
    return found


def test_a_clean_page_passes_every_rule_and_yields_one_result_per_rule() -> None:
    report = run()
    assert report.passed
    assert sorted(item.rule for item in report.results) == sorted(PREFLIGHT_RULES)
    by_status = {item.rule: item.status for item in report.results}
    assert by_status.pop("motion") == "skipped"          # a still has no motion
    assert set(by_status.values()) == {"pass"}
    assert all(item.label and item.message for item in report.results)


# --- canvas_size -----------------------------------------------------------------------------------------------

def test_canvas_size_fails_on_a_wrong_png_size() -> None:
    found = failed("canvas_size", png=make_png(1080, 1080))
    assert "1080x1080" in found.message and "1080x1350" in found.message
    assert found.details["expected"] == [1080, 1350] and found.details["png"] == [1080, 1080]


def test_canvas_size_fails_when_the_page_measured_another_size() -> None:
    dom = good_dom()
    dom.width = 1000
    assert "1000x1350" in failed("canvas_size", dom).message


def test_canvas_size_is_skipped_for_an_unknown_size_and_for_an_unreadable_png() -> None:
    dom = good_dom()
    dom.size_key = "billboard"
    found = result(run(None, dom), "canvas_size")
    assert found.status == "skipped" and "billboard" in found.message
    broken = result(run(png=b"not a png"), "canvas_size")
    assert broken.status == "skipped" and "PNG" in broken.message


def odd_size(data: dict[str, Any]) -> None:
    data["sizes"][0]["width"] = 1081


def test_canvas_size_accepts_one_pixel_of_padding_on_an_odd_dimension_for_video_only() -> None:
    bundle = make_bundle(odd_size)
    dom = good_dom()
    dom.width = 1081
    padded = make_png(1082, HEIGHT)
    video = result(run(bundle, dom, png=padded, ctx=context(kind="video_scene", padded=True)), "canvas_size")
    assert video.status == "pass" and "padding" in video.message and video.details["padded"] is True
    still = result(run(bundle, dom, png=padded), "canvas_size")
    assert still.status == "fail"
    two_pixels = result(run(bundle, dom, png=make_png(1083, HEIGHT), ctx=context(kind="video_scene")), "canvas_size")
    assert two_pixels.status == "fail"
    even = result(run(None, None, png=make_png(1081, HEIGHT), ctx=context(kind="video_scene")), "canvas_size")
    assert even.status == "fail"                         # an even dimension is never padded


# --- safe_margin -----------------------------------------------------------------------------------------------

def test_safe_margin_fails_for_a_box_40_px_from_the_edge_with_a_48_px_margin() -> None:
    dom = good_dom()
    layer(dom, "caption").box = Box(x=40, y=780, w=600, h=40)
    found = failed("safe_margin", dom)
    assert "40 px from the edge" in found.message and "48" in found.message
    assert found.details["offenders"][0]["distance_px"] == 40


@pytest.mark.parametrize("box", [(SAFE, 1280, 300, 60), (800, 600, 260, 60), (SAFE, 20, 100, 20)])
def test_safe_margin_checks_shapes_and_every_edge(box: tuple[float, float, float, float]) -> None:
    dom = good_dom()
    dom.shapes.append(shape("bar", "data_mark", box))
    assert "shape" in failed("safe_margin", dom).message


def test_safe_margin_checks_the_logo_and_takes_the_margin_from_the_design_system() -> None:
    dom = good_dom()
    dom.images[0].box = Box(x=432, y=30, w=216, h=54)
    assert "logo" in failed("safe_margin", dom).message

    def smaller(data: dict[str, Any]) -> None:
        data["margins"]["safe_px"] = 24
    passed("safe_margin", dom, bundle=make_bundle(smaller))


# --- fonts -----------------------------------------------------------------------------------------------------

def test_fonts_fails_for_a_family_outside_the_allowed_list() -> None:
    dom = good_dom()
    layer(dom, "caption").font_family = "Comic Neue"
    found = failed("fonts", dom)
    assert "Comic Neue" in found.message and "not an allowed family" in found.message


def test_fonts_fails_when_an_allowed_family_did_not_load() -> None:
    dom = good_dom()
    layer(dom, "headline").font_loaded = False
    assert "did not load" in failed("fonts", dom).message


def test_fonts_fails_for_the_wrong_weight_and_for_another_allowed_family_than_the_role_names() -> None:
    dom = good_dom()
    layer(dom, "headline").font_weight = 400
    assert "weight 400" in failed("fonts", dom).message

    def two_families(data: dict[str, Any]) -> None:
        data["fonts"]["families"].append("Second Face")
    dom = good_dom()
    layer(dom, "footer").font_family = "Second Face"
    assert "its role \"footer\" names" in failed("fonts", dom, bundle=make_bundle(two_families)).message


def test_fonts_reads_a_computed_family_list_and_follows_role_fallbacks() -> None:
    dom = good_dom()
    for item in dom.texts:
        item.font_family = f"\"{item.font_family}\", sans-serif"
    passed("fonts", dom)                                  # hero_number and caption fall back to headline and body
    layer(dom, "caption").text_role = "made_up"
    assert "does not define" in failed("fonts", dom).message


def test_fonts_accepts_the_fallback_family_only_when_the_brand_allows_fallback() -> None:
    dom = good_dom()
    layer(dom, "caption").font_family = "Spare Face"

    def fallback(data: dict[str, Any]) -> None:
        data["fonts"].update(on_missing="fallback", fallback_family="Spare Face")
    found = passed("fonts", dom, bundle=make_bundle(fallback))
    assert "fallback" in found.message
    failed("fonts", dom)


# --- logo ------------------------------------------------------------------------------------------------------

def test_logo_fails_when_missing_and_passes_with_a_note_when_not_required() -> None:
    dom = good_dom()
    dom.images = []
    assert "missing" in failed("logo", dom).message

    def optional(data: dict[str, Any]) -> None:
        data["anatomy"]["regions"][0]["required"] = False
    found = passed("logo", dom, bundle=make_bundle(optional))
    assert "No logo" in found.message


def test_logo_fails_for_the_other_grounds_file() -> None:
    dom = good_dom()
    dom.images[0].file_id = "f_logo_light"
    assert "dark ground" in failed("logo", dom).message


def test_logo_fails_when_stretched_but_allows_one_percent() -> None:
    dom = good_dom()
    dom.images[0].box = Box(x=432, y=SAFE, w=216, h=60)
    assert "proportions" in failed("logo", dom).message
    dom.images[0].box = Box(x=432, y=SAFE, w=217.5, h=54)      # 0.7% off
    passed("logo", dom)


def test_logo_fails_for_a_file_of_other_proportions_below_minimum_height_or_without_clear_space() -> None:
    dom = good_dom()
    dom.images[0].natural_ratio = 3.0
    dom.images[0].box = Box(x=432, y=SAFE, w=162, h=54)
    assert "uploaded logo" in failed("logo", dom).message

    dom = good_dom()
    dom.images[0].box = Box(x=500, y=SAFE, w=80, h=20)
    assert "minimum is 24 px" in failed("logo", dom).message

    dom = good_dom()
    layer(dom, "series_label").box = Box(x=SAFE, y=110, w=CONTENT, h=30)   # 8 px under the logo, needs 27
    assert "clear space" in failed("logo", dom).message


def test_logo_fails_when_the_mode_has_no_uploaded_logo() -> None:
    bundle = make_bundle()
    del bundle.logos["dark"]
    assert "no uploaded logo" in failed("logo", bundle=bundle).message


# --- color_mode ------------------------------------------------------------------------------------------------

def test_color_mode_fails_for_the_wrong_ground_the_wrong_body_text_and_an_unknown_mode() -> None:
    dom = good_dom()
    dom.background = PAPER
    assert "canvas ground" in failed("color_mode", dom).message

    dom = good_dom()
    layer(dom, "headline").color = MIST
    assert "text colour" in failed("color_mode", dom).message

    dom = good_dom()
    dom.mode = "sepia"
    assert "sepia" in failed("color_mode", dom).message


def test_color_mode_passes_in_the_light_mode_with_its_own_colours() -> None:
    dom = good_dom()
    dom.mode, dom.background = "light", "rgb(247, 245, 240)"
    for item in dom.texts:
        item.color = INK
    dom.images[0].file_id = "f_logo_light"
    passed("color_mode", dom, png=make_png(ground=PAPER))


# --- approved_colors -------------------------------------------------------------------------------------------

def test_approved_colors_fails_for_a_layer_colour_outside_the_palette() -> None:
    dom = good_dom()
    layer(dom, "caption").color = OFF_PALETTE
    found = failed("approved_colors", dom)
    assert OFF_PALETTE in found.message and "not in the palette" in found.message

    dom = good_dom()
    dom.shapes[0].stroke, dom.shapes[0].stroke_width = "#123456", 2
    assert "stroke" in failed("approved_colors", dom).message

    dom = good_dom()
    layer(dom, "headline").highlight_runs = [HighlightRun(text="68% faster", color="#00FF00")]
    assert "highlight" in failed("approved_colors", dom).message


def test_approved_colors_fails_for_a_dominant_png_colour_outside_the_palette() -> None:
    png = make_png(rects=[((100, 600, 200, 100), OFF_PALETTE)])          # 1.4% of the canvas
    found = failed("approved_colors", png=png)
    assert OFF_PALETTE in found.message and "1.4%" in found.message
    assert any(entry["color"] == OFF_PALETTE for entry in found.details["dominant"])


def test_approved_colors_ignores_the_logo_box_small_specks_and_near_palette_pixels() -> None:
    passed("approved_colors")                                             # good_png has an off-palette logo
    speck = make_png(rects=[((100, 600, 60, 60), OFF_PALETTE)])           # 0.25%: below the 0.5% floor
    passed("approved_colors", png=speck)
    near = make_png(ground="#111921")                                     # one level off the ground colour
    passed("approved_colors", png=near)


def test_approved_colors_still_reports_layer_colours_when_the_png_is_unreadable() -> None:
    dom = good_dom()
    layer(dom, "caption").color = OFF_PALETTE
    assert failed("approved_colors", dom, png=b"broken").details["png"]
    assert result(run(png=b"broken"), "approved_colors").status == "skipped"


# --- contrast --------------------------------------------------------------------------------------------------

def grey_with_ratio(target: float, ground: str) -> str:
    return min((to_hex((v, v, v)) for v in range(256)), key=lambda c: abs(contrast_ratio(c, ground) - target))


def test_contrast_fails_for_text_with_contrast_2_1() -> None:
    dom = good_dom()
    layer(dom, "caption").color = grey_with_ratio(2.1, INK)
    found = failed("contrast", dom)
    assert "contrast 2.1" in found.message and "needs 3" in found.message      # 32 px counts as display size
    assert any(entry["ratio"] == pytest.approx(2.1, abs=0.06) for entry in found.details["layers"])


def test_contrast_needs_4_5_below_display_size_and_3_at_display_size() -> None:
    colour = grey_with_ratio(3.6, INK)
    dom = good_dom()
    layer(dom, "headline").color = colour                # 92 px
    layer(dom, "caption").color = colour                 # 32 px
    passed("contrast", dom)
    layer(dom, "footer").color = colour                  # 22 px regular
    found = failed("contrast", dom)
    assert "footer" in found.message and "needs 4.5" in found.message
    layer(dom, "footer").font_weight = 700               # 22 px bold is display size
    passed("contrast", dom)


def test_contrast_is_measured_against_the_shape_behind_the_text() -> None:
    dom = good_dom()
    dom.shapes.append(shape("card", "card", (SAFE, 770, CONTENT, 60), fill=PAPER))
    found = failed("contrast", dom)                      # paper caption on a paper card
    assert "caption" in found.message and "card" in found.message
    layer(dom, "caption").color = INK
    passed("contrast", dom)


def test_contrast_checks_highlight_runs_and_honours_the_brands_display_size_colour_rule() -> None:
    dom = good_dom()
    dom.mode, dom.background = "light", PAPER
    for item in dom.texts:
        item.color = INK
    dom.images[0].file_id = "f_logo_light"
    assert contrast_ratio(SIGNAL, PAPER) < 3.5
    low = grey_with_ratio(2.0, PAPER)
    layer(dom, "headline").highlight_runs = [HighlightRun(text="68% faster", color=low)]
    assert "highlight" in failed("contrast", dom, png=make_png(ground=PAPER)).message

    def sanctioned(data: dict[str, Any]) -> None:
        data["palette"].append({"token": "glow", "name": "Glow", "hex": low, "usage": ""})
        data["modes"]["light"]["roles"]["highlight"] = "glow"
        data["color_rules"].append({"kind": "text_color_min_role", "role": "highlight", "modes": ["light"],
                                    "text_roles": ["headline"]})
    found = passed("contrast", dom, bundle=make_bundle(sanctioned), png=make_png(ground=PAPER))
    assert "accepted" in found.message
    layer(dom, "caption").color = low                    # the rule names the headline only
    failed("contrast", dom, bundle=make_bundle(sanctioned), png=make_png(ground=PAPER))


# --- numbers_match ---------------------------------------------------------------------------------------------

def test_numbers_match_fails_for_a_number_absent_from_the_copy() -> None:
    dom = good_dom()
    layer(dom, "hero_number").text = "72%"
    found = failed("numbers_match", dom)
    assert "72%" in found.message and found.details["missing"] == ["72%"]


def test_numbers_match_needs_the_unit_and_reads_percent_words() -> None:
    dom = good_dom()
    assert "68%" in failed("numbers_match", dom, ctx=context(source_texts=["We surveyed 68 teams."])).message
    passed("numbers_match", dom, ctx=context(source_texts=["68 percent of teams ship faster."]))
    layer(dom, "caption").text = "of 1,200 teams"
    passed("numbers_match", dom)                         # 1,200 is in the source as n=1,200
    layer(dom, "caption").text = "of 1,300 teams"
    failed("numbers_match", dom)


def test_numbers_match_skips_the_footer_and_generated_step_numbers() -> None:
    dom = good_dom()
    dom.texts.append(text("step_number", "7", (SAFE, 940, 60, 40), role="step_number", weight=600))
    passed("numbers_match", dom)                         # footer has 2024; the step number is an ordinal
    assert passed("max_words", dom).details["words"] == 15


def stat_spec(percent: float) -> SlideSpec:
    data = good_spec().model_dump()
    data["visual"] = {"type": "stat_rows", "rows": [{"value": "68%", "percent": percent, "caption": "ship faster"},
                                                    {"value": "3 of 5", "percent": 60, "caption": "deploy daily"}]}
    return SlideSpec.model_validate(data)


def test_numbers_match_fails_when_a_stat_rows_filled_share_differs_from_its_number() -> None:
    sources = context(source_texts=["68% ship faster. 3 of 5 deploy daily."])
    passed("numbers_match", spec=stat_spec(68), ctx=sources)
    assert "Row 1" in failed("numbers_match", spec=stat_spec(50), ctx=sources).message


def dots_dom(filled: list[int]) -> DomReport:
    """Two stat rows of five dots; ``filled`` dots per row are drawn in the highlight colour."""
    dom = good_dom()
    dom.shapes = [shape("data_mark", "highlight" if n < count else "empty_mark",
                        (SAFE + n * 40, 860 + row * 80, 24, 24), fill=SIGNAL if n < count else MIST)
                  for row, count in enumerate(filled) for n in range(5)]
    return dom


def test_numbers_match_counts_the_filled_marks_that_were_really_drawn() -> None:
    sources = context(source_texts=["68% ship faster. 3 of 5 deploy daily."])
    found = passed("numbers_match", dots_dom([3, 3]), spec=stat_spec(68), ctx=sources)     # 68% of 5 is 3.4
    assert [row["filled"] for row in found.details["stat_rows"]] == [3, 3]
    wrong = failed("numbers_match", dots_dom([5, 3]), spec=stat_spec(68), ctx=sources)
    assert "5 of 5 marks are filled" in wrong.message
    half = stat_spec(68)
    half.visual.rows[0].value, half.visual.rows[0].percent = "50%", 50                     # 2.5 dots: 2 or 3
    fifty = context(source_texts=["50% ship 68% faster. 3 of 5 deploy daily."])
    passed("numbers_match", dots_dom([2, 3]), spec=half, ctx=fifty)
    passed("numbers_match", dots_dom([3, 3]), spec=half, ctx=fifty)
    failed("numbers_match", dots_dom([4, 3]), spec=half, ctx=fifty)


def test_numbers_match_counts_an_outlined_mark_with_no_fill_as_empty() -> None:
    """The renderer draws an empty mark as a ring (a border, no fill): that is not a filled mark."""
    sources = context(source_texts=["68% ship faster. 3 of 5 deploy daily."])
    rings = dots_dom([3, 3])
    for mark in rings.shapes:
        if mark.role == "empty_mark":
            mark.fill, mark.stroke, mark.stroke_width = None, MIST, 2
    found = passed("numbers_match", rings, spec=stat_spec(68), ctx=sources)
    assert [row["filled"] for row in found.details["stat_rows"]] == [3, 3]
    wrong = dots_dom([5, 3])
    for mark in wrong.shapes:
        if mark.role == "empty_mark":
            mark.fill = None
    assert "5 of 5 marks are filled" in failed("numbers_match", wrong, spec=stat_spec(68), ctx=sources).message


# --- source_footer ---------------------------------------------------------------------------------------------

def test_source_footer_fails_when_missing_or_off_template() -> None:
    dom = good_dom()
    dom.texts = [item for item in dom.texts if item.part != "footer"]
    assert "missing" in failed("source_footer", dom).message
    dom = good_dom()
    layer(dom, "footer").text = "Example Survey, 2024"
    assert "does not follow the template" in failed("source_footer", dom).message


def test_source_footer_passes_with_a_note_for_the_brands_missing_source_wording() -> None:
    dom = good_dom()
    layer(dom, "footer").text = "Source: [source not provided]"
    spec = good_spec()
    spec.footer.source = spec.footer.basis = None
    found = passed("source_footer", dom, spec=spec)
    assert "No source was given" in found.message
    assert "no source was given, but" in failed("source_footer", dom).message      # the spec has a source


def test_source_footer_accepts_a_source_without_basis_and_checks_it_shows_the_given_source() -> None:
    dom = good_dom()
    layer(dom, "footer").text = "Source: Example Survey 2024"
    spec = good_spec()
    spec.footer.basis = None
    passed("source_footer", dom, spec=spec)
    spec.footer.source = "Another Report"
    assert "Another Report" in failed("source_footer", dom, spec=spec).message


def test_source_footer_is_skipped_when_the_anatomy_has_no_footer_template() -> None:
    def no_footer(data: dict[str, Any]) -> None:
        data["anatomy"]["regions"] = [r for r in data["anatomy"]["regions"] if r["part"] != "footer"]
    assert result(run(make_bundle(no_footer)), "source_footer").status == "skipped"


# --- question_marks, max_words ---------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["Do small batches ship faster?", "Ship faster？"])
def test_question_marks_fails_for_a_question_mark_in_the_headline(value: str) -> None:
    dom = good_dom()
    layer(dom, "headline").text = value
    found = failed("question_marks", dom)
    assert "headline" in found.message and "question mark" in found.message


def test_max_words_fails_at_36_words_with_a_limit_of_35_and_passes_at_35() -> None:
    dom = good_dom()
    layer(dom, "headline").text = " ".join(["word"] * 28)             # + "68%" + 7 caption words = 36
    found = failed("max_words", dom)
    assert found.details == {"words": 36, "limit": 35, "parts": ["headline", "hero_visual"]}
    assert "36 words" in found.message
    layer(dom, "headline").text = " ".join(["word"] * 27) + " - ·"   # punctuation alone is no word
    assert passed("max_words", dom).details["words"] == 35


def test_max_words_does_not_count_label_or_footer_and_is_skipped_without_a_limit() -> None:
    dom = good_dom()
    layer(dom, "series_label").text = " ".join(["label"] * 40)
    layer(dom, "footer").text = "Source: " + " ".join(["long"] * 40)
    passed("max_words", dom)

    def no_limit(data: dict[str, Any]) -> None:
        data["copy_rules"]["max_words"] = None
    assert result(run(make_bundle(no_limit)), "max_words").status == "skipped"


# --- anatomy ---------------------------------------------------------------------------------------------------

def test_anatomy_fails_with_the_footer_above_the_headline() -> None:
    dom = good_dom()
    layer(dom, "footer").box = Box(x=SAFE, y=180, w=CONTENT, h=30)
    found = failed("anatomy", dom)
    assert "footer is above the" in found.message
    assert found.details["order"] == ["logo", "series_label", "headline", "hero_visual", "footer"]


def test_anatomy_fails_for_a_missing_required_region_and_for_a_region_drawn_twice() -> None:
    dom = good_dom()
    dom.texts = [item for item in dom.texts if item.part != "series_label"]
    assert "series label is missing" in failed("anatomy", dom).message

    dom = good_dom()
    dom.texts = [item for item in dom.texts if item.part not in ("hero_number", "caption")]
    dom.shapes = []
    assert "hero visual is missing" in failed("anatomy", dom).message

    dom = good_dom()
    dom.texts.append(text("headline", "Second headline", (SAFE, 500, CONTENT, 40), weight=700))
    assert "headline appears 2 times" in failed("anatomy", dom).message


def test_anatomy_fails_for_a_region_that_is_not_aligned_as_declared() -> None:
    dom = good_dom()
    layer(dom, "headline").box = Box(x=560, y=220, w=472, h=270)        # sits on the right, declared left
    assert "headline is not aligned left" in failed("anatomy", dom).message
    dom = good_dom()
    dom.images[0].box = Box(x=SAFE, y=SAFE, w=216, h=54)                # logo declared centre
    assert "logo is not aligned center" in failed("anatomy", dom).message


def test_anatomy_fails_for_more_hero_visuals_than_allowed() -> None:
    dom = good_dom()
    dom.shapes += [shape("hero_visual", "group", (SAFE, 560, CONTENT, 200), fill=None),
                   shape("hero_visual", "group", (SAFE, 800, CONTENT, 200), fill=None)]
    assert "2 hero visuals" in failed("anatomy", dom).message


def test_anatomy_lets_headline_and_visual_sit_side_by_side_in_a_split_size() -> None:
    dom = DomReport(
        width=1200, height=627, background=INK, mode="dark", size_key="linkedin_landscape",
        texts=[text("series_label", "FIELD NOTES", (SAFE, 110, 1104, 24), role="label", weight=600),
               text("headline", "Teams ship 68% faster", (SAFE, 260, 520, 160), weight=700, size=60, lines=2,
                    highlight_runs=[HighlightRun(text="68% faster", color=SIGNAL)]),
               text("hero_number", "68%", (640, 180, 400, 200), weight=700, size=160),
               text("footer", "Source: Example Survey 2024 · Data: n=1,200", (SAFE, 550, 1104, 24))],
        images=[ImageLayer(part="logo", file_id="f_logo_dark", box=Box(x=536, y=SAFE, w=128, h=32),
                           natural_ratio=4.0)],
    )
    passed("anatomy", dom, png=make_png(1200, 627))
    layer(dom, "footer").box = Box(x=SAFE, y=90, w=1104, h=12)         # the bottom slot still has to be last
    failed("anatomy", dom, png=make_png(1200, 627))


# --- headline, text_fits ---------------------------------------------------------------------------------------

def test_headline_fails_for_four_lines_with_a_limit_of_three() -> None:
    dom = good_dom()
    layer(dom, "headline").lines = 4
    found = failed("headline", dom)
    assert "4 lines" in found.message and "limit is 3" in found.message
    assert found.details["lines"] == 4 and found.details["max_lines"] == 3


def test_headline_fails_outside_the_highlight_bounds_and_for_a_wrong_highlight_colour() -> None:
    dom = good_dom()
    layer(dom, "headline").highlight_runs.append(HighlightRun(text="small batches", color=SIGNAL))
    assert "2 highlighted phrase(s)" in failed("headline", dom).message

    def needs_one(data: dict[str, Any]) -> None:
        data["anatomy"]["regions"][2]["highlight"]["min"] = 1
    dom = good_dom()
    layer(dom, "headline").highlight_runs = []
    assert "0 highlighted phrase(s)" in failed("headline", dom, bundle=make_bundle(needs_one)).message
    passed("headline", dom)                                              # the default bounds allow none

    dom = good_dom()
    layer(dom, "headline").highlight_runs = [HighlightRun(text="68% faster", color=MIST)]
    assert "not the highlight colour" in failed("headline", dom).message


def test_headline_fails_when_there_is_no_headline() -> None:
    dom = good_dom()
    dom.texts = [item for item in dom.texts if item.part != "headline"]
    assert "no headline" in failed("headline", dom).message


def test_text_fits_fails_for_an_overflowing_caption() -> None:
    dom = good_dom()
    layer(dom, "caption").overflow = True
    found = failed("text_fits", dom)
    assert "caption" in found.message and "overflows" in found.message


def test_text_fits_fails_for_text_cut_by_the_canvas_and_for_overlapping_text() -> None:
    dom = good_dom()
    layer(dom, "caption").box = Box(x=600, y=780, w=600, h=40)
    assert "cut by the edge" in failed("text_fits", dom).message
    dom = good_dom()
    layer(dom, "caption").box = Box(x=SAFE, y=700, w=400, h=40)          # inside the hero number's box
    assert "overlaps" in failed("text_fits", dom).message
    dom = good_dom()
    layer(dom, "caption").box = Box(x=SAFE, y=756, w=CONTENT, h=40)      # touches by 4 px: tolerated
    passed("text_fits", dom)


# --- mark_share ------------------------------------------------------------------------------------------------

def test_mark_share_fails_when_data_mark_colour_covers_8_percent_with_a_5_percent_limit() -> None:
    png = make_png(rects=[((SAFE, 860, 432, 270), LEAF)])               # 116640 / 1458000 = 8.0%
    found = failed("mark_share", png=png)
    assert "8.0%" in found.message and "5%" in found.message
    assert found.details["shares"][0]["share"] == pytest.approx(0.08, abs=0.002)
    assert passed("mark_share").details["shares"][0]["share"] == pytest.approx(0.0123, abs=0.002)


def test_mark_share_fails_when_a_reserved_colour_is_used_off_a_data_mark() -> None:
    dom = good_dom()
    layer(dom, "caption").color = LEAF
    assert "caption" in failed("mark_share", dom).message
    dom = good_dom()
    dom.shapes.append(shape("rule", "positive_mark", (SAFE, 1240, CONTENT, 2)))   # a rule line is no data mark
    assert "reserved for data marks" in failed("mark_share", dom).message
    dom = good_dom()
    dom.shapes[0].part, dom.shapes[0].role = "data_mark", "positive_mark"         # named by part or by role
    passed("mark_share", dom)


def test_mark_share_does_not_reserve_a_colour_another_role_shares_and_skips_without_rules() -> None:
    def shared(data: dict[str, Any]) -> None:
        for mode in data["modes"].values():
            mode["roles"]["positive_mark"] = "signal"                   # same colour as the highlight
    dom = good_dom()
    dom.shapes[0].fill = SIGNAL
    passed("mark_share", dom, bundle=make_bundle(shared))

    def none(data: dict[str, Any]) -> None:
        data["color_rules"] = []
    assert result(run(make_bundle(none)), "mark_share").status == "skipped"


# --- effects, text_case, label_not_tagline ---------------------------------------------------------------------

@pytest.mark.parametrize("effect", ["shadow", "gradient", "outline", "photo"])
def test_effects_fails_for_a_forbidden_effect_and_passes_when_the_brand_allows_it(effect: str) -> None:
    dom = good_dom()
    dom.effects = [effect]
    assert effect in failed("effects", dom).message

    def allow(data: dict[str, Any]) -> None:
        data["effects"][effect + "s"] = True
    passed("effects", dom, bundle=make_bundle(allow))


def test_effects_treats_an_image_that_is_not_a_brand_logo_as_a_photo() -> None:
    dom = good_dom()
    dom.images.append(ImageLayer(part="picture", file_id="f_stock", box=Box(x=SAFE, y=940, w=300, h=200),
                                 natural_ratio=1.5))
    found = failed("effects", dom)
    assert "photo" in found.message and found.details["images"] == ["picture image"]


def test_text_case_fails_for_a_lowercase_label() -> None:
    dom = good_dom()
    layer(dom, "series_label").text_transform = "none"
    found = failed("text_case", dom)
    assert "series_label" in found.message and "not uppercase" in found.message


@pytest.mark.parametrize(("headline", "reason"), [
    ("teams ship faster", "capital letter"),
    ("TEAMS SHIP MUCH FASTER", "all capitals"),
    ("Teams Ship Much Faster With Small Batches", "title case"),
])
def test_text_case_fails_for_a_headline_that_is_not_sentence_case(headline: str, reason: str) -> None:
    dom = good_dom()
    layer(dom, "headline").text = headline
    assert reason in failed("text_case", dom).message


def test_text_case_allows_acronyms_and_names_in_sentence_case() -> None:
    dom = good_dom()
    layer(dom, "headline").text = "68% of CI runs at Example Labs finish faster"
    passed("text_case", dom)


def test_label_not_tagline_fails_for_the_tagline_as_series_label() -> None:
    dom = good_dom()
    layer(dom, "series_label").text = TAGLINE.upper() + "."
    assert "tagline" in failed("label_not_tagline", dom).message


def test_label_not_tagline_is_skipped_when_not_forbidden_and_passes_without_a_tagline() -> None:
    def allow(data: dict[str, Any]) -> None:
        data["anatomy"]["regions"][1]["forbid_tagline"] = False
    dom = good_dom()
    layer(dom, "series_label").text = TAGLINE
    assert result(run(make_bundle(allow), dom), "label_not_tagline").status == "skipped"
    found = passed("label_not_tagline", dom, bundle=make_bundle(tagline=None))
    assert "no tagline" in found.message


# --- visual_allowed, render_clean ------------------------------------------------------------------------------

def ranked_spec(count: int) -> SlideSpec:
    data = good_spec().model_dump()
    data["visual"] = {"type": "ranked_bars",
                      "bars": [{"label": f"Team {n}", "value_text": "68%", "value": 68 - n} for n in range(count)]}
    return SlideSpec.model_validate(data)


def test_visual_allowed_fails_for_a_seventh_ranked_bar_with_a_limit_of_six() -> None:
    passed("visual_allowed", spec=ranked_spec(6))
    found = failed("visual_allowed", spec=ranked_spec(7))
    assert "7 bars" in found.message and "3 to 6" in found.message
    assert found.details == {**found.details, "items": 7, "max": 6}
    assert "2 bars" in failed("visual_allowed", spec=ranked_spec(2)).message


def test_visual_allowed_fails_for_a_type_the_brand_does_not_allow() -> None:
    def no_hero(data: dict[str, Any]) -> None:
        data["visuals"]["allowed"] = [v for v in data["visuals"]["allowed"] if v["type"] != "hero_number"]
    assert "hero number" in failed("visual_allowed", bundle=make_bundle(no_hero)).message


def test_visual_allowed_fails_for_a_changed_bar_in_a_role_the_brand_does_not_allow() -> None:
    data = good_spec().model_dump()
    data["visual"] = {"type": "compare_bars", "changed_role": "negative_mark",
                      "bars": [{"label": "Before", "value_text": "68%", "value": 68},
                               {"label": "After", "value_text": "68%", "value": 80}]}
    assert "negative_mark" in failed("visual_allowed", spec=SlideSpec.model_validate(data)).message
    data["visual"]["changed_role"] = "positive_mark"
    passed("visual_allowed", spec=SlideSpec.model_validate(data))


def test_render_clean_fails_for_a_script_error_and_for_a_blocked_request() -> None:
    dom = good_dom()
    dom.console_errors = ["ReferenceError: fit is not defined"]
    assert "ReferenceError" in failed("render_clean", dom).message
    dom = good_dom()
    dom.blocked_requests = ["https://tracker.example/pixel.gif"]
    found = failed("render_clean", dom)
    assert "tracker.example" in found.message and found.details["blocked_requests"]


def test_xss_shaped_text_is_reported_as_data() -> None:
    dom = good_dom()
    layer(dom, "caption").text = "<script>alert(1)</script> why?"
    found = failed("question_marks", dom)
    assert "<script>alert(1)</script>" in found.message      # passed through as text; the web app escapes it
