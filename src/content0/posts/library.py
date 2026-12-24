"""List and filter posts."""

from __future__ import annotations

from sqlalchemy import String, cast, func, or_, select

from content0.contracts.api import PostFilters, PostList
from content0.db.models import Post, PostCaption
from content0.db.session import tenant_session
from content0.posts.service import post_summary
from content0.tenancy.context import TenantContext

_ESCAPE = "\\"


def _like(term: str) -> str:
    """A ``LIKE`` pattern that matches ``term`` literally, anywhere."""
    escaped = term.replace(_ESCAPE, _ESCAPE * 2).replace("%", _ESCAPE + "%").replace("_", _ESCAPE + "_")
    return f"%{escaped}%"


def list_posts(ctx: TenantContext, filters: PostFilters) -> PostList:
    """Newest first; ``q`` searches title, topic and captions (case-insensitive, literal). Archived posts are
    listed only when ``status`` asks for them (A70)."""
    conditions = []
    if filters.brand_id:
        conditions.append(Post.brand_id == filters.brand_id)
    if filters.status:
        conditions.append(Post.status == filters.status)
    else:
        conditions.append(Post.status != "archived")
    if filters.format:
        conditions.append(Post.format == filters.format)
    if filters.channel:
        # The JSON list as text holds each channel in double quotes on SQLite and Postgres alike.
        conditions.append(cast(Post.channels, String).like(f'%"{filters.channel}"%'))
    term = (filters.q or "").strip()
    if term:
        pattern = _like(term)
        in_captions = select(PostCaption.post_id).where(PostCaption.text.ilike(pattern, escape=_ESCAPE))
        conditions.append(or_(Post.title.ilike(pattern, escape=_ESCAPE),
                              Post.topic.ilike(pattern, escape=_ESCAPE),
                              Post.id.in_(in_captions)))
    with tenant_session(ctx) as session:
        total = session.scalar(select(func.count()).select_from(Post).where(*conditions)) or 0
        rows = session.scalars(
            select(Post).where(*conditions).order_by(Post.created_at.desc(), Post.id.desc())
            .limit(filters.limit).offset(filters.offset)
        ).all()
        return PostList(items=[post_summary(session, ctx, row) for row in rows], total=total)
