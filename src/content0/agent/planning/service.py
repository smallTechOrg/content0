"""Weekly batches: propose, read, curate, produce (api.md › Weekly batches). Slice P2-B.

A batch holds one item per open slot of its week. The ``weekly_batch`` job (``jobs.py``) writes the proposal;
the content head curates each item; ``produce_batch`` makes every accepted item a ``draft`` linked to its slot
(and idea) through ONE ``produce_post`` job (``posts.service.create_linked_posts``). The state of a produced
item is read from its post: a post with a saved revision is ``produced``; a post whose run ended without one is
``failed`` and shows the reason, and producing the item again is the retry (A77).
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import func, select

from content0.agent.planning.collect import HAND_NOTE
from content0.brands import service as brand_service
from content0.calendar.common import brand_for_read, brand_for_write, current_time
from content0.clock import ensure_utc, utc_now
from content0.contracts.api import PostCreate, PostOrigin
from content0.contracts.base import ErrorInfo
from content0.contracts.planning import (
    BatchProduce,
    BatchProduced,
    BatchSummary,
    CoverageMatrix,
    CurateAction,
    TopicCandidate,
    WeeklyBatch,
    WeeklyBatchItem,
    WeeklyBatchSummary,
)
from content0.contracts.production import Direction
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import Idea, Job, Post
from content0.db.models import WeeklyBatch as BatchRow
from content0.db.models import WeeklyBatchItem as ItemRow
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.jobs import runner
from content0.llm.client import LLMNotConfigured
from content0.posts import service as post_service
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.settings import coming_week

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

ITEM_STATES = ("open", "curating", "producing", "produced", "failed", "skipped")
LOCKED_STATES = ("producing", "produced")
CLAIM_TIMEOUT = dt.timedelta(minutes=10)
NOTHING_SAVED = ErrorInfo(code="production_failed", message="The post could not be produced.",
                          hint="Produce this slot again, or change its topic first.")


# --- start ----------------------------------------------------------------------------------------------------

def _require_llm() -> None:
    if not get_deps().settings.llm_configured:
        raise LLMNotConfigured()


def _reset_items(session: Session, batch: BatchRow) -> None:
    """Forget an earlier proposal of a reused batch: its slots return to ``open`` (a slot whose topic was set
    by hand keeps it)."""
    for item in list(batch.items):
        slot = session.get(SlotRow, item.slot_id)
        if slot is not None and slot.post_id is None and slot.status != "removed":
            if slot.batch_id == batch.id:
                slot.topic, slot.idea_id, slot.direction, slot.batch_id = None, None, {}, None
            slot.status, slot.error = "open", None
        session.delete(item)
    session.flush()


def start_weekly_batch(ctx: TenantContext, brand_id: str, week_start: dt.date | None = None, *,
                       scheduled: bool = False) -> tuple[str, str]:
    """(batch_id, job_id): create or reuse the brand's batch of that week (the coming week when None) and
    submit ``weekly_batch``. ``scheduled`` is True when the weekly tick calls it (actor ``system``)."""
    if not scheduled:
        require_role(ctx, "admin")
    if week_start is None:
        week_start = coming_week(ctx, current_time())
    if week_start.weekday() != 0:
        raise ValidationFailed("week_start: a week starts on a Monday.",
                               details={"issues": [{"path": "week_start", "message": "Pick a Monday."}]})
    with tenant_session(ctx) as session:
        brand_for_write(session, brand_id)
    brand_service.load_bundle(ctx, brand_id)          # 409 brand_not_ready
    _require_llm()
    with tenant_session(ctx) as session:
        batch = session.scalar(select(BatchRow).where(BatchRow.brand_id == brand_id,
                                                      BatchRow.week_start == week_start))
        if batch is not None:
            running = runner.active_job_id(ctx, "weekly_batch", batch.id, session)
            if batch.status == "proposing" and running:
                return batch.id, running                 # the proposal is being made: wait for it
            _sync(session, ctx, batch)
            if batch.status == "producing" or any(item.post_id for item in batch.items):
                raise Conflict(message="This week's batch is already being produced.",
                               hint="Curate and produce the remaining slots from the batch.")
            _reset_items(session, batch)
        else:
            batch = BatchRow(brand_id=brand_id, week_start=week_start, created_by=ctx.actor.sub)
            session.add(batch)
            session.flush()
        batch.status, batch.summary, batch.coverage, batch.produce_job_id = "proposing", None, None, None
        job_id = runner.enqueue(session, ctx, "weekly_batch", {"batch_id": batch.id},
                                subject=("weekly_batch", batch.id))
        batch.job_id = job_id
        batch_id = batch.id
    runner.dispatch(job_id)
    return batch_id, job_id


# --- read -----------------------------------------------------------------------------------------------------

def _candidate(value: Any) -> TopicCandidate | None:
    if not value:
        return None
    try:
        return TopicCandidate.model_validate(value)
    except ValidationError:
        return None


def _direction(value: Any) -> Direction:
    try:
        return Direction.model_validate(value or {})
    except ValidationError:
        return Direction()


def _batch_row(session: Session, batch_id: str) -> BatchRow:
    batch = session.get(BatchRow, batch_id)
    if batch is None:
        raise NotFound("This weekly batch does not exist.")
    return batch


def _ordered(session: Session, batch: BatchRow) -> list[tuple[ItemRow, SlotRow]]:
    rows = session.execute(select(ItemRow, SlotRow).join(SlotRow, SlotRow.id == ItemRow.slot_id)
                           .where(ItemRow.batch_id == batch.id)
                           .order_by(SlotRow.starts_at, SlotRow.channel, ItemRow.id)).all()
    return [(item, slot) for item, slot in rows]


def _post_statuses(session: Session, post_ids: list[str]) -> dict[str, str]:
    if not post_ids:
        return {}
    return dict(session.execute(select(Post.id, Post.status).where(Post.id.in_(post_ids))).all())  # type: ignore[arg-type]


def item_view(item: ItemRow, slot: SlotRow, post_status: str | None) -> WeeklyBatchItem:
    return WeeklyBatchItem(
        id=item.id, slot_id=slot.id, starts_at=slot.starts_at, channel=slot.channel,  # type: ignore[arg-type]
        slot_format=slot.format, candidate=_candidate(item.candidate),  # type: ignore[arg-type]
        alternative=_candidate(item.alternative), decision=item.decision, choice=item.choice,  # type: ignore[arg-type]
        topic=item.topic, pillar=item.pillar, format=item.format, idea_id=item.idea_id,  # type: ignore[arg-type]
        direction=_direction(item.direction), state=item.state, post_id=item.post_id,  # type: ignore[arg-type]
        post_status=post_status, error=ErrorInfo.model_validate(item.error) if item.error else None,  # type: ignore[arg-type]
        note=item.note)


def _counts(items: list[ItemRow]) -> dict[str, int]:
    counts = dict.fromkeys(ITEM_STATES, 0)
    for item in items:
        counts[item.state] = counts.get(item.state, 0) + 1
    return counts


def _summary_view(batch: BatchRow, items: list[ItemRow]) -> WeeklyBatchSummary:
    return WeeklyBatchSummary(
        id=batch.id, brand_id=batch.brand_id, week_start=batch.week_start,
        week_end=batch.week_start + dt.timedelta(days=6), status=batch.status,  # type: ignore[arg-type]
        job_id=batch.job_id, produce_job_id=batch.produce_job_id, counts=_counts(items),
        created_at=batch.created_at, updated_at=batch.updated_at)


def _batch_view(session: Session, batch: BatchRow) -> WeeklyBatch:
    pairs = _ordered(session, batch)
    statuses = _post_statuses(session, [item.post_id for item, _ in pairs if item.post_id])
    summary = _summary_view(batch, [item for item, _ in pairs])
    return WeeklyBatch(
        **summary.model_dump(),
        summary=BatchSummary.model_validate(batch.summary) if batch.summary else None,
        coverage=CoverageMatrix.model_validate(batch.coverage) if batch.coverage else None,
        items=[item_view(item, slot, statuses.get(item.post_id or "")) for item, slot in pairs])


def get_batch(ctx: TenantContext, batch_id: str) -> WeeklyBatch:
    with tenant_session(ctx) as session:
        batch = _batch_row(session, batch_id)
        _sync(session, ctx, batch)
        return _batch_view(session, batch)


def list_batches(ctx: TenantContext, brand_id: str, *, limit: int = 20,
                 offset: int = 0) -> tuple[list[WeeklyBatchSummary], int]:
    """The brand's batches, newest week first."""
    with tenant_session(ctx) as session:
        brand_for_read(session, brand_id)
        total = session.scalar(select(func.count(BatchRow.id)).where(BatchRow.brand_id == brand_id)) or 0
        rows = list(session.scalars(select(BatchRow).where(BatchRow.brand_id == brand_id)
                                    .order_by(BatchRow.week_start.desc(), BatchRow.id).limit(limit).offset(offset)))
        views = []
        for batch in rows:
            _sync(session, ctx, batch)
            views.append(_summary_view(batch, list(batch.items)))
        return views, total


