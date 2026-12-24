from __future__ import annotations

from typing import Any

from content0.contracts.design_system import DesignIssue, DesignSystem
from content0.design.defaults import (
    default_design_system,
    resolve_color_roles,
    resolve_text_role,
    size_for_channel,
    visual_options,
)
from content0.design.validate import has_errors, validate_design_system
from tests.support.design_fixtures import FAMILY, design_dict, font_refs, logo_refs


def issues_for(data: dict[str, Any], *, fonts=None, bundled=frozenset(), logos=None) -> list[DesignIssue]:  # type: ignore[no-untyped-def]
    return validate_design_system(DesignSystem.model_validate(data), fonts=font_refs() if fonts is None else fonts,
                                  bundled_families=set(bundled), logos=logos)


def codes(issues: list[DesignIssue], severity: str | None = None) -> set[str]:
    return {issue.code for issue in issues if severity is None or issue.severity == severity}


def test_a_complete_design_system_has_no_errors() -> None:
    issues = issues_for(design_dict(), logos=logo_refs())
    assert codes(issues, "error") == set()
    assert has_errors(issues) is False


def test_the_neutral_default_cannot_be_saved_until_colours_modes_and_fonts_exist() -> None:
    issues = validate_design_system(default_design_system(), fonts=[], bundled_families=set())
    assert {"palette_too_small", "no_modes", "no_font_family", "family_missing"} <= codes(issues, "error")


def test_an_unknown_colour_token_is_an_error_with_its_path() -> None:
    data = design_dict()
    data["modes"]["dark"]["roles"]["highlight"] = "neon"
    issues = issues_for(data)
    found = [issue for issue in issues if issue.code == "unknown_token"]
    assert [issue.path for issue in found] == ["/modes/dark/roles/highlight"]
    assert found[0].severity == "error"


def test_duplicate_tokens_and_size_keys_are_errors() -> None:
    data = design_dict()
    data["palette"].append({**data["palette"][0]})
    data["sizes"].append({**data["sizes"][0]})
    assert {"duplicate_token", "duplicate_size"} <= codes(issues_for(data), "error")


def test_a_missing_required_role_text_role_or_region_is_an_error() -> None:
    data = design_dict()
    del data["modes"]["light"]["roles"]["text"]
    del data["text_roles"]["footer"]
    data["anatomy"]["regions"] = [r for r in data["anatomy"]["regions"] if r["part"] != "hero_visual"]
    found = issues_for(data)
    assert {"role_missing", "text_role_missing", "region_missing"} <= codes(found, "error")
    assert "/modes/light/roles/text" in {issue.path for issue in found}


def test_a_text_role_family_outside_the_allowed_families_is_an_error() -> None:
    data = design_dict()
    data["text_roles"]["headline"]["family"] = "Some Other Face"
    assert "family_not_allowed" in codes(issues_for(data), "error")


def test_a_family_with_no_font_file_for_the_weight_is_font_missing() -> None:
    data = design_dict()
    narrow = font_refs()
    narrow[0].weight_min, narrow[0].weight_max = 400, 400
    found = issues_for(data, fonts=narrow)
    assert "font_missing" in codes(found, "error")           # headline is 700, the file is 400 only
    assert "font_missing" not in codes(issues_for(data, fonts=[], bundled={FAMILY}))   # bundled: attached on save
    assert "font_missing" in codes(issues_for(data, fonts=[]), "error")


def test_font_missing_is_a_warning_when_a_fallback_exists() -> None:
    data = design_dict()
    data["fonts"] = {"families": [FAMILY], "on_missing": "fallback", "fallback_family": "Spare Face"}
    found = issues_for(data, fonts=font_refs("Spare Face"))
    assert "font_missing" in codes(found, "warning") and "font_missing" not in codes(found, "error")
    data["fonts"]["fallback_family"] = None
    assert "fallback_missing" in codes(issues_for(data, fonts=[]), "error")


def test_a_mode_whose_logo_ground_has_no_logo_is_a_logo_missing_warning_when_logos_are_checked() -> None:
    only_light = {"light": logo_refs()["light"]}
    found = issues_for(design_dict(), logos=only_light)
    missing = [issue for issue in found if issue.code == "logo_missing"]
    assert [issue.path for issue in missing] == ["/modes/dark/logo_ground"]
    assert missing[0].severity == "warning" and not has_errors(found)           # A132: never an error
    assert "drawn as text" in missing[0].message
    assert "logo_missing" not in codes(issues_for(design_dict()))        # not checked without logos


