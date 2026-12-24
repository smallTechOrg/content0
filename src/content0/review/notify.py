"""In-app notifications (A48, A71). Owner: slice P2-C; every slice that has news for a person calls ``notify``."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select

from content0.contracts.review import NotificationKind
from content0.db.models import AppUser, Notification, Post, ReviewComment
from content0.tenancy.context import SYSTEM_ACTOR, TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# Nobody reads notifications as these (A85).
_NOT_PEOPLE = {"", SYSTEM_ACTOR.sub}


def notify(session: Session, ctx: TenantContext, *, kind: NotificationKind, subject_type: str, subject_id: str,
           title: str, body: str = "", recipients: list[str] | None = None) -> int:
    """Add ``notification`` rows in the caller's ``tenant_session`` (committed with the caller's change) and
    return how many. ``recipients`` = actor subs; None = the default recipients of ``kind`` (A71). The actor
    (``ctx.actor``) is never notified of their own action."""
    subs = recipients if recipients is not None else default_recipients(session, kind, subject_type, subject_id)
    unique: list[str] = []
    for sub in subs:
        if sub and sub not in _NOT_PEOPLE and sub != ctx.actor.sub and sub not in unique:
            unique.append(sub)
    for sub in unique:
        session.add(Notification(recipient_sub=sub, kind=kind, subject_type=subject_type, subject_id=subject_id,
                                 title=title, body=body, actor_sub=ctx.actor.sub, actor_name=ctx.actor.name))
    if unique:
        session.flush()
    return len(unique)


def default_recipients(session: Session, kind: NotificationKind, subject_type: str, subject_id: str) -> list[str]:
    """A71: ``submitted`` and ``batch_proposed`` -> every admin seen in the tenant; ``changes_requested`` and
    ``approved`` -> the post's author; ``commented`` -> the author and everyone who commented before."""
    if kind in ("submitted", "batch_proposed"):
        return list(session.scalars(select(AppUser.sub).where(AppUser.role == "admin").order_by(AppUser.sub)))
    if subject_type != "post":
        return []
    author = session.scalar(select(Post.created_by).where(Post.id == subject_id)) or ""
    if kind in ("changes_requested", "approved"):
        return [author]
    commenters = session.scalars(
        select(ReviewComment.author_sub).where(ReviewComment.post_id == subject_id)
        .order_by(ReviewComment.created_at, ReviewComment.id)
    )
    return [author, *commenters]
