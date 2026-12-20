"""Motion CSS: allow-list validation, the preset, the scene outline. (Slice P1-C fills this in.)"""

from __future__ import annotations

from content0.contracts.brand import BrandBundle
from content0.contracts.render import MotionIssue, SceneOutline
from content0.contracts.specs import VideoSpec

_OWNER = "P1-C: render/motion.py"


def validate_motion_css(css: str, parts: list[str]) -> list[MotionIssue]:
    """Allow-list of at-rules, selectors and properties (agent.md › Motion video)."""
    raise NotImplementedError(_OWNER)


def preset_motion(spec: VideoSpec) -> str:
    """The deterministic staggered reveal used when no model-written motion passes."""
    raise NotImplementedError(_OWNER)


def scene_outline(bundle: BrandBundle, spec: VideoSpec, size_key: str) -> list[SceneOutline]:
    """Parts, items and start times per scene, for the motion prompt."""
    raise NotImplementedError(_OWNER)