# --- production state -------------------------------------------------------------------------------------------

def _job_errors(job: Job | None) -> dict[str, ErrorInfo]:
    """post id -> the reason it failed, from a finished ``produce_post`` job."""
    if job is None:
        return {}
    found: dict[str, ErrorInfo] = {}
    for entry in (job.result or {}).get("failed", []) or []:
        if isinstance(entry, dict) and entry.get("post_id"):
            found[str(entry["post_id"])] = ErrorInfo(code=str(entry.get("code") or "production_failed"),
                                                     message=str(entry.get("message") or NOTHING_SAVED.message),
                                                     hint=NOTHING_SAVED.hint)
    if job.status in ("failed", "cancelled"):
        error = job.error or {}
        shared = ErrorInfo(code=str(error.get("code") or "production_failed"),
                           message=str(error.get("message") or NOTHING_SAVED.message), hint=NOTHING_SAVED.hint)
        for post_id in (job.input or {}).get("post_ids", []) or []:
            found.setdefault(str(post_id), shared)
    return found


def _claim_stale(item: ItemRow) -> bool:
    """A claim (``producing`` without a post) older than ``CLAIM_TIMEOUT`` was abandoned by a crashed request."""
    return ensure_utc(item.updated_at) < utc_now() - CLAIM_TIMEOUT


