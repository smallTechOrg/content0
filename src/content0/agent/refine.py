"""``run_refine`` and ``rerender``: change captions or a visual by instruction, and render again without
the model (manual edits, restores). A refine that fails leaves the post exactly as it was."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
from pydantic import ValidationError
from sqlalchemy import select

from content0.agent import blocks, prompt_loader, rendering
from content0.agent.state import AssetDraft, Fact, PlanDraft, PostState, Run
from content0.agent.steps import design, motion, persist
from content0.agent.steps.context import gather_context, resolve_mode, resolve_sizes
from content0.agent.steps.draft import item_ids
from content0.agent.steps.review import score_of
from content0.brands import service as brand_service
from content0.channels import CHANNELS, channel_info
from content0.contracts.jobs import StepDef
from content0.contracts.production import CaptionDraft, Direction, PostRequest, RefineRequest, RefineResult
from content0.contracts.specs import slides_of, spec_model_for
from content0.db.models import Asset, Post, PostCaption
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.errors import AppError, NotFound, RenderError, ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.llm.client import LLMInvalidOutput
from content0.posts.revisions import record_revision
from content0.posts.service import limit_flags
from content0.tenancy.context import TenantContext

_DISCLOSED_PREFIXES = ("Brand rule not met:", rendering.DEFAULT_MOTION_NOTE)


class _Refined(blocks.Reply):
    id: str
    text: str
    change_note: str = ""
    score: int | float | None = None


class _RefineCaptionsReply(blocks.Reply):
    captions: list[_Refined]


class _RefineDesignReply(blocks.Reply):
    spec: dict[str, Any]
    note: str = ""


@dataclass
class _AssetRow:
    id: str
    kind: str
    option_index: int
    mode: str
    spec: dict[str, Any]
    note: str


def _load(ctx: TenantContext, post_id: str) -> tuple[PostState, list[_AssetRow]]:
    """The post as a ``PostState`` (captions, stored plan and facts, mode, sizes) and its asset rows."""
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        channels = [channel for channel in (post.channels or []) if channel in CHANNELS]
        try:
            direction = Direction.model_validate(post.direction or {})
        except ValidationError:
            direction = Direction()
        requested = post.requested_format if post.requested_format in ("auto", "image", "carousel", "video") \
            else "auto"
        request = PostRequest(post_id=post.id, brand_id=post.brand_id, topic=post.topic, channels=channels,
                              format=requested, direction=direction,  # type: ignore[arg-type]
                              property_item_id=post.property_item_id)
        stored = post.plan if isinstance(post.plan, dict) else {}
        attribution = stored.get("attribution") if isinstance(stored.get("attribution"), dict) else {}
        plan = PlanDraft(key_message=str(stored.get("key_message") or ""), angle=str(stored.get("angle") or ""),
                         audience_insight=str(stored.get("audience_insight") or ""),
                         source=attribution.get("source") or None, basis=attribution.get("basis") or None)
        facts = [Fact(ref=str(item.get("ref") or f"K{number}"), title=str(item.get("title") or ""),
                      text=str(item.get("text") or ""))
                 for number, item in enumerate(stored.get("facts") or [], start=1) if isinstance(item, dict)]
        captions = {row.channel: CaptionDraft(channel=row.channel, text=row.text, score=row.score,  # type: ignore[arg-type]
                                              draft_score=row.draft_score, review_notes=row.review_notes or "",
                                              flags=[str(flag) for flag in (row.flags or [])])
                    for row in session.scalars(select(PostCaption).where(PostCaption.post_id == post_id))
                    if row.channel in channels}
        rows = [_AssetRow(id=row.id, kind=row.kind, option_index=row.option_index, mode=row.mode or "",
                          spec=row.spec if isinstance(row.spec, dict) else {}, note=row.design_note or "")
                for row in session.scalars(select(Asset).where(Asset.post_id == post_id)
                                           .order_by(Asset.option_index, Asset.created_at))]
        post_format = post.format
    bundle = brand_service.load_bundle(ctx, request.brand_id)
    state = PostState(request=request, post_id=post_id, bundle=bundle, facts=facts, captions=captions,  # type: ignore[arg-type]
                      plan=plan if stored else None, format=post_format, first_generation=False)
    state.mode, _note = resolve_mode(bundle, direction)
    state.size_keys = resolve_sizes(bundle, channels, direction.sizes, direction.export_sizes)  # type: ignore[arg-type]
    return state, rows


def _draft_of(state: PostState, row: _AssetRow) -> AssetDraft | None:
    """The stored asset as a draft to render; None when its spec cannot be read."""
    try:
        spec = spec_model_for(row.kind).model_validate(row.spec)
    except (ValidationError, KeyError):
        return None
    note = "\n".join(line for line in row.note.splitlines() if not line.startswith(_DISCLOSED_PREFIXES))
    mode = row.mode if row.mode in state.bundle.design.modes else state.mode
    return AssetDraft(kind=row.kind, option_index=row.option_index, spec=spec, note=note, mode=mode,
                      asset_id=row.id)


def _steps(*keys: str) -> list[StepDef]:
    labels = {
        "context": ("Gathering context", "The brand's knowledge for this change"),
        "rewrite": ("Rewriting", "Applying your instruction in the brand's voice"),
        "design": ("Redesigning", "The words and data on the visual"),
        "render": ("Rendering", "Every size, in a real browser"),
        "motion": ("Animating", "Motion written, checked and corrected"),
        "preflight": ("Brand checks", "Every rule of the design system, on every slide"),
        "save": ("Saving", "The change and a new revision"),
    }
    return [StepDef(key=key, label=labels[key][0], hint=labels[key][1]) for key in keys]


def _instruction(request: RefineRequest) -> str:
    quick = prompt_loader.quick_instructions().get(request.quick or "", "")
    return "\n".join(part for part in (quick, request.instruction.strip()) if part)


async def _visuals(run: Run, state: PostState, drafts: list[AssetDraft], *, with_model: bool) -> None:
    """render -> (motion) -> preflight (with the fix loop when the model may be asked) -> export."""
    report = run.report
    video = any(draft.kind == "video" for draft in drafts)
    report.start("render")
    with tempfile.TemporaryDirectory(prefix="content0-job-") as temporary:
        workdir = Path(temporary)
        async with run.deps.engine.open(run.ctx) as rs:
            for draft in drafts:
                await rendering.render_asset(rs, state, draft)
            report.done("render", f"{sum(len(o.stills) for d in drafts for o in d.outputs.values())} picture(s)")
            if with_model and video:
                report.start("motion")
                outcomes = [await motion.motion_loop(run, rs, state, draft, workdir)
                            for draft in drafts if draft.kind == "video"]
                report.done("motion", " ".join(dict.fromkeys(outcome for outcome in outcomes if outcome)))
            report.start("preflight")
            for draft in drafts:
                rendering.preflight_asset(state, draft)
                if with_model:
                    await rendering.fix_loop(run, rs, state, draft)
                await rendering.export_video(run, rs, state, draft, workdir)
                rendering.finalize(state, draft)
            failures = sum(rendering.failure_count(draft) for draft in drafts if not draft.failed)
            report.done("preflight", "Every check passed" if not failures else f"{failures} check(s) failed")


async def rerender(ctx: TenantContext, post_id: str, asset_id: str | None, *, deps: Deps,
                   report: StepReporter) -> RefineResult:
    """Render and preflight again, no LLM. ``asset_id`` None = every asset (used by restore, which recorded
    its revision already); with an ``asset_id`` the ``rerender`` revision is recorded here."""
    run = Run(ctx=ctx, deps=deps, report=report)
    report.declare(_steps("render", "preflight", "save"))
    state, rows = await anyio.to_thread.run_sync(_load, ctx, post_id)
    wanted = [row for row in rows if asset_id is None or row.id == asset_id]
    if asset_id is not None and not wanted:
        raise NotFound("This visual does not exist.")
    drafts = [draft for draft in (_draft_of(state, row) for row in wanted) if draft is not None]
    if asset_id is not None and not drafts:
        raise ValidationFailed("The stored design of this visual cannot be read.", hint="Regenerate the post.")
    if drafts:
        try:
            await _visuals(run, state, drafts, with_model=False)
        except RenderError as exc:          # the browser will not start: the visuals are failed, honestly
            for draft in drafts:
                draft.fail(exc.code, exc.message, exc.hint)
            report.skip("render", exc.message)
            report.skip("preflight", "Nothing was rendered.")
    report.start("save")
    revision = ("rerender", "Rendered the visual again after an edit") if asset_id is not None else None
    number = await anyio.to_thread.run_sync(
        lambda: persist.save_asset(ctx, deps, post_id, state.request.brand_id, drafts, revision=revision,  # type: ignore[arg-type]
                                   brand_version_id=state.bundle.version_id))
    report.done("save", f"{len(drafts)} visual(s) rendered again")
    return RefineResult(post_id=post_id, revision=number)


async def run_refine(ctx: TenantContext, post_id: str, request: RefineRequest, *, deps: Deps,
                     report: StepReporter) -> RefineResult:
    """A refine that fails leaves the post exactly as it was."""
    run = Run(ctx=ctx, deps=deps, report=report)
    if request.target == "asset":
        return await _refine_asset(run, post_id, request)
    return await _refine_captions(run, post_id, request)


async def _refine_captions(run: Run, post_id: str, request: RefineRequest) -> RefineResult:
    report, ctx = run.report, run.ctx
    report.declare(_steps("context", "rewrite", "save"))
    state, _rows = await anyio.to_thread.run_sync(_load, ctx, post_id)
    channels = [request.channel] if request.target == "caption" else list(state.request.channels)
    channels = [channel for channel in channels if channel in state.request.channels]
    if not channels:
        raise ValidationFailed("This post has no caption for that channel.")
    instruction = _instruction(request)

    report.start("context")
    current = " ".join(state.captions[channel].text for channel in channels if channel in state.captions)
    await gather_context(run, state, query_extra=f"{current} {instruction}")     # a fresh search
    report.done("context", f"{len(state.facts)} fact(s)")

    report.start("rewrite")
    ids = item_ids([(state, channel) for channel in channels])  # type: ignore[misc]
    listing = "\n\n".join(
        f"### CAPTION {item_id} for {channel_info(channel).label} (at most {channel_info(channel).caption_limit} "
        f"characters)\n{(state.captions[channel].text if channel in state.captions else '') or '(empty)'}"
        for item_id, (_, channel) in ids.items())
    reply: _RefineCaptionsReply = await blocks.ask(run, state.bundle, "refine_caption", {
        "context": blocks.writing_context(state),
        "platform_rules": blocks.platform_rules(state.bundle, list(channels)),  # type: ignore[arg-type]
        "instruction": instruction,
        "captions": listing,
    }, schema=_RefineCaptionsReply, temperature=0.7)
    by_id = {item.id.strip().lower(): item for item in reply.captions}
    if len(ids) == 1 and len(reply.captions) == 1:
        by_id.setdefault("c1", reply.captions[0])
    if any(item_id not in by_id or not by_id[item_id].text.strip() for item_id in ids):
        raise LLMInvalidOutput("The model returned no revised text.")
    changes = {channel: by_id[item_id] for item_id, (_, channel) in ids.items()}
    report.done("rewrite", f"{len(changes)} caption(s) rewritten")

    report.start("save")

    def save() -> int:
        with tenant_session(ctx) as session:
            post = session.get(Post, post_id)
            if post is None:
                raise NotFound("This post does not exist.")
            rows = {row.channel: row for row in
                    session.scalars(select(PostCaption).where(PostCaption.post_id == post_id))}
            notes = []
            for channel, change in changes.items():
                row = rows.get(channel)
                if row is None:
                    row = PostCaption(post_id=post_id, channel=channel)
                    session.add(row)
                text = change.text.strip()
                note = blocks.clip(change.change_note or instruction.splitlines()[0], 120)
                row.text = text
                row.score = score_of(change.score)
                row.review_notes = f"Revised: {note}"
                row.flags = limit_flags(channel, text)
                notes.append(note)
            if len(changes) == 1:
                label = channel_info(next(iter(changes))).label
                summary = f"Refined the {label} caption: {notes[0]}"
            else:
                summary = f"Refined {len(changes)} captions: {blocks.clip(instruction.splitlines()[0], 100)}"
            return record_revision(session, ctx, post_id, "refine", summary)

    number = await anyio.to_thread.run_sync(save)
    report.done("save")
    return RefineResult(post_id=post_id, revision=number)


async def _refine_asset(run: Run, post_id: str, request: RefineRequest) -> RefineResult:
    report, ctx = run.report, run.ctx
    state, rows = await anyio.to_thread.run_sync(_load, ctx, post_id)
    row = next((item for item in rows if item.id == request.asset_id), None)
    if row is None:
        raise NotFound("This visual does not exist.")
    video = row.kind == "video"
    report.declare(_steps("context", "design", "render", *(["motion"] if video else []), "preflight", "save"))
    current = _draft_of(state, row)
    instruction = _instruction(request)
    # the instruction is the newer direction: what the first request fixed about the visual no longer binds
    state.request.direction = state.request.direction.model_copy(
        update={"visual_type": None, "slide_count": None, "duration_s": None})
    if current is not None and state.plan is not None:
        state.plan.series_label = slides_of(current.spec)[0].series_label
    kind = row.kind
    shown = blocks.spec_json(current.spec) if current is not None else "(the stored design cannot be read)"

    report.start("context")
    await gather_context(run, state, query_extra=instruction)
    report.done("context", f"{len(state.facts)} fact(s)")

    report.start("design")
    reply: _RefineDesignReply = await blocks.ask(run, state.bundle, "refine_design", {
        "facts": blocks.known_facts(state), "visuals": blocks.visuals_block(state.bundle),
        "rules": blocks.design_rules(state), "copy": blocks.captions_copy(state), "kind": kind, "spec": shown,
        "instruction": instruction, "shape": blocks.spec_shape(kind),
    }, schema=_RefineDesignReply, temperature=0.6)
    draft = await design.settle(run, state, kind, row.option_index, reply.spec, reply.note)
    if draft.failed and draft.error is not None:
        raise AppError("design_failed", draft.error.message, draft.error.hint)
    draft.asset_id = row.id
    draft.mode = row.mode if row.mode in state.bundle.design.modes else state.mode
    report.done("design", blocks.clip(draft.note.replace("\n", " "), 160))

    await _visuals(run, state, [draft], with_model=True)
    if draft.failed and draft.error is not None:
        raise AppError(draft.error.code, draft.error.message, draft.error.hint)

    report.start("save")
    summary = f"Redesigned the visual: {blocks.clip(instruction.splitlines()[0], 100)}"
    number = await anyio.to_thread.run_sync(
        lambda: persist.save_asset(ctx, run.deps, post_id, state.request.brand_id, [draft],
                                   revision=("redesign", summary), brand_version_id=state.bundle.version_id))
    report.done("save")
    return RefineResult(post_id=post_id, revision=number)
