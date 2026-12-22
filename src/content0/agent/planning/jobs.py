"""Job handler of ``weekly_batch`` (slice P2-B): collect, coverage, candidates, rank, assign.

The model is asked only for topic candidates; coverage, ranking and assignment are code. A slot whose
candidates could not be had stays open and says why; the rest of the proposal stands. The content head is
notified (``batch_proposed``) once the proposal is saved.
"""

from __future__ import annotations

import datetime as dt

import anyio
from sqlalchemy import select

from content0.agent.planning import candidates as candidates_step
from content0.agent.planning import collect as collect_step
from content0.agent.planning import rank as rank_step
from content0.agent.planning.collect import HAND_NOTE, PlanningInputs
from content0.agent.planning.service import format_for
from content0.calendar.common import current_time
from content0.contracts.jobs import StepDef
from content0.contracts.planning import BatchSummary, CoverageMatrix
from content0.db.models import Brand
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import WeeklyBatch as BatchRow
from content0.db.models import WeeklyBatchItem as ItemRow
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import NotFound, ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.logging import get_logger
from content0.properties import coverage as coverage_module
from content0.review import notify as review_notify
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

STEPS = [
    ("collect", "Collect", "Open slots, themes, the backlog, recent posts, property items and learned notes"),
    ("coverage", "Coverage", "Posts per pillar, channel and format over 30 and 90 days against the plan"),
    ("candidates", "Candidates", "Two topic candidates per open slot, four slots per call"),
    ("rank", "Rank", "Pinned ideas, gaps, priority, freshness and distance from recent posts"),
    ("assign", "Assign", "The best candidate per slot and its runner-up"),
]
ACTIVITY_DAYS = 14
ACTIVITY_LIMIT = 20
ACTIVITY_NOT_CONNECTED = "Company activity was not connected."


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


async def _activity(ctx: TenantContext, inputs: PlanningInputs, now: dt.datetime) -> None:
    """Company activity from the ``ActivityProvider``; a provider that is not connected contributes nothing
    and is named in the summary."""
    provider = get_deps().providers.activity
    try:
        state = provider.state(ctx)
        if state.state != "connected":
            inputs.not_connected.append(ACTIVITY_NOT_CONNECTED)
            return
        items = await provider.recent(ctx, now - dt.timedelta(days=ACTIVITY_DAYS), ACTIVITY_LIMIT)
    except Exception as exc:  # a provider never stops the proposal
        log.warning("activity_unavailable", error=type(exc).__name__)
        inputs.not_connected.append("Company activity could not be read.")
        return
    inputs.activity = [{"id": f"A{number}", "source_id": item.id, "title": item.title, "text": item.text}
                       for number, item in enumerate(items, start=1)]


def _slot_infos(inputs: PlanningInputs, found: candidates_step.Found) -> list[rank_step.SlotInfo]:
    return [rank_step.SlotInfo(key=slot.key, slot_id=slot.slot_id, channel=slot.channel, format=slot.format,
                               pillar=slot.pillar, theme_pillar=slot.theme.pillar if slot.theme else None,
                               asked=slot.asked, answered=bool(found.candidates.get(slot.key)), order=index)
            for index, slot in enumerate(inputs.slots)]


