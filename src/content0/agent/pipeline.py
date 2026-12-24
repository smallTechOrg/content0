"""``run_production``: context, plan, draft, review, design, render, (motion), preflight, save.

A fixed pipeline, not a tool-calling loop: the renderer and preflight run at fixed points, every time, and
their observations go back to the model in bounded loops (agent.md › Assembly).
"""

from __future__ import annotations

import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import anyio

from content0.agent import rendering
from content0.agent.batching import run_batched
from content0.agent.state import AssetDraft, PostState, ProductionState, Run
from content0.agent.steps import design, draft, motion, persist, plan, review
from content0.agent.steps.context import gather_context
from content0.brands import service as brand_service
from content0.contracts.jobs import StepDef
from content0.contracts.production import FailedPost, PostRequest, ProductionResult
from content0.deps import Deps
from content0.errors import AppError, RenderError
from content0.jobs.reporter import StepReporter
from content0.logging import get_logger
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

STEP_DEFS: dict[str, tuple[str, str]] = {
    "context": ("Gathering context", "The brand's knowledge, your references and its example posts"),
    "plan": ("Planning", "Key message, angle, facts and format"),
    "draft": ("Writing captions", "One caption per channel, in the brand's voice"),
    "review": ("Editor review", "Scoring, fact-checking and rewriting weak drafts"),
    "design": ("Designing", "The words and data on the visual"),
    "render": ("Rendering", "Every size, in a real browser"),
    "motion": ("Animating", "Motion written, checked and corrected"),
    "preflight": ("Brand checks", "Every rule of the design system, on every slide"),
    "save": ("Saving", "Captions, visuals and the first revision"),
}


def steps_for(video: bool) -> list[StepDef]:
    keys = ["context", "plan", "draft", "review", "design", "render", *(["motion"] if video else []),
            "preflight", "save"]
    return [StepDef(key=key, label=STEP_DEFS[key][0], hint=STEP_DEFS[key][1]) for key in keys]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _mark(code: str, message: str) -> Callable[[PostState, Exception], None]:
    def on_fail(post: PostState, error: Exception) -> None:
        detail = getattr(error, "message", "") or ""
        post.fail(code, message, detail or None)
    return on_fail


def _by_brand(posts: list[PostState]) -> list[list[PostState]]:
    groups: dict[str, list[PostState]] = {}
    for post in posts:
        groups.setdefault(post.bundle.version_id, []).append(post)
    return list(groups.values())


def _init_state(ctx: TenantContext, requests: list[PostRequest], report: StepReporter) -> ProductionState:
    """One ``PostState`` per request; the bundle of each brand is loaded once. A brand that is not ready
    fails its posts (``brand_not_ready``), the others continue."""
    bundles: dict[str, object] = {}
    posts: list[PostState] = []
    failed: list[tuple[PostRequest, AppError]] = []
    for request in requests:
        if request.brand_id not in bundles:
            try:
                bundles[request.brand_id] = brand_service.load_bundle(ctx, request.brand_id)
            except AppError as exc:
                bundles[request.brand_id] = exc
        loaded = bundles[request.brand_id]
        if isinstance(loaded, AppError):
            failed.append((request, loaded))
            continue
        posts.append(PostState(request=request, post_id=request.post_id, bundle=loaded))  # type: ignore[arg-type]
    return ProductionState(job_id=report.job_id, posts=posts, usage=report.usage, rejected=failed)


