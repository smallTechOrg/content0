"""Calendar slots: generation from the cadence (P2-A) and the read every slice shares (complete in P2-0).

Owner: slice P2-A. ``slot_views`` is complete so the planning agent (P2-B) can read the open slots of a week;
``ensure_slots`` makes the cadence slots of a range (A65) and the rest is the CRUD behind
``api/routes/calendar.py``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from content0.calendar.cadence import brand_rules
from content0.calendar.common import brand_for_read, brand_for_write, check_range, current_time, theme_on
from content0.calendar.themes import brand_themes
from content0.clock import ensure_utc
from content0.contracts.base import ErrorInfo
from content0.contracts.calendar import CalendarSlot, SlotCreate, SlotList, SlotUpdate
from content0.contracts.production import Direction
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import Idea as IdeaRow
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.settings import local_instant, local_parts, local_today, tenant_zone

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

MAX_RANGE_DAYS = 62
VISIBLE_STATUSES = ("open", "proposed", "accepted", "produced", "skipped")   # "removed" is never shown (A65)


def ensure_slots(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date) -> int:
    """Materialise the slots the brand's active cadence rules give for ``start``..``end`` (dates in the
    tenant's zone, both included), idempotently: a slot that exists (also ``removed``) is not made again.
    Returns how many were added. Days before today (tenant zone) get no new slots (A72); an archived brand
    gets none. ``NotFound`` for a brand of another tenant."""
    if end < start:
        return 0
    try:
        return _ensure(ctx, brand_id, start, end)
    except IntegrityError:          # a concurrent reader made some of the same slots first: take theirs
        return _ensure(ctx, brand_id, start, end)


def _ensure(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date) -> int:
    zone = tenant_zone(ctx)
    start = max(start, local_today(ctx, current_time()))
    if end < start:
        with tenant_session(ctx) as session:
            brand_for_read(session, brand_id)
        return 0
    with tenant_session(ctx) as session:
        brand = brand_for_read(session, brand_id)
        if brand.archived_at is not None:
            return 0
        rules = brand_rules(session, brand_id, active_only=True)
        if not rules:
            return 0
        lower = local_instant(zone, start, "00:00")
        upper = local_instant(zone, end + dt.timedelta(days=1), "00:00")
        present = session.execute(
            select(SlotRow.cadence_rule_id, SlotRow.channel, SlotRow.starts_at, SlotRow.status).where(
                SlotRow.brand_id == brand_id, SlotRow.starts_at >= lower, SlotRow.starts_at < upper)).all()
        existing = {(rule_id, ensure_utc(starts_at)) for rule_id, _, starts_at, _ in present if rule_id}
        # a visible slot (also one added by hand) already fills this channel at this moment
        filled = {(channel, ensure_utc(starts_at)) for _, channel, starts_at, status in present
                  if status != "removed"}
        themes = brand_themes(session, brand_id, start, end)
        made: list[SlotRow] = []
        day = start
        while day <= end:
            for rule in rules:
                if rule.weekday != day.weekday():
                    continue
                instant = local_instant(zone, day, rule.time)
                if (rule.id, instant) in existing or (rule.channel, instant) in filled:
                    continue
                existing.add((rule.id, instant))
                filled.add((rule.channel, instant))
                made.append(SlotRow(brand_id=brand_id, starts_at=instant, channel=rule.channel, format=rule.format,
                                    pillar=rule.pillar, origin="cadence", cadence_rule_id=rule.id,
                                    theme_id=theme_on(themes, day), status="open", direction={}))
            day += dt.timedelta(days=1)
        session.add_all(made)
        session.flush()
        return len(made)


def slot_views(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date, *,
               statuses: Iterable[str] = VISIBLE_STATUSES) -> list[CalendarSlot]:
    """The brand's slots from ``start`` to ``end`` (tenant-zone dates, both included), earliest first, each
    with its post's status. Does not generate slots: call ``ensure_slots`` first."""
    zone = tenant_zone(ctx)
    lower = local_instant(zone, start, "00:00")
    upper = local_instant(zone, end + dt.timedelta(days=1), "00:00")
    wanted = list(statuses)
    with tenant_session(ctx) as session:
        rows = session.scalars(
            select(SlotRow).where(SlotRow.brand_id == brand_id, SlotRow.starts_at >= lower,
                                  SlotRow.starts_at < upper, SlotRow.status.in_(wanted))
            .order_by(SlotRow.starts_at, SlotRow.channel, SlotRow.id)
        ).all()
        post_ids = [row.post_id for row in rows if row.post_id]
        statuses_by_post = dict(session.execute(select(Post.id, Post.status).where(Post.id.in_(post_ids))).all()) \
            if post_ids else {}
        return [slot_view(row, zone, statuses_by_post.get(row.post_id or "")) for row in rows]


def slot_view(row: SlotRow, zone: ZoneInfo, post_status: str | None) -> CalendarSlot:
    day, time = local_parts(zone, row.starts_at)
    return CalendarSlot(
        id=row.id, brand_id=row.brand_id, starts_at=row.starts_at, local_date=day, local_time=time,
        channel=row.channel, format=row.format, pillar=row.pillar, origin=row.origin,  # type: ignore[arg-type]
        status=row.status, theme_id=row.theme_id, topic=row.topic,  # type: ignore[arg-type]
        direction=Direction.model_validate(row.direction or {}), idea_id=row.idea_id, post_id=row.post_id,
        post_status=post_status, batch_id=row.batch_id,  # type: ignore[arg-type]
        error=ErrorInfo.model_validate(row.error) if row.error else None,
    )