def test_minimum_size_above_start_size_is_an_error() -> None:
    data = design_dict()
    data["text_roles"]["body"]["size"] = {"start": 0.02, "min": 0.03}
    assert "size_range" in codes(issues_for(data), "error")


def test_low_contrast_against_the_ground_is_a_warning() -> None:
    data = design_dict()
    data["palette"].append({"token": "ink-2", "name": "Ink 2", "hex": "#18222C", "usage": ""})
    data["modes"]["dark"]["roles"]["text"] = "ink-2"
    found = issues_for(data)
    assert "low_contrast" in codes(found, "warning") and "low_contrast" not in codes(found, "error")


def test_no_default_size_for_a_channel_is_a_warning_and_unknown_default_size_an_error() -> None:
    data = design_dict()
    for size in data["sizes"]:
        if size["channel"] == "x":
            size["default_for_channel"] = False
    data["default_size"] = "poster"
    found = issues_for(data)
    assert "no_default_size" in codes(found, "warning")
    assert "unknown_size" in codes(found, "error")
    data = design_dict()
    data["default_mode"] = "sepia"
    assert "unknown_mode" in codes(issues_for(data), "error")


def test_visual_options_outside_their_bounds_are_errors() -> None:
    data = design_dict()
    for visual in data["visuals"]["allowed"]:
        if visual["type"] == "stat_rows":
            visual["options"] = {"min_rows": 4, "max_rows": 3, "dots": 50}
        if visual["type"] == "ranked_bars":
            visual["options"]["sort"] = "random"
        if visual["type"] == "quote":
            visual["options"]["attribution"] = "yes"
    found = [issue for issue in issues_for(data) if issue.code == "option_out_of_bounds"]
    paths = {issue.path for issue in found}
    assert any(path.endswith("/options/dots") for path in paths)
    assert any(path.endswith("/options/min_rows") for path in paths)
    assert any(path.endswith("/options/sort") for path in paths)
    assert any(path.endswith("/options/attribution") for path in paths)


def test_optional_colour_roles_fall_back_as_specified() -> None:
    design = DesignSystem.model_validate(design_dict())
    dark = resolve_color_roles(design, "dark")
    assert dark["ground"] == "#101820" and dark["muted_text"] == "#8A9099"
    assert dark["line"] == dark["muted_text"]                 # line -> muted_text
    assert dark["card_ground"] == dark["ground"]
    assert dark["card_border"] == dark["line"]
    assert dark["positive_mark"] == dark["highlight"]
    assert dark["negative_mark"] == dark["text"]
    light = resolve_color_roles(design, "light")
    assert light["muted_text"] == light["text"]               # muted_text -> text when unset
    assert light["on_highlight"] in (light["ground"], light["text"])
    assert resolve_color_roles(design, "sepia") == {}


def test_optional_text_roles_fall_back_as_specified() -> None:
    design = DesignSystem.model_validate(design_dict())
    assert resolve_text_role(design, "hero_number") == design.text_roles["headline"]
    assert resolve_text_role(design, "step_number") == design.text_roles["label"]
    assert resolve_text_role(design, "axis") == design.text_roles["caption"]
    del design.text_roles["caption"]
    assert resolve_text_role(design, "axis") == design.text_roles["body"]
    assert resolve_text_role(design, "nonsense") is None


def test_each_channel_gets_its_size_from_direction_then_channel_default_then_default_size() -> None:
    design = DesignSystem.model_validate(design_dict())
    assert size_for_channel(design, "x").key == "x_landscape"  # type: ignore[union-attr]
    assert size_for_channel(design, "linkedin", "linkedin_square").key == "linkedin_square"  # type: ignore[union-attr]
    for size in design.sizes:
        size.default_for_channel = False
    assert size_for_channel(design, "x").key == design.default_size  # type: ignore[union-attr]
    assert visual_options(design, "stat_rows") == {"min_rows": 2, "max_rows": 3, "dots": 5}