def _sync(session: Session, ctx: TenantContext, batch: BatchRow) -> None:
    """Bring producing items up to date with their posts, and the batch with its items."""
    producing = [item for item in batch.items if item.state == "producing"]
    if producing:
        job = session.get(Job, batch.produce_job_id) if batch.produce_job_id else None
        errors = _job_errors(job)
        for item in producing:
            if not item.post_id and not _claim_stale(item):
                continue                        # claimed by ``produce_batch``; its post is being created
            post = session.get(Post, item.post_id) if item.post_id else None
            slot = session.get(SlotRow, item.slot_id)
            if post is not None and post_service.is_working(session, ctx, post.id):
                continue
            if post is not None and post.revision > 0:
                item.state, item.error = "produced", None
                if slot is not None:
                    slot.error = None
                continue
            error = errors.get(item.post_id or "") or (
                NOTHING_SAVED if not item.post_id else
                ErrorInfo(code="not_found", message="The post of this slot was deleted.",
                          hint="Produce this slot again.") if post is None else NOTHING_SAVED)
            item.state, item.error = "failed", error.model_dump(mode="json", exclude_none=True)
            if slot is not None:
                slot.error = item.error
    if batch.status == "producing" and not any(item.state == "producing" for item in batch.items):
        batch.status = "produced"
    session.flush()


# --- curation -------------------------------------------------------------------------------------------------

def _take(item: ItemRow, candidate: TopicCandidate, slot: SlotRow) -> None:
    item.topic = candidate.topic
    item.pillar = candidate.pillar or slot.pillar
    item.idea_id = candidate.origin.id if candidate.origin.kind == "idea" else None
    item.format = format_for(slot.format, candidate.format)


def format_for(slot_format: str, suggested: str | None) -> str:
    """The format to produce: the slot's when fixed; else the suggestion when it is an image or a carousel,
    else ``auto`` (video is made only when the slot or the person asks for it, A75)."""
    if slot_format in ("image", "carousel", "video"):
        return slot_format
    return suggested if suggested in ("image", "carousel") else "auto"


def _mirror(item: ItemRow, slot: SlotRow) -> None:
    """The calendar shows the curation: proposed, accepted (with the topic), skipped."""
    if slot.post_id:
        return
    if item.decision == "skipped":
        slot.status = "skipped"
        return
    if is_hand(item):                       # the slot keeps the topic set on the calendar
        slot.status = "accepted" if item.decision == "accepted" else "open"
        return
    if item.decision == "accepted":
        slot.status = "accepted"
        slot.topic, slot.idea_id = item.topic, item.idea_id
        slot.direction = dict(item.direction or {})
    else:
        slot.status = "proposed" if item.candidate else "open"
        slot.topic, slot.idea_id, slot.direction = None, None, {}
    slot.batch_id = item.batch_id


