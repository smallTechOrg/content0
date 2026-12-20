"""Data rules: ``visual_allowed`` and ``motion``."""

from __future__ import annotations

from typing import Any

from content0.contracts.design_system import DesignSystem
from content0.contracts.render import MotionCheck
from content0.contracts.specs import Visual
from content0.design.defaults import VISUAL_OPTION_RANGES, visual_options
from content0.preflight.common import Check, Outcome, Skip, verdict

_ITEM_NAMES = {"stat_rows": "rows", "ranked_bars": "bars", "steps": "steps"}


def visual_problems(design: DesignSystem, visual: Visual) -> tuple[list[str], dict[str, Any]]:
    """Why a visual is not one the brand allows, with what was measured. Shared with ``check_spec``."""
    name = visual.type.replace("_", " ")
    details: dict[str, Any] = {"type": visual.type}
    if design.allowed_visual(visual.type) is None:
        allowed = ", ".join(entry.type for entry in design.visuals.allowed) or "none"
        return [f"The visual \"{name}\" is not one the brand allows (allowed: {allowed})"], details
    options = visual_options(design, visual.type)
    problems: list[str] = []
    if visual.type in VISUAL_OPTION_RANGES:
        low_key, high_key = VISUAL_OPTION_RANGES[visual.type]
        low, high = int(options[low_key]), int(options[high_key])
        items = getattr(visual, _ITEM_NAMES[visual.type])
        details.update({"items": len(items), "min": low, "max": high})
        if not low <= len(items) <= high:
            problems.append(f"The {name} visual has {len(items)} {_ITEM_NAMES[visual.type]}, "
                            f"the brand allows {low} to {high}")
    if visual.type == "ranked_bars" and visual.key_index >= len(visual.bars):
        problems.append("The key bar of the ranked bars does not exist")
    if visual.type == "compare_bars" and visual.moved:
        roles = list(options.get("changed_roles") or [])
        if roles and visual.changed_role not in roles:
            problems.append(f"The changed bar uses the role \"{visual.changed_role}\", "
                            f"the brand allows {', '.join(roles)}")
    if visual.type == "quote" and visual.attribution and options.get("attribution") is False:
        problems.append("The quote has an attribution, which the brand switched off")
    return problems, details


def visual_allowed(check: Check) -> Outcome:
    problems, details = visual_problems(check.design, check.spec.visual)
    return verdict(problems, "The visual is one the brand allows, within its bounds.", details)


def motion(check: Check) -> Outcome:
    if check.context.kind != "video_scene":
        raise Skip("Not a video: there is no motion to check.")
    raise Skip("The motion check belongs to the whole video; its result is added with motion_outcome().")


def motion_outcome(check: MotionCheck, motion_source: str) -> Outcome:
    """The ``motion`` rule from the renderer's motion check (``RenderedVideo.check`` and ``motion_source``)."""
    details = {"motion_source": motion_source, "issues": [issue.model_dump() for issue in check.issues]}
    if not check.ok:
        return verdict([f"{issue.kind.replace('_', ' ')}: {issue.message}" for issue in check.issues]
                       or ["The motion did not pass its check"], "", details)
    if motion_source == "preset":
        return verdict([], "The motion passed its check.", details, note="Default motion was used.")
    return Outcome(True, "Something moves in every scene and every scene comes to rest on the still composition.",
                   details)
