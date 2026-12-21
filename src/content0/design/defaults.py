"""The neutral structure, the starter design system and the generic fallbacks for optional roles.

Only structure lives here: no colour, no font family, no brand. ``default_design_system`` is that structure
alone (the base extraction merges over). ``starter_design_system`` adds the neutral starter colours, modes and
font family from ``starter.json`` (data, not code; A131): a complete design system that validates with no
error, the starting point of a new brand, "set up by hand" and the gaps extraction leaves.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from content0.contracts.brand import BrandProfile
from content0.contracts.design_system import (
    PREFLIGHT_RULES,
    VISUAL_TYPES,
    AllowedVisual,
    Anatomy,
    DesignSystem,
    HighlightBounds,
    PreflightRuleConfig,
    Region,
    Size,
    TextRole,
)
from content0.design.color import readable_on

# optional colour role -> the role it falls back to (agent.md)
ROLE_FALLBACKS: dict[str, str] = {
    "muted_text": "text",
    "line": "muted_text",
    "card_ground": "ground",
    "card_border": "line",
    "neutral_mark": "line",
    "empty_mark": "line",
    "positive_mark": "highlight",
    "negative_mark": "text",
    "pending_mark": "muted_text",
}
# optional text role -> the role it falls back to
TEXT_ROLE_FALLBACKS: dict[str, str] = {
    "caption": "body",
    "hero_number": "headline",
    "stat_number": "headline",
    "quote": "headline",
    "step_number": "label",
    "axis": "caption",
}

# Per visual type: option -> (default, lower bound, upper bound) for numbers; (default, allowed values)
# for choices; (default,) for booleans and role lists.
VISUAL_OPTIONS: dict[str, dict[str, tuple[Any, ...]]] = {
    "hero_number": {"caption_lines": (1, 0, 3)},
    "stat_rows": {"min_rows": (2, 1, 6), "max_rows": (3, 1, 6), "dots": (5, 3, 10)},
    "compare_bars": {
        "card": (True,),
        "labels": ("above", ("above", "below")),
        "axis": ("below", ("below", "none")),
        "changed_roles": (["positive_mark", "highlight"],),
        "unchanged_role": ("neutral_mark",),
        "dashed_arrow_if_moved": (True,),
    },
    "ranked_bars": {"min_bars": (3, 2, 12), "max_bars": (6, 2, 12), "sort": ("desc", ("desc", "asc", "as_given")),
                    "highlight_key": (True,)},
    "steps": {"min_steps": (2, 1, 10), "max_steps": (5, 1, 10), "numbered": (True,), "rule_between": (True,)},
    "quote": {"attribution": (True,)},
}
# (min option, max option) pairs that must be ordered
VISUAL_OPTION_RANGES: dict[str, tuple[str, str]] = {
    "stat_rows": ("min_rows", "max_rows"),
    "ranked_bars": ("min_bars", "max_bars"),
    "steps": ("min_steps", "max_steps"),
}

_WHEN: dict[str, str] = {
    "hero_number": "One number carries the whole point.",
    "stat_rows": "Two or three figures that belong together.",
    "compare_bars": "A before and an after, or two values compared.",
    "ranked_bars": "Several values ranked against each other.",
    "steps": "A short sequence of steps.",
    "quote": "A sentence worth quoting, with no numbers.",
}

_SIZES: tuple[tuple[str, str, str, int, int, str, bool], ...] = (
    ("linkedin_portrait", "LinkedIn portrait", "linkedin", 1080, 1350, "stack", True),
    ("linkedin_square", "LinkedIn square", "linkedin", 1080, 1080, "stack", False),
    ("linkedin_landscape", "LinkedIn landscape", "linkedin", 1200, 627, "split", False),
    ("instagram_feed", "Instagram feed", "instagram", 1080, 1350, "stack", True),
    ("instagram_story", "Instagram story", "instagram", 1080, 1920, "stack", False),
    ("x_landscape", "X landscape", "x", 1600, 900, "split", True),
)

# role -> (weight, case, tracking, start, min, line height, max lines); the family is left empty
_TEXT_ROLES: dict[str, tuple[int, str, float, float, float, float, int]] = {
    "headline": (700, "as_given", 0.0, 0.085, 0.045, 1.1, 3),
    "label": (600, "upper", 0.08, 0.024, 0.018, 1.2, 1),
    "body": (400, "as_given", 0.0, 0.03, 0.022, 1.35, 4),
    "footer": (400, "as_given", 0.0, 0.02, 0.016, 1.3, 2),
    "caption": (400, "as_given", 0.0, 0.026, 0.02, 1.3, 2),
}


def visual_option_defaults(visual_type: str) -> dict[str, Any]:
    return {name: _copy(spec[0]) for name, spec in VISUAL_OPTIONS.get(visual_type, {}).items()}


def visual_options(design: DesignSystem, visual_type: str) -> dict[str, Any]:
    """The options of an allowed visual with the defaults filled in."""
    options = visual_option_defaults(visual_type)
    allowed = design.allowed_visual(visual_type)
    if allowed is not None:
        options.update(allowed.options)
    return options


def default_design_system() -> DesignSystem:
    """Neutral structure with no palette, no modes and no font family: the starting point of "set up by
    hand" and the base that extraction merges over."""
    return DesignSystem(
        palette=[],
        modes={},
        default_mode=None,
        text_roles={
            role: TextRole(family="", weight=weight, case=case, tracking_em=tracking,  # type: ignore[arg-type]
                           size={"start": start, "min": minimum}, line_height=line_height,
                           max_lines=max_lines)
            for role, (weight, case, tracking, start, minimum, line_height, max_lines) in _TEXT_ROLES.items()
        },
        sizes=[
            Size(key=key, label=label, channel=channel, width=width, height=height,  # type: ignore[arg-type]
                 flow=flow, default_for_channel=default)  # type: ignore[arg-type]
            for key, label, channel, width, height, flow, default in _SIZES
        ],
        default_size=_SIZES[0][0],
        anatomy=Anatomy(regions=[
            Region(part="logo", slot="top", align="center", required=True, height_ratio=0.05,
                   min_height_px=24, clear_space_ratio=0.5),
            Region(part="series_label", slot="top", align="center", text_role="label", required=False,
                   forbid_tagline=True),
            Region(part="headline", slot="upper", align="left", text_role="headline", required=True,
                   max_lines=3, highlight=HighlightBounds(min=0, max=1, role="highlight")),
            Region(part="hero_visual", slot="middle", align="left", required=True),
            Region(part="footer", slot="bottom", align="center", text_role="footer", required=False,
                   template="Source: {source} · Data: {basis}", missing_text="Source: [source not provided]"),
        ]),
        visuals={"allowed": [
            AllowedVisual(type=visual_type, when=_WHEN[visual_type],  # type: ignore[arg-type]
                          options=visual_option_defaults(visual_type))
            for visual_type in VISUAL_TYPES
        ]},
        preflight=[
            PreflightRuleConfig(rule=rule, severity="warn" if rule == "contrast" else "fail")  # type: ignore[arg-type]
            for rule in PREFLIGHT_RULES
            if rule not in ("label_not_tagline", "question_marks", "max_words", "source_footer", "text_case")
        ],
    )


