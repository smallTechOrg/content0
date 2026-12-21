"""Calendar slots: generation from the cadence (P2-A) and the read every slice shares (complete in P2-0).

Owner: slice P2-A. ``slot_views`` is complete so the planning agent (P2-B) can read the open slots of a week
before P2-A lands; P2-A fills in ``ensure_slots`` and adds the CRUD behind ``api/routes/calendar.py``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select

from content0.contracts.base import ErrorInfo
from content0.contracts.calendar import CalendarSlot
from content0.contracts.production import Direction
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_instant, local_parts, tenant_zone

MAX_RANGE_DAYS = 62
VISIBLE_STATUSES = ("open", "proposed", "accepted", "produced", "skipped")   # "removed" is never shown (A65)


def ensure_slots(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date) -> int:
    """Materialise the slots the brand's active cadence rules give for ``start``..``end`` (dates in the
    tenant's zone, both included), idempotently: a slot that exists (also ``removed``) is not made again.
    Returns how many were added. Placeholder: adds nothing until P2-A lands."""
    return 0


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
