"""Prompt to animation (Phase 3, P3-B): the ``produce_animation`` job.

    write (one model call: the stage and the captions) -> check in the browser -> fix (at most two more model
    calls, fed the issues) -> export every size (frames, MP4, GIF, poster) -> save as a video post in draft

The result goes through the normal review flow: its brand checks are rule results like any other visual's,
so a failed check needs an admin and a written reason to approve (A14). A remix is the same job with an
instruction and the current animation as the starting point.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

import anyio
from pydantic import BaseModel, Field, ValidationError

from content0.agent import blocks
from content0.agent.state import AssetDraft, PlanDraft, PostState, Run, SizeOutput, VideoFiles
from content0.agent.steps.context import resolve_mode, resolve_sizes
from content0.agent.steps.persist import release_job, save_post
from content0.channels import CHANNELS, channel_info
from content0.clock import utc_now
from content0.contracts.jobs import StepDef
from content0.contracts.preflight import PreflightReport, RuleResult
from content0.contracts.production import CaptionDraft, Direction, PostRequest
from content0.contracts.render import DomReport, RenderedStill
from content0.contracts.specs import AnimationSpec
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.deps import Deps, get_deps
from content0.errors import AppError, NotFound
from content0.jobs.reporter import StepReporter
from content0.logging import get_logger
from content0.posts.service import limit_flags
from content0.render.animation import AnimationIssue, brief_of, brief_text, describe
from content0.render.export import export_gif, export_mp4
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

FIX_ATTEMPTS = 2
_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (    # rule, label, issue kinds it covers
    ("anim_code", "Safe code only", ("invalid", "blocked_request")),
    ("anim_errors", "No script errors", ("script_error",)),
    ("anim_loop", "Loops cleanly", ("not_looping",)),
    ("anim_motion", "Moves", ("no_motion", "blank")),
    ("anim_palette", "Brand colours only", ("off_palette",)),
    ("anim_fonts", "Brand fonts only", ("off_brand_font",)),
    ("anim_safe_area", "Text inside the safe area", ("outside_safe_area",)),
    ("anim_overlap", "Text clear of shapes", ("text_overlap",)),
    ("anim_composition", "Fills the stage", ("small_composition",)),
    ("anim_words", "Few words on screen", ("too_many_words",)),
)


class _Reply(BaseModel):
    title: str = ""
    note: str = ""
    loop_ms: int = 6000
    html: str = ""
    css: str = ""
    js: str = ""
    footer: str = ""
    captions: dict[str, str] = Field(default_factory=dict)


class _FixReply(BaseModel):
    loop_ms: int = 6000
    html: str = ""
    css: str = ""
    js: str = ""
    note: str = ""


def _steps() -> list[StepDef]:
    return [StepDef(key="write", label="Writing the animation", hint="The idea in motion, in the brand's colours"),
            StepDef(key="check", label="Brand checks", hint="Played in a real browser: loop, colours, fonts, "
                                                             "safe area, errors"),
            StepDef(key="fix", label="Fixing", hint="Only when a check failed, at most twice"),
            StepDef(key="export", label="Exporting", hint="MP4, GIF and a poster for every size"),
            StepDef(key="save", label="Saving", hint="The post goes to draft for review")]


def report_of(issues: list[AnimationIssue]) -> PreflightReport:
    """The checks as rule results, so that review and approval treat them like any other visual's."""
    results: list[RuleResult] = []
    for rule, label, kinds in _RULES:
        found = [issue for issue in issues if issue.kind in kinds]
        severity = "warn" if rule == "anim_words" else "fail"
        status = ("warn" if severity == "warn" else "fail") if found else "pass"
        results.append(RuleResult(rule=rule, label=label, status=status, severity=severity,  # type: ignore[arg-type]
                                  message="; ".join(issue.message for issue in found)[:600]))
    return PreflightReport(passed=not any(result.status == "fail" for result in results), results=results,
                           checked_at=utc_now())


def _clamp_loop(value: int) -> int:
    return max(2000, min(12000, int(value or 6000)))


def _load(ctx: TenantContext, post_id: str) -> tuple[PostRequest, AnimationSpec | None, str | None]:
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        try:
            direction = Direction.model_validate(post.direction or {})
        except ValidationError:
            direction = Direction()
        channels = [channel for channel in (post.channels or []) if channel in CHANNELS]
        request = PostRequest(post_id=post.id, brand_id=post.brand_id, topic=post.topic, channels=channels,
                              format="video", direction=direction)  # type: ignore[arg-type]
        current: AnimationSpec | None = None
        asset_id: str | None = None
        for row in post.assets:
            if row.kind == "animation":
                try:
                    current = AnimationSpec.model_validate(row.spec)
                    asset_id = row.id
                except ValidationError:
                    current = None
                break
    return request, current, asset_id


