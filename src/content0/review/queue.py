"""The review queue: posts in review (or with changes requested) of the caller's tenant, with their check
summary, oldest submission first (api.md › Review)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import String, cast, func, select

from content0.calendar.common import brand_for_read
from content0.contracts.base import Channel
from content0.contracts.review import ReviewQueueItem, ReviewQueueStatus
from content0.db.models import AppUser, AuditEvent, Post, ReviewComment
from content0.db.session import tenant_session
from content0.posts.service import is_working, post_summary
from content0.posts.status import checks_pass
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def submitted_at(session: Session, post_ids: list[str]) -> dict[str, datetime]:
    """When each post last entered ``in_review`` (from the audit trail)."""
    if not post_ids:
        return {}
    events = session.execute(
        select(AuditEvent.subject_id, AuditEvent.data, AuditEvent.created_at)
        .where(AuditEvent.subject_type == "post", AuditEvent.action == "post.status",
               AuditEvent.subject_id.in_(post_ids))
        .order_by(AuditEvent.created_at)
    ).all()
    found: dict[str, datetime] = {}
    for subject_id, data, created_at in events:
        if (data or {}).get("to") == "in_review":
            found[subject_id] = created_at
    return found


def review_queue(ctx: TenantContext, *, brand_id: str | None = None, channel: Channel | None = None,
                 author: str | None = None, status: ReviewQueueStatus = "in_review", limit: int = 20,
                 offset: int = 0) -> tuple[list[ReviewQueueItem], int]:
    conditions = [Post.status == status]
    if brand_id:
        conditions.append(Post.brand_id == brand_id)
    if author:
        conditions.append(Post.created_by == author)
    if channel:
        # The JSON list as text holds each channel in double quotes on SQLite and Postgres alike.
        conditions.append(cast(Post.channels, String).like(f'%"{channel}"%'))
    with tenant_session(ctx) as session:
        if brand_id:
            brand_for_read(session, brand_id)   # another tenant's (or an unknown) brand is a 404, not an empty list
        posts = session.scalars(select(Post).where(*conditions)).all()
        ids = [post.id for post in posts]
        submitted = submitted_at(session, ids)
        ordered = sorted(posts, key=lambda post: (submitted.get(post.id, post.created_at), post.created_at, post.id))
        window = ordered[offset:offset + limit]
        names = dict(session.execute(select(AppUser.sub, AppUser.name)).all())
        open_counts = dict(session.execute(
            select(ReviewComment.post_id, func.count())
            .where(ReviewComment.post_id.in_([post.id for post in window]), ReviewComment.resolved_at.is_(None))
            .group_by(ReviewComment.post_id)
        ).all()) if window else {}
        items = []
        for post in window:
            summary = post_summary(session, ctx, post)
            approvable = (post.status == "in_review" and not is_working(session, ctx, post.id)
                          and checks_pass(session, post.id))
            items.append(ReviewQueueItem(
                **summary.model_dump(), author_sub=post.created_by or "",
                author_name=names.get(post.created_by, "") or post.created_by or "",
                submitted_at=submitted.get(post.id), open_comments=int(open_counts.get(post.id, 0)),
                bulk_approvable=approvable,
            ))
        return items, len(ordered)
