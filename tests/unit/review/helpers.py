"""Small helpers of the review tests: people seen in a tenant, notifications and audit rows as stored."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext


def seen(*people: TenantContext) -> None:
    """Record people in ``app_user`` as ``GET /api/session`` does (the recipients of ``submitted``)."""
    for person in people:
        with tenant_session(person) as session:
            session.add(models.AppUser(sub=person.actor.sub, email=person.actor.email, name=person.actor.name,
                                       role=person.role))


def notifications_of(ctx: TenantContext, sub: str) -> list[models.Notification]:
    with tenant_session(ctx) as session:
        return list(session.scalars(select(models.Notification).where(models.Notification.recipient_sub == sub)
                                    .order_by(models.Notification.created_at)))


def all_notifications(ctx: TenantContext) -> list[tuple[str, str]]:
    """(recipient, kind) of every notification of the tenant, in order."""
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.Notification).order_by(models.Notification.created_at)).all()
        return [(row.recipient_sub, row.kind) for row in rows]


def status_audit(ctx: TenantContext, post_id: str) -> list[dict[str, Any]]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.AuditEvent).where(models.AuditEvent.subject_id == post_id,
                                                               models.AuditEvent.action == "post.status")
                               .order_by(models.AuditEvent.created_at)).all()
        return [row.data for row in rows]