def _channels_block(state: PostState) -> str:
    return "\n".join(f"- {channel}: {channel_info(channel).label}, at most {channel_info(channel).caption_limit} "
                     "characters" for channel in state.request.channels)


async def produce_animation(ctx: TenantContext, post_id: str, *, deps: Deps, report: StepReporter,
                            instruction: str | None = None, model: bool = True) -> dict:
    """Write (or, with ``instruction``, remix; with ``model=False``, only render again), check, fix, export,
    save. Returns ``{"post_id", "revision", "passed", "attempts"}``."""
    run = Run(ctx=ctx, deps=deps, report=report)
    report.declare(_steps())
    from content0.brands import service as brand_service

    request, current, asset_id = await anyio.to_thread.run_sync(_load, ctx, post_id)
    bundle = await anyio.to_thread.run_sync(brand_service.load_bundle, ctx, request.brand_id)
    state = PostState(request=request, post_id=post_id, bundle=bundle, format="video", first_generation=current is None)
    state.mode, _ = resolve_mode(bundle, request.direction)
    state.size_keys = resolve_sizes(bundle, list(request.channels), request.direction.sizes,
                                    request.direction.export_sizes)
    primary = next(iter(state.size_keys), bundle.design.default_size)
    canvas = brief_text(brief_of(bundle, primary, state.mode or None))
    others = ", ".join(f"{brief.stage.width}×{brief.stage.height} px stage" for brief in
                       (brief_of(bundle, key, state.mode or None) for key in list(state.size_keys)[1:])) or "none"
    direction = "\n".join(part for part in (request.direction.angle or "", request.direction.notes or "") if part)

    spec: AnimationSpec
    captions: dict[str, str] = {}
    title = ""
    attempts = 0
    async with deps.engine.open(ctx) as session:
        report.start("write")
        if model:
            remix = ""
            if current is not None and instruction:
                remix = (f"REMIX: change the current animation as asked, keep what is not mentioned.\n"
                         f"ASKED: {instruction}\nCURRENT html:\n{current.html}\nCURRENT css:\n{current.css}\n"
                         f"CURRENT js:\n{current.js}\nCURRENT loop_ms: {current.loop_ms}\n\n")
            reply: _Reply = await blocks.ask(run, bundle, "animation", {
                "idea": request.topic, "direction": direction or "(none: you decide)", "remix": remix,
                "canvas": canvas, "other_sizes": others, "channels": _channels_block(state)},
                schema=_Reply, temperature=0.8)
            attempts = 1
            spec = AnimationSpec(prompt=request.topic[:2000], title=reply.title[:140], html=reply.html,
                                 css=reply.css, js=reply.js, loop_ms=_clamp_loop(reply.loop_ms),
                                 footer=reply.footer[:160], note=reply.note[:600],
                                 speed=current.speed if current else 1.0)
            captions, title = reply.captions, reply.title
        else:
            if current is None:
                raise AppError("animation_missing", "This post has no animation to render.")
            spec = current
            attempts = current.attempts
        report.done("write", spec.note or "Written")

        async def check_all(candidate: AnimationSpec) -> list[AnimationIssue]:
            """Every size the post needs: an animation that fits a portrait canvas may not fit a wide one."""
            found: list[AnimationIssue] = []
            for size_key in state.size_keys or {primary: []}:
                rendered = await session.render_animation(bundle, candidate, size_key, mode=state.mode or None)
                size = f" (at {rendered.width}×{rendered.height})" if len(state.size_keys) > 1 else ""
                found.extend(AnimationIssue(issue.kind, issue.message + size, issue.severity)
                             for issue in rendered.check.issues)
                if any(issue.kind == "invalid" for issue in rendered.check.issues):
                    break                       # the same code is refused at every size
            return found

        def passing(found: list[AnimationIssue]) -> bool:
            return not any(issue.severity == "fail" for issue in found)

        report.start("check")
        issues = await check_all(spec)
        report.done("check", "Passed" if passing(issues) else f"{len(issues)} issue(s)")
        report.start("fix")
        fixes = 0
        while model and not passing(issues) and fixes < FIX_ATTEMPTS:
            fixes += 1
            failing = [issue for issue in issues if issue.severity == "fail"]
            report.note("fix", f"Try {fixes + 1}: {', '.join(sorted({issue.kind for issue in failing}))}")
            try:
                fixed: _FixReply = await blocks.ask(run, bundle, "animation_fix", {
                    "idea": request.topic, "canvas": canvas, "loop_ms": spec.loop_ms, "html": spec.html,
                    "css": spec.css, "js": spec.js or "(none)", "issues": describe(issues)},
                    schema=_FixReply, temperature=0.4)
            except AppError as exc:
                log.warning("animation_fix_failed", code=exc.code)
                break
            attempts += 1
            spec = spec.model_copy(update={"html": fixed.html, "css": fixed.css, "js": fixed.js,
                                           "loop_ms": _clamp_loop(fixed.loop_ms),
                                           "note": (fixed.note or spec.note)[:600]})
            issues = await check_all(spec)
        if fixes:
            report.done("fix", "Passed after fixing" if passing(issues) else "Still has issues; flagged")
        else:
            report.skip("fix", "Nothing to fix" if passing(issues) else "Rendered again without the model")

        report.start("export")
        draft = AssetDraft(kind="animation", option_index=0, spec=spec, mode=state.mode, asset_id=asset_id,
                           note=spec.note)
        workroot = Path(tempfile.mkdtemp(prefix="content0-anim-"))
        try:
            all_issues: list[AnimationIssue] = []
            for size_key, channels in state.size_keys.items():
                rendered = await session.render_animation(bundle, spec, size_key, mode=state.mode or None,
                                                          workdir=workroot / size_key)
                all_issues.extend(issue for issue in rendered.check.issues
                                  if (issue.kind, issue.message) not in {(i.kind, i.message) for i in all_issues})
                output = SizeOutput(size_key=size_key, channels=list(channels), width=rendered.width,
                                    height=rendered.height)
                dom = DomReport(width=rendered.width, height=rendered.height, background="", mode=state.mode,
                                size_key=size_key)
                output.stills = [RenderedStill(png=rendered.poster, html=rendered.html, dom=dom)]
                output.reports = [report_of(rendered.check.issues)]
                if rendered.frames_dir is not None and rendered.poster:
                    ground = brief_of(bundle, size_key, state.mode or None).colors["--ground"]
                    mp4 = await export_mp4(rendered.frames_dir, rendered.fps, workroot / size_key / "video.mp4",
                                           pad_color=ground)
                    gif = await export_gif(rendered.frames_dir, rendered.fps, workroot / size_key / "video.gif",
                                           width=int(deps.settings.gif_width), gif_fps=int(deps.settings.gif_fps))
                    output.video_files = VideoFiles(
                        html=rendered.html, mp4=await asyncio.to_thread(mp4.path.read_bytes),
                        gif=await asyncio.to_thread(gif.path.read_bytes), poster=rendered.poster,
                        mp4_size=(mp4.width, mp4.height), gif_size=(gif.width, gif.height),
                        meta={"duration_ms": mp4.duration_ms or rendered.duration_ms, "fps": mp4.fps or rendered.fps,
                              "frame_count": mp4.frame_count or rendered.frame_count, "padded": mp4.padded,
                              "notes": list(mp4.notes), "motion_source": "animation"})
                draft.outputs[size_key] = output
            draft.spec = spec.model_copy(update={
                "attempts": attempts, "issues": [f"{issue.kind}: {issue.message}"[:300] for issue in all_issues]})
            failed = [issue for issue in all_issues if issue.severity == "fail"]
            draft.status = "flagged" if failed else "ready"
            report.done("export", f"{len(draft.outputs)} size(s)")
        except AppError as exc:
            draft.fail(exc.code, exc.message, exc.hint)
            report.done("export", exc.message)
        finally:
            await asyncio.to_thread(shutil.rmtree, workroot, True)

    state.assets = [draft]
    for channel in request.channels:
        text = (captions.get(channel) or "").strip()
        if text:
            state.captions[channel] = CaptionDraft(channel=channel, text=text, flags=limit_flags(channel, text))
    if title:
        state.plan = PlanDraft(title=title[:120], key_message=spec.note, format="video",
                               format_reason="A custom animation from your idea.")
    report.start("save")
    revision = await anyio.to_thread.run_sync(lambda: save_post(ctx, deps, state))
    report.done("save", f"Revision {revision}" if revision else "Saved")
    return {"post_id": post_id, "revision": revision, "passed": draft.status == "ready", "attempts": attempts}


async def handle_produce_animation(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_id": str, "instruction": str | null, "model": bool}``."""
    post_id = str(input.get("post_id") or "")
    try:
        return await produce_animation(ctx, post_id, deps=get_deps(), report=report,
                                       instruction=input.get("instruction") or None,
                                       model=bool(input.get("model", True)))
    finally:
        await anyio.to_thread.run_sync(release_job, ctx, [post_id], report.job_id)

