"""``validate_design_system``: deterministic issues of a design system (agent.md › Validation).

Errors block saving a brand version; warnings do not. Issue paths are JSON pointers into the design system.
Messages are written for people: they name the field in plain words and offer a fix, with a suggested value
from the starter design system where one fits (A135). A missing logo is a warning: until one is uploaded the
renderer draws the brand name as a text wordmark (A132).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from content0.contracts.brand import FontRef, LogoRef
from content0.contracts.design_system import (
    COLOR_ROLES,
    REQUIRED_COLOR_ROLES,
    REQUIRED_TEXT_ROLES,
    DesignIssue,
    DesignSystem,
)
from content0.design.color import contrast_ratio
from content0.design.defaults import (
    VISUAL_OPTION_RANGES,
    VISUAL_OPTIONS,
    resolve_color_roles,
    resolve_text_role,
    starter_color,
    starter_family,
)

MIN_CONTRAST = 3.0
REQUIRED_PARTS: tuple[str, ...] = ("headline", "hero_visual")
_TEXT_PARTS: tuple[str, ...] = ("series_label", "headline", "subhead", "cta", "footer", "page_indicator")


_ROLE_WORDS: dict[str, str] = {"ground": "background (ground)", "text": "text", "highlight": "highlight"}


def _mode_name(label: str, key: str) -> str:
    """"Light mode" for a mode labelled "Light"; a label that already says "mode" is kept."""
    name = (label or key).strip() or key
    return name if "mode" in name.lower() else f"{name} mode"


def _role_name(role: str) -> str:
    return _ROLE_WORDS.get(role, role.replace("_", " "))


def _text_role_name(role: str) -> str:
    return role.replace("_", " ")


class _Issues:
    def __init__(self) -> None:
        self.items: list[DesignIssue] = []

    def error(self, path: str, code: str, message: str) -> None:
        self.items.append(DesignIssue(path=path, code=code, severity="error", message=message))

    def warning(self, path: str, code: str, message: str) -> None:
        self.items.append(DesignIssue(path=path, code=code, severity="warning", message=message))


def validate_design_system(design: DesignSystem, *, fonts: list[FontRef], bundled_families: set[str],
                           logos: dict[str, LogoRef] | None = None) -> list[DesignIssue]:
    """Every issue of ``design``. ``fonts`` are the brand's font files; ``bundled_families`` the families
    that can be attached on save; ``logos`` (by ground) turns on the logo check when given."""
    issues = _Issues()
    _palette(design, issues)
    _modes(design, issues, logos)
    _color_rules(design, issues)
    _fonts_and_text(design, issues, fonts, bundled_families)
    _sizes(design, issues)
    _anatomy(design, issues)
    _visuals(design, issues)
    _preflight(design, issues)
    return issues.items


def has_errors(issues: list[DesignIssue]) -> bool:
    return any(issue.severity == "error" for issue in issues)


def font_available(family: str, weight: int, style: str, fonts: list[FontRef],
                   bundled_families: set[str]) -> bool:
    """A file of the brand covers this family, weight and style, or the family is bundled."""
    if family in bundled_families:
        return True
    return any(font.family == family and font.style == style and font.weight_min <= weight <= font.weight_max
               for font in fonts)


# --- groups ------------------------------------------------------------------------------------------

def _palette(design: DesignSystem, issues: _Issues) -> None:
    if len(design.palette) < 2:
        issues.error("/palette", "palette_too_small",
                     "The palette needs at least two colours, one for the background and one for the text. "
                     "Add colours, or start from the suggested palette.")
    counts = Counter(entry.token for entry in design.palette)
    for index, entry in enumerate(design.palette):
        if counts[entry.token] > 1:
            issues.error(f"/palette/{index}/token", "duplicate_token",
                         f"Two palette colours have the same key '{entry.token}'. Rename one of them.")


def _modes(design: DesignSystem, issues: _Issues, logos: dict[str, LogoRef] | None) -> None:
    if not design.modes:
        issues.error("/modes", "no_modes",
                     "There is no colour mode yet. Add a light mode with a background, text and highlight colour.")
    if len(design.modes) > 4:
        issues.error("/modes", "too_many_modes", "There are more than four colour modes. Remove one.")
    tokens = {entry.token for entry in design.palette}
    has_logo_region = design.region("logo") is not None
    for key, mode in design.modes.items():
        base = f"/modes/{key}"
        name = _mode_name(mode.label, key)
        for role in REQUIRED_COLOR_ROLES:
            if role not in mode.roles:
                suggested = starter_color(role, mode.logo_ground)
                fix = f"Pick one, or use the suggested {suggested}." if suggested else "Pick one from the palette."
                issues.error(f"{base}/roles/{role}", "role_missing", f"{name} has no {_role_name(role)} colour. {fix}")
        for role, token in mode.roles.items():
            if token not in tokens:
                issues.error(f"{base}/roles/{role}", "unknown_token",
                             f"The {_role_name(role)} colour of {name} is '{token}', which is not in the palette. "
                             "Pick a palette colour, or add this one to the palette.")
        resolved = resolve_color_roles(design, key)
        ground = resolved.get("ground")
        if ground:
            for role in ("text", "highlight"):
                value = resolved.get(role)
                if value and contrast_ratio(value, ground) < MIN_CONTRAST:
                    issues.warning(
                        f"{base}/roles/{role}", "low_contrast",
                        f"In {name} the {_role_name(role)} colour is hard to read on the background (contrast "
                        f"{contrast_ratio(value, ground):.1f}, at least {MIN_CONTRAST:.1f} is better). "
                        "Pick a lighter or darker colour.",
                    )
        if logos is not None and has_logo_region and mode.logo_ground not in logos:
            issues.warning(f"{base}/logo_ground", "logo_missing",
                           f"No logo for {mode.logo_ground} backgrounds yet ({name}). Until you upload one, the "
                           "brand name is drawn as text in its place.")
    if design.default_mode is not None and design.default_mode not in design.modes:
        issues.error("/default_mode", "unknown_mode",
                     f"The default mode '{design.default_mode}' does not exist. Pick one of the modes.")


def _color_rules(design: DesignSystem, issues: _Issues) -> None:
    for index, rule in enumerate(design.color_rules):
        if rule.kind == "text_color_min_role":
            for mode in rule.modes:
                if mode not in design.modes:
                    issues.error(f"/color_rules/{index}/modes", "unknown_mode",
                                 f"A colour rule names the mode '{mode}', which does not exist. "
                                 "Remove it from the rule.")


def _fonts_and_text(design: DesignSystem, issues: _Issues, fonts: list[FontRef],
                    bundled_families: set[str]) -> None:
    families = design.fonts.families
    if not families:
        issues.error("/fonts/families", "no_font_family",
                     f"No font family is chosen. Pick one, or use the suggested {starter_family()}.")
    fallback = design.fonts.fallback_family
    fallback_ok = bool(
        design.fonts.on_missing == "fallback" and fallback
        and (fallback in bundled_families or any(font.family == fallback for font in fonts))
    )
    if design.fonts.on_missing == "fallback" and not fallback_ok:
        issues.error("/fonts/fallback_family", "fallback_missing",
                     "Missing fonts may fall back to another family, but no fallback family with a font file is "
                     f"set. Pick one, such as {starter_family()}, or stop on a missing font.")
    for role in REQUIRED_TEXT_ROLES:
        if role not in design.text_roles:
            issues.error(f"/text_roles/{role}", "text_role_missing",
                         f"The {_text_role_name(role)} text style is not set up. Add it.")
    reported: set[tuple[str, int, str]] = set()
    for role, text_role in design.text_roles.items():
        base = f"/text_roles/{role}"
        label = _text_role_name(role)
        if not text_role.family:
            suggested = families[0] if families else starter_family()
            issues.error(f"{base}/family", "family_missing",
                         f"The {label} text has no font family. Pick one, or use the suggested {suggested}.")
        elif text_role.family not in families:
            issues.error(f"{base}/family", "family_not_allowed",
                         f"The {label} text uses {text_role.family}, which is not one of the brand's font families. "
                         "Add it to the families, or pick one of them.")
        elif not font_available(text_role.family, text_role.weight, text_role.style, fonts, bundled_families):
            key = (text_role.family, text_role.weight, text_role.style)
            if key not in reported:
                reported.add(key)
                message = (f"'{text_role.family}' has no font file for weight {text_role.weight} "
                           f"({text_role.style}). Upload it or pick a bundled font.")
                if fallback_ok:
                    issues.warning(f"{base}/family", "font_missing", message)
                else:
                    issues.error(f"{base}/family", "font_missing", message)
        if text_role.size.min > text_role.size.start:
            issues.error(f"{base}/size", "size_range",
                         f"The smallest size of the {label} text is larger than its starting size. "
                         "Make the smallest size smaller.")


def _sizes(design: DesignSystem, issues: _Issues) -> None:
    if not design.sizes:
        issues.error("/sizes", "no_sizes", "There is no image size. Add one, for example LinkedIn portrait.")
    counts = Counter(size.key for size in design.sizes)
    for index, size in enumerate(design.sizes):
        if counts[size.key] > 1:
            issues.error(f"/sizes/{index}/key", "duplicate_size",
                         f"Two sizes have the same key '{size.key}'. Rename one of them.")
    if design.sizes and design.size(design.default_size) is None:
        issues.error("/default_size", "unknown_size",
                     f"The default size '{design.default_size}' does not exist. Pick one of the sizes.")
    for channel in dict.fromkeys(size.channel for size in design.sizes):
        defaults = [size for size in design.sizes if size.channel == channel and size.default_for_channel]
        if not defaults:
            issues.warning("/sizes", "no_default_size", f"No size is marked as the default for {channel}.")
        elif len(defaults) > 1:
            issues.warning("/sizes", "several_default_sizes", f"More than one size is the default for {channel}.")


def _anatomy(design: DesignSystem, issues: _Issues) -> None:
    parts = Counter(region.part for region in design.anatomy.regions)
    for part in REQUIRED_PARTS:
        if parts[part] == 0:
            issues.error("/anatomy/regions", "region_missing",
                         f"The layout has no place for the {part.replace('_', ' ')}. Add it to the layout.")
    for index, region in enumerate(design.anatomy.regions):
        base = f"/anatomy/regions/{index}"
        if parts[region.part] > 1:
            issues.error(f"{base}/part", "duplicate_region",
                         f"The {region.part.replace('_', ' ')} is in the layout more than once. Remove one.")
        if region.part in _TEXT_PARTS:
            if region.text_role is None:
                issues.error(f"{base}/text_role", "text_role_missing",
                             f"The {region.part.replace('_', ' ')} in the layout has no text style. Pick one.")
            elif resolve_text_role(design, region.text_role) is None:
                issues.error(f"{base}/text_role", "text_role_missing",
                             f"The {region.part.replace('_', ' ')} in the layout uses the "
                             f"{_text_role_name(region.text_role)} text style, which is not set up. "
                             "Set it up, or pick another style.")
        if region.highlight is not None:
            if region.highlight.min > region.highlight.max:
                issues.error(f"{base}/highlight", "highlight_range",
                             "The smallest number of highlighted phrases is above the largest.")
            if region.highlight.role not in COLOR_ROLES:
                issues.error(f"{base}/highlight/role", "unknown_role", "The highlight role is not a colour role.")


def _visuals(design: DesignSystem, issues: _Issues) -> None:
    if not design.visuals.allowed:
        issues.error("/visuals/allowed", "no_visuals",
                     "No visual type is allowed. Allow at least one, for example a hero number.")
    counts = Counter(visual.type for visual in design.visuals.allowed)
    for index, visual in enumerate(design.visuals.allowed):
        base = f"/visuals/allowed/{index}"
        if counts[visual.type] > 1:
            issues.error(f"{base}/type", "duplicate_visual", f"The visual '{visual.type}' is listed more than once.")
        known = VISUAL_OPTIONS.get(visual.type, {})
        for name, value in visual.options.items():
            spec = known.get(name)
            if spec is None:
                issues.warning(f"{base}/options/{name}", "unknown_option",
                               f"'{name}' is not an option of the visual '{visual.type}'.")
                continue
            problem = _option_problem(spec, value)
            if problem:
                issues.error(f"{base}/options/{name}", "option_out_of_bounds",
                             f"Option '{name}' of the visual '{visual.type}' {problem}.")
        ordered = VISUAL_OPTION_RANGES.get(visual.type)
        if ordered:
            low = visual.options.get(ordered[0], known[ordered[0]][0])
            high = visual.options.get(ordered[1], known[ordered[1]][0])
            if _is_number(low) and _is_number(high) and low > high:
                issues.error(f"{base}/options/{ordered[0]}", "option_out_of_bounds",
                             f"'{ordered[0]}' is above '{ordered[1]}' for the visual '{visual.type}'.")


def _preflight(design: DesignSystem, issues: _Issues) -> None:
    counts = Counter(rule.rule for rule in design.preflight)
    for index, rule in enumerate(design.preflight):
        if counts[rule.rule] > 1:
            issues.warning(f"/preflight/{index}", "duplicate_rule",
                           f"The check '{rule.rule}' is listed more than once.")


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _option_problem(spec: tuple[Any, ...], value: Any) -> str | None:
    default = spec[0]
    if isinstance(default, bool):
        return None if isinstance(value, bool) else "must be true or false"
    if isinstance(default, list):
        if not isinstance(value, list) or not value or any(item not in COLOR_ROLES for item in value):
            return "must be a list of colour roles"
        return None
    if len(spec) == 3:
        if not _is_number(value) or not spec[1] <= value <= spec[2]:
            return f"must be between {spec[1]} and {spec[2]}"
        return None
    if len(spec) == 2:
        return None if value in spec[1] else f"must be one of: {', '.join(spec[1])}"
    if isinstance(default, str):   # a single colour role
        return None if value in COLOR_ROLES else "must be a colour role"
    return None
