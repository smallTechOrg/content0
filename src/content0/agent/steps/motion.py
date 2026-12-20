"""Pipeline step ``motion``: the model writes how the parts of each scene move; a real browser checks it;
issues go back at most ``CONTENT0_MOTION_FIX_ATTEMPTS`` times; then the default motion is used. Never fails.
"""

from __future__ import annotations

from pathlib import Path

from content0.agent import blocks
from content0.agent.state import AssetDraft, PostState, Run
from content0.contracts.render import MotionIssue, RenderedVideo, RenderSessionPort, SceneOutline
from content0.contracts.specs import Motion, VideoSpec
from content0.errors import RenderError
from content0.llm.client import LLMError
from content0.logging import get_logger
from content0.render.motion import motion_parts, scene_outline, validate_motion_css
from content0.render.video import INTRO_MS

log = get_logger(__name__)

FALLBACK_NOTE = "Default motion was used."


class _MotionReply(blocks.Reply):
    css: str
    note: str = ""


def outline_text(outlines: list[SceneOutline]) -> str:
    lines = []
    for outline in outlines:
        lines.append(f"Scene {outline.scene} (selector [data-scene=\"{outline.scene}\"]; starts at "
                     f"{outline.start_ms} ms, holds {outline.hold_ms} ms)")
        for part in outline.parts:
            items = f", {part.items} items ([data-item=\"1\"] to [data-item=\"{part.items}\"])" if part.items else ""
            lines.append(f"  - {part.part}: {part.kind.replace('_', ' ')}{items}")
    return "\n".join(lines)


def _issue_lines(issues: list[MotionIssue]) -> str:
    return "\n".join(f"{number}. {issue.kind.replace('_', ' ')}: {issue.message}"
                     for number, issue in enumerate(issues[:12], start=1))


async def motion_loop(run: Run, rs: RenderSessionPort, post: PostState, asset: AssetDraft, workdir: Path) -> str:
    """llm -> validate -> render check -> fix (bounded) -> default motion. Returns what happened, in words.

    The check runs on the first size; ``export_video`` renders the other sizes and falls back per size."""
    spec = asset.spec
    if asset.failed or not isinstance(spec, VideoSpec) or not asset.outputs:
        return ""
    size_key = next(iter(asset.outputs))
    outline = outline_text(scene_outline(post.bundle, spec, size_key))
    attempts = max(0, int(run.deps.settings.motion_fix_attempts))
    target = workdir / f"asset{asset.option_index}" / size_key
    css, note, issues = "", "", []
    rendered: RenderedVideo | None = None
    passed = False
    for attempt in range(attempts + 1):
        try:
            if attempt == 0:
                reply: _MotionReply = await blocks.ask(run, post.bundle, "motion", {
                    "outline": outline, "intro_ms": INTRO_MS}, schema=_MotionReply, temperature=0.6)
            else:
                reply = await blocks.ask(run, post.bundle, "motion_fix", {
                    "outline": outline, "css": css, "issues": _issue_lines(issues), "intro_ms": INTRO_MS,
                }, schema=_MotionReply, temperature=0.3)
        except LLMError as exc:
            log.warning("motion_call_failed", error=exc.code, attempt=attempt)
            break
        css, note = reply.css.strip(), reply.note.strip()
        issues = validate_motion_css(css, motion_parts(spec))
        if issues:
            log.info("motion_check", ok=False, attempt=attempt, issues=len(issues), stage="validate")
            continue
        spec.motion = Motion(source="llm", css=css, note=note[:300])
        try:
            rendered = await rs.render_video(post.bundle, spec, size_key, workdir=target,  # type: ignore[call-arg]
                                             mode=asset.mode or None)
        except RenderError as exc:
            asset.fail(exc.code, exc.message, exc.hint)
            return "The video could not be rendered."
        except Exception as exc:  # noqa: BLE001 - a render problem never loses the captions
            log.exception("motion_render_failed", error=type(exc).__name__)
            asset.fail("render_failed", "The video could not be rendered.")
            return "The video could not be rendered."
        issues = list(rendered.check.issues)
        passed = rendered.check.ok and rendered.motion_source == "llm"
        log.info("motion_check", ok=passed, attempt=attempt, issues=len(issues), stage="render")
        if passed:
            break
    if passed and rendered is not None:
        asset.outputs[size_key].video = rendered
        asset.motion_checked = True
        return "Motion written and checked."
    spec.motion = Motion(source="preset", css="", note=FALLBACK_NOTE)
    asset.default_motion = True
    asset.motion_checked = False
    return FALLBACK_NOTE