async def run_production(ctx: TenantContext, requests: list[PostRequest], *, deps: Deps,
                         report: StepReporter) -> ProductionResult:
    run = Run(ctx=ctx, deps=deps, report=report)
    state = await anyio.to_thread.run_sync(_init_state, ctx, requests, report)
    rejected, posts = state.rejected, state.posts
    report.declare(steps_for(any(request.format == "video" for request in requests)))

    def alive() -> list[PostState]:
        return [post for post in posts if post.alive]

    async def batched(fn: Callable[[Run, list], Awaitable[None]], items: list, size: int,
                      on_fail: Callable[[object, Exception], None]) -> None:
        async def call(group: list) -> None:
            await fn(run, group)
        await run_batched(call, items, size, on_fail, limit=run.parallel)

    report.start("context")
    for post in posts:
        await gather_context(run, post)
    facts = sum(len(post.facts) for post in posts)
    warnings = sum(len(post.warnings) for post in posts)
    report.done("context", f"{_plural(facts, 'fact')} from the brand's material and references"
                + (f" · {_plural(warnings, 'warning')}" if warnings else "")
                + ("" if facts else " (prompts will state no specific facts)"))

    report.start("plan")
    for group in _by_brand(alive()):
        await batched(plan.plan_batch, group, plan.PLAN_BATCH,
                      _mark("plan_failed", "The post could not be planned."))  # type: ignore[arg-type]
    for post in alive():
        plan.resolve_format_mode_sizes(post)
    planned = alive()
    report.done("plan", (f"Key message: {planned[0].plan.key_message[:140]}" if len(planned) == 1 and planned[0].plan
                         else f"{_plural(len(planned), 'post')} planned")
                + (f" · {_plural(len(posts) - len(planned), 'post')} could not be planned"
                   if len(planned) < len(posts) else ""))

    report.start("draft")
    for items in draft.caption_items(alive()):
        await batched(draft.draft_batch, items, draft.DRAFT_BATCH, draft.flag_missing_caption)  # type: ignore[arg-type]
    for post in alive():
        draft.close_draft(post)
    written = sum(1 for post in posts for caption in post.captions.values() if caption.text)
    missing = sum(1 for post in posts for caption in post.captions.values() if not caption.text)
    report.done("draft", f"{_plural(written, 'caption')} written"
                + (f" · {missing} could not be written: use Refine" if missing else ""))

    report.start("review")
    for items in review.review_items(alive()):
        await batched(review.review_batch, items, review.REVIEW_BATCH, review.keep_unreviewed)  # type: ignore[arg-type]
    for post in alive():
        review.apply_platform_checks(post)
    captions = [caption for post in alive() for caption in post.captions.values() if caption.text]
    scores = [caption.score for caption in captions if caption.score is not None]
    unreviewed = sum(1 for caption in captions if review.UNREVIEWED_FLAG in caption.flags)
    flags = sum(len(caption.flags) for caption in captions)
    report.done("review", (f"Average score {sum(scores) / len(scores):.1f}/10" if scores else "No score")
                + (f" · {unreviewed} could not be reviewed (flagged)" if unreviewed else "")
                + (f" · {_plural(flags, 'flag')} to check" if flags else ""))

    report.start("design")
    for group in _by_brand([post for post in alive() if post.format == "image"]):
        await batched(design.design_image_batch, group, design.IMAGE_BATCH, design.asset_failed)  # type: ignore[arg-type]
    await batched(design.design_single, [post for post in alive() if post.format != "image"], 1,
                  design.asset_failed)  # type: ignore[arg-type]
    for post in alive():
        if not post.assets:
            design.asset_failed(post, RuntimeError())
        for asset in post.assets:
            if post.warnings and asset.option_index == 0:
                mode_notes = [warning for warning in post.warnings if warning.startswith("No mode was chosen")]
                asset.note = "\n".join(part for part in (asset.note, *mode_notes) if part)
    assets: list[tuple[PostState, AssetDraft]] = [(post, asset) for post in alive() for asset in post.assets]
    designed = sum(1 for _, asset in assets if not asset.failed)
    report.done("design", f"{_plural(designed, 'design')} written"
                + (f" · {len(assets) - designed} could not be designed" if designed < len(assets) else ""))

    videos = [(post, asset) for post, asset in assets if asset.kind == "video"]
    with tempfile.TemporaryDirectory(prefix="content0-job-") as temporary:
        workdir = Path(temporary)
        try:
            await _produce_visuals(run, assets, videos, workdir)
        except RenderError as exc:      # the browser itself will not start: every visual fails, captions stay
            for _, asset in assets:
                if not asset.failed and asset.status == "pending":
                    asset.fail(exc.code, exc.message, exc.hint)
            for key in ("render", "motion", "preflight"):
                if any(step.key == key and step.status in ("pending", "running") for step in report.steps()):
                    report.skip(key, exc.message)

        report.start("save")
        saved = 0
        for post in posts:
            if not post.alive:
                continue            # a post that failed keeps exactly what it had; its error is in the result
            revision = await anyio.to_thread.run_sync(persist.save_post, ctx, deps, post)
            saved += 1 if revision is not None else 0
        report.done("save", f"{_plural(saved, 'post')} saved")

    failed = [FailedPost(post_id=post.post_id, error=post.failed) for post in posts if post.failed is not None]
    failed += [FailedPost(post_id=request.post_id,
                          error={"code": exc.code, "message": exc.message, "hint": exc.hint})  # type: ignore[arg-type]
               for request, exc in rejected]
    return ProductionResult(post_ids=[request.post_id for request in requests], failed=failed)


async def _produce_visuals(run: Run, assets: list[tuple[PostState, AssetDraft]],
                           videos: list[tuple[PostState, AssetDraft]], workdir: Path) -> None:
    """render -> (motion) -> preflight with the design-fix loop -> video export, in one browser."""
    report = run.report
    ready = [(post, asset) for post, asset in assets if not asset.failed]
    if not ready:
        report.start("render")
        report.skip("render", "There is no design to render.")
        if any(step.key == "motion" for step in report.steps()):
            report.skip("motion", "There is no video to animate.")
        report.start("preflight")
        report.skip("preflight", "There is nothing to check.")
        return

    report.start("render")
    async with run.deps.engine.open(run.ctx) as rs:
        for index, (post, asset) in enumerate(ready, start=1):
            report.note("render", f"Rendering visual {index} of {len(ready)}")
            await rendering.render_asset(rs, post, asset)
        rendered = sum(len(output.stills) for _, asset in ready for output in asset.outputs.values())
        broken = sum(1 for _, asset in ready if asset.failed)
        report.done("render", f"{_plural(rendered, 'picture')} rendered"
                    + (f" · {_plural(broken, 'visual')} could not be rendered" if broken else ""))

        if any(step.key == "motion" for step in report.steps()):
            report.start("motion")
            outcomes = []
            for post, asset in videos:
                if asset.failed:
                    continue
                outcomes.append(await motion.motion_loop(run, rs, post, asset, workdir))
            if outcomes:
                report.done("motion", " ".join(dict.fromkeys(outcome for outcome in outcomes if outcome)))
            else:
                report.skip("motion", "There is no video to animate.")

        report.start("preflight")
        fixes = 0
        for post, asset in ready:
            rendering.preflight_asset(post, asset)
            fixes += await rendering.fix_loop(run, rs, post, asset)
        for index, (post, asset) in enumerate(videos, start=1):
            if not asset.failed:
                report.note("preflight", f"Exporting video {index} of {len(videos)}")
                await rendering.export_video(run, rs, post, asset, workdir)
        for post, asset in ready:
            rendering.finalize(post, asset)
        failures = sum(rendering.failure_count(asset) for _, asset in ready if not asset.failed)
        flagged = sum(1 for _, asset in ready if asset.status == "flagged")
        report.done("preflight", ("Every check passed" if not failures and not flagged
                                  else f"{_plural(failures, 'check')} failed on {_plural(flagged, 'visual')}")
                    + (f" · {_plural(fixes, 'design')} corrected" if fixes else ""))
