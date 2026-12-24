"""Simple brand setup (P2-J): the starter design system, a missing logo as a warning drawn as a wordmark, the
human wording of validation issues, and the gaps an extraction leaves filled from the starter."""

from __future__ import annotations

import copy
import re
from typing import Any

from content0.brands import extract
from content0.brands.gaps import fill_gaps
from content0.contracts.design_system import (
    REQUIRED_COLOR_ROLES,
    REQUIRED_TEXT_ROLES,
    DesignSystem,
)
from content0.design.defaults import (
    default_design_system,
    resolve_color_roles,
    starter_color,
    starter_design_system,
    starter_family,
)
from content0.design.validate import has_errors, validate_design_system
from content0.fonts.catalog import bundled_catalog, bundled_families, find_bundled_family
from content0.render.document import build_page
from tests.fakes import replies_brand
from tests.fixtures.preflight.builders import (
    LEAF,
    PAPER,
    SAFE,
    good_dom,
    make_bundle,
    make_png,
    result,
    run,
    text,
)
from tests.support.design_fixtures import bundle as test_bundle

FAMILY = bundled_catalog()[0].family


# --- the starter ------------------------------------------------------------------------------------------

def test_the_starter_design_system_validates_with_zero_errors_and_zero_warnings() -> None:
    design = starter_design_system()
    assert validate_design_system(design, fonts=[], bundled_families=bundled_families()) == []
    # with the logo check on and no logo uploaded: warnings only, never an error (A132)
    found = validate_design_system(design, fonts=[], bundled_families=bundled_families(), logos={})
    assert not has_errors(found)
    assert {issue.code for issue in found} == {"logo_missing"}


def test_the_starter_has_light_and_dark_modes_a_bundled_font_on_every_role_and_every_channel_size() -> None:
    design = starter_design_system()
    assert set(design.modes) == {"light", "dark"} and design.default_mode == "light"
    for key, mode in design.modes.items():
        roles = resolve_color_roles(design, key)
        assert set(REQUIRED_COLOR_ROLES) | {"muted_text"} <= set(roles), key
        assert mode.logo_ground == key
    family = starter_family()
    assert find_bundled_family(family) is not None                      # an open-licence font that ships
    assert design.fonts.families == [family] and design.fonts.on_missing == "fail"
    assert set(REQUIRED_TEXT_ROLES) <= set(design.text_roles)
    assert all(role.family == family for role in design.text_roles.values())
    assert {size.channel for size in design.sizes} == {"linkedin", "instagram", "x"}
    assert all(any(size.channel == channel and size.default_for_channel for size in design.sizes)
               for channel in ("linkedin", "instagram", "x"))
    assert design.margins.safe_px > 0 and design.region("logo") and design.region("headline")
    assert starter_color("text", "light") == design.color(design.modes["light"].roles["text"])


def test_the_neutral_structure_stays_without_colour_or_family_for_extraction_to_merge_over() -> None:
    structure = default_design_system()
    assert structure.palette == [] and structure.modes == {} and structure.fonts.families == []
    starter = starter_design_system()
    assert starter.sizes == structure.sizes and starter.anatomy == structure.anatomy


# --- human wording ------------------------------------------------------------------------------------------

def test_errors_name_the_field_in_plain_words_and_offer_a_fix() -> None:
    data = starter_design_system().model_dump(mode="json")
    del data["modes"]["light"]["roles"]["text"]
    data["text_roles"]["headline"]["family"] = ""
    found = {issue.path: issue for issue in validate_design_system(
        DesignSystem.model_validate(data), fonts=[], bundled_families=bundled_families())}
    text = found["/modes/light/roles/text"]
    suggested = starter_color("text", "light")
    assert text.severity == "error"
    assert text.message == f"Light mode has no text colour. Pick one, or use the suggested {suggested}."
    family = found["/text_roles/headline/family"].message
    assert family == f"The headline text has no font family. Pick one, or use the suggested {starter_family()}."
    for issue in found.values():
        assert "'role'" not in issue.message and "text role '" not in issue.message


# --- no logo: a warning and a wordmark ------------------------------------------------------------------------