def is_hand(item: ItemRow) -> bool:
    """An item made from a slot whose topic was set by hand on the calendar (A73)."""
    return item.note == HAND_NOTE and item.candidate is None


def _direction_dump(direction: Direction | None) -> dict[str, Any]:
    return direction.model_dump(mode="json", exclude_none=True) if direction else {}


def curate(ctx: TenantContext, batch_id: str, item_id: str, action: CurateAction) -> WeeklyBatchItem:
    """One curation step on one item (api.md › Weekly batches). ``Conflict`` once the item is producing or
    produced; ``NotFound`` for an idea of another brand."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        batch = _batch_row(session, batch_id)
        brand_for_write(session, batch.brand_id)
        _sync(session, ctx, batch)
        item = session.get(ItemRow, item_id)
        if item is None or item.batch_id != batch.id:
            raise NotFound("This batch item does not exist.")
        slot = session.get(SlotRow, item.slot_id)
        if slot is None:
            raise NotFound("The slot of this item no longer exists.")
        if item.state in LOCKED_STATES:
            raise Conflict(message="This slot is already being produced or has its post.",
                           hint="Change the post itself from the library.")
        if batch.status == "proposing":
            raise Conflict(message="The proposal is still being made.", hint="Wait for it to finish.")
        candidate, alternative = _candidate(item.candidate), _candidate(item.alternative)
        kind = action.action
        if kind == "accept":
            if item.choice is None or not item.topic:
                if candidate is None:
                    raise Conflict(message="This slot has no proposed topic to accept.",
                                   hint="Pick a backlog idea or write a topic for it.")
                _take(item, candidate, slot)
                item.choice = "candidate"
            item.decision = "accepted"
        elif kind == "alternative":
            if alternative is None:
                raise Conflict(message="This slot has no alternative.", hint="Pick a backlog idea or write a topic.")
            _take(item, alternative, slot)
            item.choice, item.decision = "alternative", "accepted"
        elif kind == "idea":
            idea = session.get(Idea, action.idea_id)
            if idea is None or idea.brand_id != batch.brand_id:
                raise NotFound("This idea does not exist.")
            if idea.status in ("used", "dismissed"):
                raise Conflict(message=f"This idea is {idea.status} and cannot be put on a slot.",
                               hint="Pick an idea that is new or shortlisted.")
            item.topic, item.idea_id, item.choice, item.decision = idea.text, idea.id, "idea", "accepted"
            item.pillar = idea.pillar or slot.pillar
            item.format = format_for(slot.format, idea.format)
        elif kind == "rewrite":
            item.topic = (action.topic or "").strip()
            item.choice, item.decision = "custom", "accepted"
            if item.pillar is None:
                item.pillar = slot.pillar
        elif kind == "skip":
            item.decision = "skipped"
        elif kind == "reset":
            item.decision, item.choice, item.direction, item.error = "pending", None, {}, None
            item.topic = item.pillar = item.idea_id = None
            item.format = slot.format
            if is_hand(item):
                item.topic, item.idea_id, item.pillar = slot.topic, slot.idea_id, slot.pillar
                item.direction = dict(slot.direction or {})
                item.choice, item.decision = "custom", "accepted"
            elif candidate is not None:
                _take(item, candidate, slot)
        if action.direction is not None and kind in ("direct", "accept", "rewrite", "alternative", "idea"):
            item.direction = _direction_dump(action.direction)
        if action.format is not None and kind != "reset":
            item.format = action.format
        if item.decision == "skipped":
            item.state = "skipped"
        elif item.state != "failed" or kind == "reset":
            item.state = "curating" if (item.topic or candidate) else "open"
        _mirror(item, slot)
        session.flush()
        statuses = _post_statuses(session, [item.post_id] if item.post_id else [])
        return item_view(item, slot, statuses.get(item.post_id or ""))


# --- produce --------------------------------------------------------------------------------------------------

def _clear_failed_post(session: Session, ctx: TenantContext, item: ItemRow, slot: SlotRow) -> str | None:
    """Before a retry: the post of a failed item holds nothing (a failed post keeps what it had, and a new one
    had nothing). It is removed so the retry's post takes the slot. Returns its id."""
    if not item.post_id:
        return None
    post = session.get(Post, item.post_id)
    stale = item.post_id
    if post is not None:
        if post.revision > 0 or post_service.is_working(session, ctx, post.id):
            raise Conflict(message="This slot's post has content now.", hint="Open the post to change it.")
        session.delete(post)
    if slot.post_id == stale:
        slot.post_id = None
    item.post_id, item.error, slot.error = None, None, None
    slot.status = "accepted"
    return stale


