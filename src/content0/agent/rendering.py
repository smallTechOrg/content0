"""Render, preflight, the design-fix loop and video export for one asset.

The same code serves the create flow, refines, manual edits and restores (agent.md › Rendering and
preflight inside the pipeline). Nothing here is persisted: results stay on the ``AssetDraft``.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from content0.agent import blocks
from content0.agent.state import AssetDraft, PostState, Run, SizeOutput, VideoFiles
from content0.agent.steps import design, fix
from content0.contracts.preflight import PreflightContext, PreflightReport
from content0.contracts.render import RenderedStill, RenderSessionPort
from content0.contracts.specs import CarouselSpec, Motion, VideoSpec, slides_of
from content0.design.defaults import resolve_color_roles
from content0.errors import RenderError
from content0.llm.client import LLMError
from content0.logging import get_logger
from content0.preflight.runner import run_preflight, with_motion
from content0.render.export import FFMPEG_MISSING_REASON, build_pdf, export_gif, export_mp4, ffmpeg_path

log = get_logger(__name__)

DEFAULT_MOTION_NOTE = "Default motion was used."
_CONTEXT_KIND = {"image": "image", "carousel": "carousel_slide", "video": "video_scene"}


def video_available(run: Run) -> bool:
    return ffmpeg_path(run.deps.settings) is not None


async def _stills(rs: RenderSessionPort, post: PostState, asset: AssetDraft, size_key: str) -> list[RenderedStill]:
    bundle, spec = post.bundle, asset.spec
    mode = asset.mode or None
    if isinstance(spec, CarouselSpec):
        return list(await rs.render_carousel(bundle, spec, size_key, mode=mode))  # type: ignore[call-arg]
    if isinstance(spec, VideoSpec):
        return [await rs.render_image(bundle, scene.slide, size_key, mode=mode)  # type: ignore[call-arg]
                for scene in spec.scenes]
    return [await rs.render_image(bundle, spec, size_key, mode=mode)]  # type: ignore[call-arg]


async def render_asset(rs: RenderSessionPort, post: PostState, asset: AssetDraft) -> None:
    """The stills of every size (for a video: every scene as a still). ``RenderError`` or ``FontMissing``:
    the asset is ``failed`` with the code and hint; nothing is raised."""
    if asset.failed:
        return
    design_system = post.bundle.design
    outputs: dict[str, SizeOutput] = {}
    try:
        if not post.size_keys:
            raise RenderError("This brand has no size to render at.", hint="Add a size to the design system.")
        for size_key, channels in post.size_keys.items():
            size = design_system.size(size_key)
            if size is None:
                raise RenderError(f"The size \"{size_key}\" is not in the design system.")
            stills = await _stills(rs, post, asset, size_key)
            outputs[size_key] = SizeOutput(size_key=size_key, channels=list(channels), width=size.width,
                                           height=size.height, stills=stills)
    except RenderError as exc:
        asset.fail(exc.code, exc.message, exc.hint)
        return
    except Exception as exc:  # noqa: BLE001 - a render problem never loses the captions
        log.exception("render_failed", error=type(exc).__name__)
        asset.fail("render_failed", "The visual could not be rendered.")
        return
    asset.outputs = outputs


def _context(post: PostState, asset: AssetDraft, index: int, padded: bool = False) -> PreflightContext:
    return PreflightContext(source_texts=post.source_texts(), kind=_CONTEXT_KIND[asset.kind],  # type: ignore[arg-type]
                            slide_index=index, padded=padded)


def preflight_asset(post: PostState, asset: AssetDraft) -> None:
    """One report per slide per size, from the stills."""
    if asset.failed:
        return
    slides = slides_of(asset.spec)
    for output in asset.outputs.values():
        output.reports = [run_preflight(post.bundle, slide, still, _context(post, asset, index))
                          for index, (slide, still) in enumerate(zip(slides, output.stills, strict=False))]


def failure_count(asset: AssetDraft) -> int:
    return sum(1 for output in asset.outputs.values() for report in output.reports
               for result in report.results if result.status == "fail")


def reports_of(asset: AssetDraft) -> list[PreflightReport]:
    return [report for output in asset.outputs.values() for report in output.reports]


async def fix_loop(run: Run, rs: RenderSessionPort, post: PostState, asset: AssetDraft) -> int:
    """Failures a copy change can fix go back to the designer, at most ``CONTENT0_DESIGN_FIX_ROUNDS``
    times; the corrected design is rendered and checked again and kept when it is no worse. Returns the
    number of rounds that changed the design."""
    changed = 0
    if asset.failed:
        return changed
    for _ in range(max(0, int(run.deps.settings.design_fix_rounds))):
        lines = fix.preflight_violations(post, asset.kind, {key: (output.reports, output.stills)
                                                            for key, output in asset.outputs.items()})
        if not lines:
            break
        try:
            raw, note = await fix.design_fix(run, post, asset.kind, blocks.spec_json(asset.spec), lines)
        except LLMError as exc:
            log.warning("design_fix_failed", error=exc.code)
            break
        candidate, _errors = design.parse_spec(asset.kind, raw)
        if candidate is None:
            break
        design.normalise(post, candidate)
        if isinstance(candidate, VideoSpec) and isinstance(asset.spec, VideoSpec):
            candidate.motion = asset.spec.motion
        trial = AssetDraft(kind=asset.kind, option_index=asset.option_index, spec=candidate, mode=asset.mode)
        await render_asset(rs, post, trial)
        if trial.failed:
            break
        preflight_asset(post, trial)
        if failure_count(trial) > failure_count(asset):
            break
        asset.spec, asset.outputs = trial.spec, trial.outputs
        asset.note = "\n".join(part for part in (asset.note, note) if part)
        asset.motion_checked = False
        changed += 1
    return changed


async def export_video(run: Run, rs: RenderSessionPort, post: PostState, asset: AssetDraft, workdir: Path) -> None:
    """Frames of every size, MP4, GIF and poster; the final reports come from the scenes' hold frames plus
    the ``motion`` rule. Motion that does not pass at a size falls back to the default motion there."""
    if asset.failed or not isinstance(asset.spec, VideoSpec):
        return
    spec, bundle, settings = asset.spec, post.bundle, run.deps.settings
    ground = resolve_color_roles(bundle.design, asset.mode).get("ground", "")
    try:
        if not video_available(run):
            raise RenderError("Video cannot be made on this machine yet.", code="video_unavailable",
                              hint=FFMPEG_MISSING_REASON)
        for size_key, output in asset.outputs.items():
            target = workdir / f"asset{asset.option_index}" / size_key
            rendered = output.video if asset.motion_checked else None
            if rendered is None:
                rendered = await rs.render_video(bundle, spec, size_key, workdir=target,  # type: ignore[call-arg]
                                                 mode=asset.mode or None)
            used_default = spec.motion.source == "preset" or (
                spec.motion.source == "llm" and rendered.motion_source != "llm")
            if rendered.motion_source == "llm" and not rendered.check.ok:
                preset = spec.model_copy(update={"motion": Motion()})
                rendered = await rs.render_video(bundle, preset, size_key, workdir=target,  # type: ignore[call-arg]
                                                 mode=asset.mode or None)
                used_default = True
            mp4 = await export_mp4(rendered.frames_dir, rendered.fps, target / "video.mp4", pad_color=ground)
            gif = await export_gif(rendered.frames_dir, rendered.fps, target / "video.gif",
                                   width=int(settings.gif_width), gif_fps=int(settings.gif_fps))
            notes = list(mp4.notes)
            if used_default:
                asset.default_motion = True
                notes.append(DEFAULT_MOTION_NOTE)
            output.video = rendered
            output.stills = list(rendered.scene_holds)
            output.reports = [
                with_motion(run_preflight(bundle, scene.slide, hold, _context(post, asset, index, mp4.padded)),
                            bundle, rendered.check, rendered.motion_source)
                for index, (scene, hold) in enumerate(zip(spec.scenes, rendered.scene_holds, strict=False))
            ]
            output.video_files = VideoFiles(
                html=rendered.html, mp4=await asyncio.to_thread(mp4.path.read_bytes),
                gif=await asyncio.to_thread(gif.path.read_bytes), poster=rendered.scene_holds[-1].png,
                mp4_size=(mp4.width, mp4.height), gif_size=(gif.width, gif.height),
                meta={"duration_ms": mp4.duration_ms or rendered.duration_ms, "fps": mp4.fps or rendered.fps,
                      "frame_count": mp4.frame_count or rendered.frame_count, "padded": mp4.padded,
                      "notes": notes, "motion_source": rendered.motion_source},
            )
            await asyncio.to_thread(shutil.rmtree, target, True)
    except RenderError as exc:
        asset.fail(exc.code, exc.message, exc.hint)
    except Exception as exc:  # noqa: BLE001 - a render problem never loses the captions
        log.exception("video_export_failed", error=type(exc).__name__)
        asset.fail("render_failed", "The video could not be rendered.")


def finalize(post: PostState, asset: AssetDraft) -> None:
    """The asset's final status, the carousel PDFs, and what must be disclosed in the design note."""
    if asset.failed:
        return
    if isinstance(asset.spec, CarouselSpec):
        try:
            for output in asset.outputs.values():
                output.pdf = build_pdf([still.png for still in output.stills])
        except RenderError as exc:
            asset.fail(exc.code, exc.message, exc.hint)
            return
    # a brand rule that no enabled preflight rule shows (for example a forbidden word) is said in the note
    hidden = [violation for violation in design.violations_of(post, asset.spec)
              if post.bundle.design.rule(violation.rule) is None]   # type: ignore[arg-type]
    disclosed = [f"Brand rule not met: {violation.message}" for violation in hidden]
    if asset.default_motion:
        disclosed.append(DEFAULT_MOTION_NOTE)
    for line in dict.fromkeys(disclosed):
        if line not in asset.note:
            asset.note = "\n".join(part for part in (asset.note, line) if part)
    passed = all(report.passed for report in reports_of(asset)) and bool(reports_of(asset))
    asset.status = "ready" if passed and not asset.default_motion and not hidden else "flagged"