# --- the calendar routes ----------------------------------------------------------------------------------

def list_slots(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date) -> SlotList:
    """``GET /api/calendar/slots``: at most ``MAX_RANGE_DAYS`` days; reading materialises the cadence slots of
    the range (A65)."""
    check_range(start, end, max_days=MAX_RANGE_DAYS)
    ensure_slots(ctx, brand_id, start, end)
    items = slot_views(ctx, brand_id, start, end)
    return SlotList(items=items, total=len(items), timezone=tenant_zone(ctx).key)


def _slot_row(session: Session, slot_id: str) -> SlotRow:
    row = session.get(SlotRow, slot_id)
    if row is None or row.status == "removed":
        raise NotFound("This calendar slot does not exist.")
    return row


def _view(session: Session, zone: ZoneInfo, row: SlotRow) -> CalendarSlot:
    post_status = session.scalar(select(Post.status).where(Post.id == row.post_id)) if row.post_id else None
    return slot_view(row, zone, post_status)


def _idea_of(session: Session, brand_id: str, idea_id: str) -> IdeaRow:
    idea = session.get(IdeaRow, idea_id)
    if idea is None or idea.brand_id != brand_id:
        raise NotFound("This idea does not exist.")
    return idea


def _clean(value: str | None) -> str | None:
    return (value or "").strip() or None


def create_slot(ctx: TenantContext, body: SlotCreate) -> CalendarSlot:
    """A slot added by hand (origin ``manual``). A second visible slot on the same channel at the same moment
    is a ``Conflict`` (A72). With an idea, the idea's text is the topic unless one is given."""
    require_role(ctx, "admin")
    zone = tenant_zone(ctx)
    instant = local_instant(zone, body.date, body.time)
    with tenant_session(ctx) as session:
        brand_for_write(session, body.brand_id)
        taken = session.scalar(select(SlotRow.id).where(
            SlotRow.brand_id == body.brand_id, SlotRow.channel == body.channel, SlotRow.starts_at == instant,
            SlotRow.status != "removed").limit(1))
        if taken is not None:
            raise Conflict(message="This brand already has a slot on this channel at this time.",
                           hint="Pick another time, or put the topic on the existing slot.")
        idea = _idea_of(session, body.brand_id, body.idea_id) if body.idea_id else None
        fmt = body.format
        if idea is not None and "format" not in body.model_fields_set and idea.format:
            fmt = idea.format
        local_date = local_parts(zone, instant)[0]
        row = SlotRow(brand_id=body.brand_id, starts_at=instant, channel=body.channel, format=fmt,
                      pillar=_clean(body.pillar) or (idea.pillar if idea else None), origin="manual",
                      cadence_rule_id=None, status="open", direction={},
                      topic=_clean(body.topic) or (idea.text if idea else None), idea_id=idea.id if idea else None,
                      theme_id=theme_on(brand_themes(session, body.brand_id, local_date, local_date), local_date))
        session.add(row)
        session.flush()
        return _view(session, zone, row)


def update_slot(ctx: TenantContext, slot_id: str, body: SlotUpdate) -> CalendarSlot:
    """Hand edits of a slot. ``Conflict`` once the slot has a post. Putting an idea on it makes the idea's
    text the topic unless a topic is given; linking a post moves the slot to ``produced`` (A72)."""
    require_role(ctx, "admin")
    zone = tenant_zone(ctx)
    given = body.model_fields_set
    with tenant_session(ctx) as session:
        row = _slot_row(session, slot_id)
        brand_for_write(session, row.brand_id)
        if row.post_id:
            raise Conflict(message="This slot already has its post; change the post instead.")
        if "format" in given and body.format is not None:
            row.format = body.format
        if "pillar" in given:
            row.pillar = _clean(body.pillar)
        if "idea_id" in given:
            if body.idea_id:
                idea = _idea_of(session, row.brand_id, body.idea_id)
                row.idea_id = idea.id
                if "topic" not in given:
                    row.topic = idea.text
                if "pillar" not in given and not row.pillar:
                    row.pillar = idea.pillar
            else:
                row.idea_id = None
        if "topic" in given:
            row.topic = _clean(body.topic)
        if "direction" in given:
            row.direction = body.direction.model_dump(mode="json", exclude_none=True) if body.direction else {}
        if "post_id" in given and body.post_id:
            post = session.get(Post, body.post_id)
            if post is None or post.brand_id != row.brand_id:
                raise NotFound("This post does not exist.")
            other = session.scalar(select(SlotRow.id).where(SlotRow.post_id == post.id, SlotRow.id != row.id,
                                                            SlotRow.status != "removed").limit(1))
            if other is not None:
                raise Conflict(message="This post already fills another slot.")
            row.post_id = post.id
            row.status = "produced"
            row.error = None
        session.flush()
        return _view(session, zone, row)


def delete_slot(ctx: TenantContext, slot_id: str) -> None:
    """Remove a slot by hand: a cadence slot becomes ``removed`` (never made again), a manual slot is deleted
    (A65). ``Conflict`` when the slot has a post."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        row = _slot_row(session, slot_id)
        brand_for_write(session, row.brand_id)
        if row.post_id:
            raise Conflict(message="This slot has a post and cannot be removed.",
                           hint="Archive the post first, or keep the slot.")
        if row.origin == "cadence" and row.cadence_rule_id:
            row.status = "removed"
        else:
            session.delete(row)