def _release_claim(ctx: TenantContext, batch_id: str, previous: dict[str, tuple[str, Any]],
                   previous_status: str) -> None:
    """Creating the posts failed: the claimed items go back to the state they had, the batch to its status."""
    with tenant_session(ctx) as session:
        batch = session.get(BatchRow, batch_id)
        for item_id, (state, error) in previous.items():
            item = session.get(ItemRow, item_id)
            if item is not None and item.state == "producing" and not item.post_id:
                item.state, item.error = state, error
        if batch is not None and batch.status == "producing" and not any(
                item.state == "producing" for item in batch.items):
            batch.status = previous_status


def produce_batch(ctx: TenantContext, batch_id: str, body: BatchProduce) -> BatchProduced:
    """Every accepted item not produced yet (or those named) becomes a ``draft`` linked to its slot and idea,
    all in ONE ``produce_post`` job with the batch as subject. A failed item is retried the same way."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        batch = _batch_row(session, batch_id)
        brand_id = batch.brand_id
        brand_for_write(session, brand_id)
        _sync(session, ctx, batch)
        if batch.status == "proposing":
            raise Conflict(message="The proposal is still being made.", hint="Wait for it to finish.")
        wanted = set(body.item_ids) if body.item_ids is not None else None
        known = {item.id for item in batch.items}
        if wanted is not None and not wanted <= known:
            raise NotFound("This batch item does not exist.")
        ready = [item for item in batch.items if item.decision == "accepted" and item.state in ("curating", "failed")
                 and item.topic and (wanted is None or item.id in wanted)]
        if not ready:
            raise Conflict(message="No slot of this batch is accepted and waiting to be produced.",
                           hint="Accept at least one slot first.")
    _require_llm()
    ready_ids = [item.id for item in ready]
    with tenant_session(ctx) as session:
        # The claim (review fix 2): re-read the items under a row lock, keep the ones still waiting, mark them
        # and the batch ``producing`` and commit, so a concurrent call finds nothing left to produce (409).
        batch = session.scalar(select(BatchRow).where(BatchRow.id == batch_id).with_for_update())
        if batch is None:
            raise NotFound("This weekly batch does not exist.")
        rows = session.scalars(select(ItemRow).where(ItemRow.id.in_(ready_ids)).with_for_update()).all()
        by_id = {row.id: row for row in rows}
        items = [by_id[item_id] for item_id in ready_ids if item_id in by_id
                 and by_id[item_id].decision == "accepted" and by_id[item_id].state in ("curating", "failed")]
        if not items:
            raise Conflict(message="This batch is already being produced.", hint="Wait for it to finish.")
        previous_status = batch.status
        previous = {item.id: (item.state, item.error) for item in items}
        new_posts: list[post_service.NewPost] = []
        for item in items:
            slot = session.get(SlotRow, item.slot_id)
            if slot is None:
                raise NotFound("The slot of this item no longer exists.")
            if item.state == "failed":
                _clear_failed_post(session, ctx, item, slot)
            fmt = item.format if item.format in ("auto", "image", "carousel", "video") else "auto"
            direction = _direction(item.direction)
            new_posts.append(post_service.NewPost(
                body=PostCreate(brand_id=brand_id, topic=item.topic or "", channels=[slot.channel],  # type: ignore[list-item]
                                format=fmt, direction=direction),  # type: ignore[arg-type]
                origin=PostOrigin(slot_id=slot.id, idea_id=item.idea_id), pillar=item.pillar))
            item.state, item.post_id = "producing", None
        batch.status = "producing"
    order = [item.id for item in items]
    try:
        post_ids, job_id = post_service.create_linked_posts(ctx, new_posts, subject=("weekly_batch", batch_id))
    except BaseException:
        _release_claim(ctx, batch_id, previous, previous_status)
        raise
    with tenant_session(ctx) as session:
        batch = _batch_row(session, batch_id)
        for item_id, post_id in zip(order, post_ids, strict=True):
            item = session.get(ItemRow, item_id)
            if item is None:
                continue
            item.post_id, item.state, item.error = post_id, "producing", None
        batch.produce_job_id = job_id
        batch.status = "producing"
        session.flush()
        _sync(session, ctx, batch)
    return BatchProduced(job_id=job_id, post_ids=post_ids)