def _summary(inputs: PlanningInputs, plan: dict[str, rank_step.Assignment], found: candidates_step.Found,
             pinned: int) -> BatchSummary:
    hand = sum(1 for slot in inputs.slots if not slot.asked)
    proposed = sum(1 for assignment in plan.values() if assignment.chosen is not None) + hand
    unfilled = len(inputs.slots) - proposed
    sources = []
    used_kinds = {assignment.chosen.candidate.origin.kind for assignment in plan.values() if assignment.chosen}
    for label, present in (("ideas", bool(inputs.ideas)), ("property items", bool(inputs.items)),
                           ("company activity", bool(inputs.activity)), ("strategy", inputs.profile is not None),
                           ("recent posts", bool(inputs.posts)), ("learned notes", bool(inputs.notes)),
                           ("already said", bool(inputs.already_said))):
        if present:
            sources.append(label)
    notes: list[str] = []
    if not inputs.slots:
        notes.append("This week has no open slot. Set a cadence or add slots on the calendar.")
    if unfilled:
        notes.append(f"{_plural(unfilled, 'slot')} could not be filled and stay open.")
    if hand:
        notes.append(f"{_plural(hand, 'slot')} already had a topic set on the calendar.")
    if not inputs.ideas:
        notes.append("The backlog has no open idea.")
    themes = sorted({slot.theme.name for slot in inputs.slots if slot.theme})
    if themes:
        notes.append("Themes in effect: " + ", ".join(themes) + ".")
    if found.calls:
        notes.append(f"Topic candidates came from {_plural(found.calls, 'model call')}.")
    kinds = ", ".join(sorted(used_kinds)) if used_kinds else "none"
    notes.append(f"Proposed topics come from: {kinds}.")
    return BatchSummary(open_slots=len(inputs.slots), proposed=proposed, unfilled=unfilled, pinned_ideas=pinned,
                        sources_used=sources, not_connected=list(dict.fromkeys(inputs.not_connected)), notes=notes)


def _save(ctx: TenantContext, inputs: PlanningInputs, matrix: CoverageMatrix | None,
          plan: dict[str, rank_step.Assignment], found: candidates_step.Found) -> BatchSummary:
    """Write the items, mark the slots ``proposed``, store summary and coverage, notify the admins."""
    infos = {info.key: info for info in _slot_infos(inputs, found)}
    pinned_ids = {idea.id for idea in inputs.ideas if idea.pinned}
    in_batch = {assignment.chosen.candidate.idea_id for assignment in plan.values()
                if assignment.chosen and assignment.chosen.candidate.idea_id}
    in_batch |= {slot.hand_idea_id for slot in inputs.slots if slot.hand_idea_id}
    summary = _summary(inputs, plan, found, len(pinned_ids & in_batch))
    with tenant_session(ctx) as session:
        batch = session.get(BatchRow, inputs.batch_id)
        if batch is None:
            raise NotFound("This weekly batch does not exist.")
        for item in list(batch.items):
            session.delete(item)
        session.flush()
        for slot in inputs.slots:
            row = session.get(SlotRow, slot.slot_id)
            if row is None or row.post_id or row.status == "removed":
                continue
            item = ItemRow(batch_id=batch.id, slot_id=row.id, decision="pending", format=row.format, direction={},
                           state="open")
            if not slot.asked:
                item.topic, item.idea_id, item.pillar = slot.hand_topic, slot.hand_idea_id, row.pillar
                item.direction = dict(slot.hand_direction)
                item.choice, item.decision, item.state, item.note = "custom", "accepted", "curating", HAND_NOTE
                row.status = "accepted"
            else:
                assignment = plan.get(slot.key) or rank_step.Assignment()
                info = infos[slot.key]
                if assignment.chosen is not None:
                    chosen = assignment.chosen.view(info)
                    item.candidate = chosen.model_dump(mode="json")
                    item.topic, item.pillar = chosen.topic, chosen.pillar or row.pillar
                    item.idea_id = chosen.origin.id if chosen.origin.kind == "idea" else None
                    item.format = format_for(row.format, chosen.format)
                    item.state = "curating"
                    if assignment.alternative is not None:
                        item.alternative = assignment.alternative.view(info).model_dump(mode="json")
                    row.status = "proposed"
                else:
                    item.note = found.failures.get(slot.key) or (
                        "No candidate: every topic proposed for this slot repeated another one this week."
                        if found.candidates.get(slot.key) else "No candidate could be found for this slot.")
                    row.status = "open"
                row.batch_id, row.topic, row.idea_id, row.direction, row.error = batch.id, None, None, {}, None
            session.add(item)
        batch.status = "proposed"
        batch.summary = summary.model_dump(mode="json")
        batch.coverage = matrix.model_dump(mode="json") if matrix is not None else None
        session.flush()
        brand_name = session.scalar(select(Brand.name).where(Brand.id == inputs.brand_id)) or "the brand"
        review_notify.notify(
            session, ctx, kind="batch_proposed", subject_type="weekly_batch", subject_id=batch.id,
            title=f"Next week's posts for {brand_name} are proposed",
            body=(f"{summary.proposed} of {summary.open_slots} slots of the week of {inputs.week_start.isoformat()} "
                  "have a topic. Curate them before anything is produced."))
    return summary


