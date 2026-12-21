"""Request changes (with a required comment) and bulk approve (api.md › Review)."""

from __future__ import annotations

from content0.contracts.api import PostDetail
from content0.contracts.review import BulkApproveResult, BulkSkipped, RequestChanges
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.errors import AppError, Conflict, ValidationFailed
from content0.posts import service
from content0.posts.revisions import WORKING_MESSAGE
from content0.posts.status import apply_transition, checks_pass
from content0.review.comments import add_comment_row
from content0.tenancy.context import TenantContext, require_role

NEEDS_COMMENT = "Say what should change (at least 3 characters)."
NOT_IN_REVIEW = "This post is not in review."
NOT_FOUND = "not found"
FAILED_CHECK = "A check failed on this post; approve it on its own with a reason."


def request_changes(ctx: TenantContext, post_id: str, body: RequestChanges) -> PostDetail:
    """``in_review`` -> ``changes_requested``: the comment is stored as a ``change_request``, the move is
    audited and recorded as a revision, and the author is notified."""
    require_role(ctx, "admin")
    comment = body.comment.strip()
    if len(comment) < 3:
        raise ValidationFailed(NEEDS_COMMENT, details=[{"field": "comment", "issue": "too short"}])
    with tenant_session(ctx) as session:
        post = service.post_row(session, post_id)
        if service.is_working(session, ctx, post_id):
            raise Conflict("conflict", WORKING_MESSAGE)
        if post.status != "in_review":
            raise Conflict("conflict", "Changes can be requested only on a post that is in review.")
        add_comment_row(session, ctx, post, body=comment, anchor=body.anchor, kind="change_request")
        apply_transition(session, ctx, post, "changes_requested", comment=comment)
    return service.get_post(ctx, post_id)


def _skip_reason(ctx: TenantContext, post_id: str) -> str | None:
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            return NOT_FOUND
        if post.status != "in_review":
            return NOT_IN_REVIEW
        if service.is_working(session, ctx, post_id):
            return WORKING_MESSAGE
        if not checks_pass(session, post_id):
            return FAILED_CHECK
    return None


def bulk_approve(ctx: TenantContext, post_ids: list[str]) -> BulkApproveResult:
    """Approve each post through the same rules as one approval, without an override. A post that is not in
    review, has a failed check or a running job, or is not of this tenant, is skipped with the reason."""
    require_role(ctx, "admin")
    approved: list[str] = []
    skipped: list[BulkSkipped] = []
    for post_id in dict.fromkeys(post_ids):
        reason = _skip_reason(ctx, post_id)
        if reason is None:
            try:
                with tenant_session(ctx) as session:
                    apply_transition(session, ctx, service.post_row(session, post_id), "approved")
            except AppError as error:
                reason = error.message
        if reason is None:
            approved.append(post_id)
        else:
            skipped.append(BulkSkipped(post_id=post_id, reason=reason))
    return BulkApproveResult(approved=approved, skipped=skipped)