def test_without_a_logo_the_page_draws_the_brand_name_as_a_wordmark_in_the_logo_slot() -> None:
    bundle = test_bundle()
    bundle.logos = {}
    spec_data = {"series_label": "Notes", "headline": "Most teams ship on Fridays", "highlight": [],
                 "visual": {"type": "hero_number", "value": "68%", "caption": "of teams"},
                 "footer": {"source": "Survey", "basis": "412 teams"}}
    from content0.contracts.specs import SlideSpec
    page = build_page(bundle, [SlideSpec.model_validate(spec_data)], bundle.design.default_size, None)
    assert "<img" not in page
    wordmark = re.search(r'<div class="tx t-headline region wordmark[^"]*"[^>]*data-part="logo"[^>]*>([^<]*)</div>',
                         page)
    assert wordmark and wordmark.group(1) == "Example Co"
    assert 'data-layer="logo"' in wordmark.group(0) and "color:var(--c-text)" in wordmark.group(0)
    with_logo = build_page(test_bundle(), [SlideSpec.model_validate(spec_data)], bundle.design.default_size, None)
    assert "region wordmark" not in with_logo and 'data-kind="logo"' in with_logo


def wordmark_dom() -> Any:
    dom = good_dom()
    dom.images = []
    headline = next(layer for layer in dom.texts if layer.part == "headline")
    dom.texts.insert(0, text("logo", "Example Co", (400, SAFE, 280, 54), role="headline",
                             weight=headline.font_weight, size=43, color=headline.color))
    return dom


def wordmark_png() -> bytes:
    """The page with the wordmark in the text colour where the logo file would have been."""
    return make_png(rects=[((SAFE, 240, 700, 120), PAPER), ((SAFE, 860, 300, 60), LEAF),
                           ((400, SAFE, 280, 54), PAPER)])


def test_a_missing_logo_is_a_preflight_warning_when_the_wordmark_stands_in() -> None:
    bundle = make_bundle()
    del bundle.logos["dark"]
    report = run(bundle, wordmark_dom(), png=wordmark_png())
    found = result(report, "logo")
    assert found.status == "warn" and found.severity == "fail"
    assert "drawn as text" in found.message and found.details["wordmark"] == "Example Co"
    assert report.passed, [(r.rule, r.message) for r in report.results if r.status == "fail"]


def test_a_missing_logo_with_nothing_in_its_place_still_fails_when_the_anatomy_requires_it() -> None:
    dom = good_dom()
    dom.images = []
    bundle = make_bundle()
    del bundle.logos["dark"]
    assert result(run(bundle, dom), "logo").status == "fail"


def test_the_wordmark_is_not_held_to_the_copy_rules() -> None:
    def strict(data: dict[str, Any]) -> None:
        data["text_roles"]["headline"]["case"] = "sentence"
        data["preflight"] += [{"rule": "text_case", "severity": "fail", "params": {}}]
    bundle = make_bundle(strict)
    del bundle.logos["dark"]
    dom = wordmark_dom()
    dom.texts[0].text = "studio 54 ?"            # a brand name is as given, with whatever digits it has
    report = run(bundle, dom, png=wordmark_png())
    for rule in ("numbers_match", "question_marks", "text_case"):
        found = [r for r in report.results if r.rule == rule]
        assert not found or found[0].status != "fail", found


# --- extraction gaps --------------------------------------------------------------------------------------

def assembled(tokens: dict[str, Any] | None) -> dict[str, Any]:
    replies = replies_brand.acme_replies("src_1", FAMILY)
    profile = extract.read_profile(copy.deepcopy(replies["brand_profile"]), "Acme")
    rules = extract.read_rules(copy.deepcopy(replies["brand_rules"]))
    reading = extract.read_tokens(tokens) if tokens is not None else None
    design = extract.assemble("Acme", profile, reading, rules).document["design_system"]
    extract.tidy(design)
    extract.resolve_fonts(design, [])                          # spells the family as the bundled files do
    return design


def errors_of(design: dict[str, Any]) -> list[str]:
    found = validate_design_system(DesignSystem.model_validate(design), fonts=[], bundled_families=bundled_families())
    return [issue.message for issue in found if issue.severity == "error"]


