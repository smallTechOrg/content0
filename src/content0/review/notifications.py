"""The caller's own notifications: list, unread count, mark read (api.md › Notifications)."""

from __future__ import annotations

from sqlalchemy import func, select, update

from content0.clock import utc_now
from content0.contracts.review import MarkRead, Notification
from content0.db.models import Notification as NotificationRow
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext


def _view(row: NotificationRow) -> Notification:
    return Notification(id=row.id, kind=row.kind, subject_type=row.subject_type,  # type: ignore[arg-type]
                        subject_id=row.subject_id, title=row.title, body=row.body or "",
                        actor_name=row.actor_name or "", read=row.read_at is not None, created_at=row.created_at)


def list_notifications(ctx: TenantContext, *, unread: bool = False, limit: int = 20,
                       offset: int = 0) -> tuple[list[Notification], int]:
    """Newest first; only the caller's."""
    conditions = [NotificationRow.recipient_sub == ctx.actor.sub]
    if unread:
        conditions.append(NotificationRow.read_at.is_(None))
    with tenant_session(ctx) as session:
        total = session.scalar(select(func.count()).select_from(NotificationRow).where(*conditions)) or 0
        rows = session.scalars(
            select(NotificationRow).where(*conditions)
            .order_by(NotificationRow.created_at.desc(), NotificationRow.id.desc()).limit(limit).offset(offset)
        ).all()
        return [_view(row) for row in rows], total


def unread_count(ctx: TenantContext) -> int:
    with tenant_session(ctx) as session:
        return session.scalar(
            select(func.count()).select_from(NotificationRow)
            .where(NotificationRow.recipient_sub == ctx.actor.sub, NotificationRow.read_at.is_(None))
        ) or 0


def mark_read(ctx: TenantContext, body: MarkRead) -> int:
    """How many of the caller's unread notifications are now read; other people's ids are ignored."""
    conditions = [NotificationRow.recipient_sub == ctx.actor.sub, NotificationRow.read_at.is_(None)]
    if not body.all:
        conditions.append(NotificationRow.id.in_(body.ids or []))
    with tenant_session(ctx) as session:
        ids = list(session.scalars(select(NotificationRow.id).where(*conditions)))
        if ids:
            session.execute(update(NotificationRow).where(NotificationRow.id.in_(ids))
                            .values(read_at=utc_now()).execution_options(synchronize_session=False))
        return len(ids)