def _mark_failed(ctx: TenantContext, batch_id: str) -> None:
    with tenant_session(ctx) as session:
        batch = session.get(BatchRow, batch_id)
        if batch is not None and batch.status == "proposing":
            batch.status = "failed"


async def handle_weekly_batch(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"batch_id": str}`` -> ``{"batch_id": str, "proposed": int, "unfilled": int}``.
    Steps: collect, coverage, candidates, rank, assign (agent.md › Weekly planning)."""
    batch_id = input.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id:
        raise ValidationFailed("The job names no weekly batch.")
    report.declare([StepDef(key=key, label=label, hint=hint) for key, label, hint in STEPS])
    deps = get_deps()
    now = current_time()
    try:
        report.start("collect")
        inputs = await anyio.to_thread.run_sync(collect_step.collect, ctx, batch_id, now)
        await _activity(ctx, inputs, now)
        report.done("collect", ", ".join([_plural(len(inputs.slots), "open slot"), _plural(len(inputs.ideas), "idea"),
                                          _plural(len(inputs.items), "property item"),
                                          _plural(len(inputs.posts), "recent post")]))

        report.start("coverage")
        matrix = await anyio.to_thread.run_sync(coverage_module.compute_coverage, ctx, inputs.brand_id, inputs.today)
        report.done("coverage", f"{_plural(len(matrix.gaps), 'gap')}")

        report.start("candidates")
        found = candidates_step.Found()
        if any(slot.asked for slot in inputs.slots):
            found = await candidates_step.propose(
                deps.llm, inputs, matrix, tenant=ctx.tenant, job_id=report.job_id or None, usage=report.usage,
                parallel=max(1, int(deps.settings.llm_parallel)))
            answered = sum(1 for slot in inputs.slots if found.candidates.get(slot.key))
            report.done("candidates", f"{answered} of {sum(1 for slot in inputs.slots if slot.asked)} slots answered")
        else:
            report.skip("candidates", "No open slot to propose for")

        report.start("rank")
        pool = [candidate for slot in inputs.slots for candidate in found.candidates.get(slot.key, [])]
        proposed_ideas = {candidate.idea_id for candidate in pool if candidate.idea_id}
        pool += candidates_step.pinned_candidates(inputs, proposed_ideas)
        report.done("rank", f"{_plural(len(pool), 'candidate')}")

        report.start("assign")
        from content0.performance.service import planning_weights

        performed = await anyio.to_thread.run_sync(planning_weights, ctx, inputs.brand_id)
        plan = rank_step.assign(
            _slot_infos(inputs, found), pool, matrix=matrix, recent_topics=inputs.recent_topics(),
            taken_topics=[slot.hand_topic for slot in inputs.slots if slot.hand_topic],
            taken_ideas=[slot.hand_idea_id for slot in inputs.slots if slot.hand_idea_id], performed=performed)
        summary = await anyio.to_thread.run_sync(_save, ctx, inputs, matrix, plan, found)
        report.done("assign", f"{summary.proposed} of {summary.open_slots} slots proposed")
    except BaseException:
        await anyio.to_thread.run_sync(_mark_failed, ctx, batch_id)
        raise
    return {"batch_id": batch_id, "proposed": summary.proposed, "unfilled": summary.unfilled}