def test_an_extraction_with_no_colours_and_no_fonts_is_filled_from_the_starter_and_validates_clean() -> None:
    design = assembled(None)
    assert errors_of(design)                                   # what the sources left: not savable as it is
    gaps = fill_gaps(design, [], bundled_families())
    assert errors_of(design) == []
    starter = starter_design_system().model_dump(mode="json")
    assert design["palette"] == starter["palette"] and design["modes"] == starter["modes"]
    assert design["fonts"]["families"] == [starter_family()]
    assert {"/palette/0", "/modes/light", "/modes/dark"} <= gaps.replaced
    assert "palette" in gaps.summary() and "modes" in gaps.summary()


def test_a_mode_missing_roles_is_completed_from_its_own_palette_and_keeps_what_the_sources_said() -> None:
    tokens = copy.deepcopy(replies_brand.acme_replies("src_1", FAMILY)["brand_tokens"])
    del tokens["modes"]["dark"]["roles"]["text"]
    tokens["modes"]["dark"]["roles"]["highlight"] = "ember"           # not in the palette
    design = assembled(tokens)
    before_ground = design["modes"]["dark"]["roles"]["ground"]
    assert errors_of(design)
    gaps = fill_gaps(design, [], bundled_families())
    assert errors_of(design) == []
    roles = design["modes"]["dark"]["roles"]
    assert roles["ground"] == before_ground
    hexes = {entry["token"]: entry["hex"] for entry in design["palette"]}
    assert set(roles.values()) <= set(hexes)
    assert roles["text"] != roles["ground"] and roles["highlight"] not in (roles["ground"], "ember")
    assert sorted(gaps.completed["/modes/dark"]) == ["highlight colour", "text colour"]
    assert len(design["palette"]) == len(tokens["palette"])           # nothing added to a usable palette


def test_a_family_with_no_font_file_falls_back_to_the_starter_family_until_it_is_uploaded() -> None:
    tokens = copy.deepcopy(replies_brand.acme_replies("src_1", FAMILY)["brand_tokens"])
    tokens["fonts"]["families"] = ["Nowhere Grotesk"]
    for role in tokens["text_roles"].values():
        role["family"] = "Nowhere Grotesk"
    design = assembled(tokens)
    assert any("Nowhere Grotesk" in message for message in errors_of(design))
    fill_gaps(design, [], bundled_families())
    assert errors_of(design) == []
    assert design["fonts"] == {"families": ["Nowhere Grotesk"], "on_missing": "fallback",
                               "fallback_family": starter_family()}
    assert design["text_roles"]["headline"]["family"] == "Nowhere Grotesk"      # the brand's intent is kept


def test_an_anatomy_without_a_logo_place_gets_the_starters_and_a_complete_extraction_is_left_as_it_was() -> None:
    design = assembled(copy.deepcopy(replies_brand.acme_replies("src_1", FAMILY)["brand_tokens"]))
    assert errors_of(design) == [] and "logo" not in {region["part"] for region in design["anatomy"]["regions"]}
    before = copy.deepcopy(design)
    gaps = fill_gaps(design, [], bundled_families())
    # the sources said nothing about the logo: the starter's place at the top, where the wordmark goes
    assert gaps.replaced == {"/anatomy/regions/0"} and not gaps.completed
    assert design["anatomy"]["regions"][0] == starter_design_system().model_dump(mode="json")["anatomy"]["regions"][0]
    assert design["anatomy"]["regions"][1:] == before["anatomy"]["regions"]
    complete = copy.deepcopy(design)
    assert not fill_gaps(design, [], bundled_families()).changed and design == complete


def test_a_margin_that_lets_text_touch_the_edge_is_a_gap_filled_from_the_starter() -> None:
    tokens = copy.deepcopy(replies_brand.acme_replies("src_1", FAMILY)["brand_tokens"])
    tokens["margins"] = {"safe_px": 0, "gutter_px": 24}
    design = assembled(tokens)
    gaps = fill_gaps(design, [], bundled_families())
    assert design["margins"]["safe_px"] == starter_design_system().margins.safe_px
    assert gaps.completed["/margins"] == ["the safe margin"]