STARTER_FILE = Path(__file__).resolve().parent / "starter.json"


@lru_cache(maxsize=1)
def _starter_data() -> dict[str, Any]:
    return json.loads(STARTER_FILE.read_text(encoding="utf-8"))


def starter_family() -> str:
    """The bundled open-licence family every text role of the starter uses."""
    return str(_starter_data()["family"])


def starter_design_system() -> DesignSystem:
    """The neutral structure with the starter palette, a light and a dark mode, and the starter family on
    every text role: valid as it is (A131)."""
    data = _starter_data()
    design = default_design_system().model_dump(mode="json")
    design["palette"] = copy.deepcopy(data["palette"])
    design["modes"] = copy.deepcopy(data["modes"])
    design["default_mode"] = data["default_mode"]
    family = starter_family()
    design["fonts"] = {"families": [family], "on_missing": "fail", "fallback_family": None}
    for role in design["text_roles"].values():
        role["family"] = family
    return DesignSystem.model_validate(design)


def starter_color(role: str, ground: str) -> str | None:
    """The starter's ``#RRGGBB`` for a colour role in the starter mode of that logo ground (light or dark)."""
    data = _starter_data()
    hexes = {entry["token"]: entry["hex"] for entry in data["palette"]}
    for mode in data["modes"].values():
        if mode["logo_ground"] == ground:
            token = mode["roles"].get(role)
            return hexes.get(token) if token else None
    return None


def default_profile(name: str) -> BrandProfile:
    return BrandProfile(name=name)


def resolve_color_roles(design: DesignSystem, mode_key: str) -> dict[str, str]:
    """Every colour role of a mode as ``#RRGGBB``, optional roles filled through the fallbacks.

    Roles that cannot be resolved (a missing required role, an unknown token) are left out.
    """
    mode = design.modes.get(mode_key)
    if mode is None:
        return {}
    resolved: dict[str, str] = {}
    for role, token in mode.roles.items():
        value = design.color(token)
        if value:
            resolved[role] = value.upper()

    def lookup(role: str, seen: tuple[str, ...] = ()) -> str | None:
        if role in resolved:
            return resolved[role]
        fallback = ROLE_FALLBACKS.get(role)
        if fallback is None or fallback in seen:
            return None
        return lookup(fallback, (*seen, role))

    for role in ROLE_FALLBACKS:
        value = lookup(role)
        if value and role not in resolved:
            resolved[role] = value
    if "on_highlight" not in resolved and "highlight" in resolved:
        candidates = [resolved[role] for role in ("ground", "text") if role in resolved]
        if candidates:
            resolved["on_highlight"] = readable_on(resolved["highlight"], candidates)
    return resolved


def resolve_text_role(design: DesignSystem, role: str) -> TextRole | None:
    """The text role, following the fallbacks for optional roles; None when nothing defines it."""
    seen: set[str] = set()
    current: str | None = role
    while current and current not in seen:
        seen.add(current)
        found = design.text_roles.get(current)  # type: ignore[call-overload]
        if found is not None:
            return found
        current = TEXT_ROLE_FALLBACKS.get(current)
    return None


def size_for_channel(design: DesignSystem, channel: str, chosen: str | None = None) -> Size | None:
    """The size a channel gets: the chosen key, else the channel's default, else ``default_size`` (A06)."""
    if chosen:
        size = design.size(chosen)
        if size is not None:
            return size
    for size in design.sizes:
        if size.channel == channel and size.default_for_channel:
            return size
    return design.size(design.default_size)


def _copy(value: Any) -> Any:
    return list(value) if isinstance(value, list) else value
