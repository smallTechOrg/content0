"""Comments anchored to a post, one caption or one slide (A64); resolve and reopen (api.md › Review)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import select

from content0.clock import utc_now
from content0.contracts.review import Comment, CommentAnchor, CommentCreate, CommentKind
from content0.db.models import Asset, Post, ReviewComment
from content0.db.session import tenant_session
from content0.errors import NotFound, ValidationFailed
from content0.posts.service import post_row
from content0.review.notify import notify
from content0.tenancy.context import TenantContext, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

EMPTY_COMMENT = "Write a comment."


def _anchor_of(row: ReviewComment) -> CommentAnchor:
    try:
        return CommentAnchor.model_validate(row.anchor or {"kind": "post"})
    except ValidationError:
        return CommentAnchor(kind="post")


def comment_view(row: ReviewComment) -> Comment:
    return Comment(id=row.id, post_id=row.post_id, parent_id=row.parent_id, kind=row.kind,  # type: ignore[arg-type]
                   anchor=_anchor_of(row), body=row.body, author_sub=row.author_sub,
                   author_name=row.author_name or "", revision=row.revision or 0,
                   resolved=row.resolved_at is not None, resolved_by=row.resolved_by, resolved_at=row.resolved_at,
                   created_at=row.created_at)


def _slide_count(spec: Any) -> int:
    if isinstance(spec, dict):
        for key in ("slides", "scenes"):
            if isinstance(spec.get(key), list):
                return len(spec[key])
    return 1


def check_anchor(session: Session, post: Post, anchor: CommentAnchor) -> None:
    """422 for a channel the post does not have, an asset of another post or a slide it does not have."""
    if anchor.kind == "caption" and anchor.channel not in (post.channels or []):
        raise ValidationFailed(f"This post is not made for {anchor.channel}.",
                               details=[{"field": "anchor.channel", "issue": "not a channel of this post"}])
    if anchor.kind == "slide":
        asset = session.get(Asset, anchor.asset_id)
        if asset is None or asset.post_id != post.id:
            raise ValidationFailed("That visual is not part of this post.",
                                   details=[{"field": "anchor.asset_id", "issue": "not an asset of this post"}])
        if (anchor.slide_index or 0) >= _slide_count(asset.spec):
            raise ValidationFailed("That visual has no such slide.",
                                   details=[{"field": "anchor.slide_index", "issue": "out of range"}])


def add_comment_row(session: Session, ctx: TenantContext, post: Post, *, body: str, anchor: CommentAnchor,
                    kind: CommentKind = "comment", parent_id: str | None = None) -> ReviewComment:
    """Validate and store one comment in the caller's session (no notification)."""
    text = body.strip()
    if not text:
        raise ValidationFailed(EMPTY_COMMENT, details=[{"field": "body", "issue": "empty"}])
    check_anchor(session, post, anchor)
    if parent_id is not None:
        parent = session.get(ReviewComment, parent_id)
        if parent is None or parent.post_id != post.id:
            raise ValidationFailed("The comment you answer is not on this post.",
                                   details=[{"field": "parent_id", "issue": "not a comment of this post"}])
        parent_id = parent.parent_id or parent.id          # one level of threads (A83)
    row = ReviewComment(post_id=post.id, parent_id=parent_id, kind=kind,
                        anchor=anchor.model_dump(mode="json", exclude_none=True), body=text,
                        author_sub=ctx.actor.sub, author_name=ctx.actor.name, revision=post.revision or 0)
    session.add(row)
    session.flush()
    return row


def add_comment(ctx: TenantContext, post_id: str, body: CommentCreate) -> Comment:
    """Viewers and above. Notifies the author and everyone who commented before (A71)."""
    require_role(ctx, "viewer")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        row = add_comment_row(session, ctx, post, body=body.body, anchor=body.anchor, parent_id=body.parent_id)
        notify(session, ctx, kind="commented", subject_type="post", subject_id=post.id,
               title=f'{ctx.actor.name} commented on "{post.title or "Untitled post"}".', body=row.body)
        return comment_view(row)


def list_comments(ctx: TenantContext, post_id: str, *, include_resolved: bool = True) -> tuple[list[Comment], int]:
    """Oldest first, each reply right after its thread; resolved threads left out on request."""
    with tenant_session(ctx) as session:
        post_row(session, post_id)
        rows = session.scalars(
            select(ReviewComment).where(ReviewComment.post_id == post_id)
            .order_by(ReviewComment.created_at, ReviewComment.id)
        ).all()
    if not include_resolved:
        hidden = {row.id for row in rows if row.resolved_at is not None}
        rows = [row for row in rows if row.id not in hidden and row.parent_id not in hidden]
    roots = [row for row in rows if row.parent_id is None or row.parent_id not in {r.id for r in rows}]
    replies: dict[str, list[ReviewComment]] = {}
    for row in rows:
        if row not in roots:
            replies.setdefault(row.parent_id or "", []).append(row)
    ordered: list[Comment] = []
    for root in roots:
        ordered.append(comment_view(root))
        ordered.extend(comment_view(reply) for reply in replies.get(root.id, []))
    return ordered, len(ordered)


def resolve_comment(ctx: TenantContext, comment_id: str, *, resolved: bool = True) -> Comment:
    """Editors and above resolve or reopen a comment."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = session.get(ReviewComment, comment_id)
        if row is None:
            raise NotFound("This comment does not exist.")
        if resolved and row.resolved_at is None:
            row.resolved_at, row.resolved_by = utc_now(), ctx.actor.sub
        elif not resolved:
            row.resolved_at, row.resolved_by = None, None
        session.flush()
        return comment_view(row)
