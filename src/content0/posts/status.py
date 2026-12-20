"""Status transitions and their role rules (api.md › Status rules).

| From → to             | Minimum role | Condition                                                          |
| draft → in_review     | editor       | a selected asset exists with status ready or flagged               |
| in_review → draft     | editor       |                                                                    |
| in_review → approved  | admin        | every slide of the selected asset passes, or an override reason    |
| approved → draft      | editor       | also automatic on any content change (A13)                         |

No transition is possible while a job is running on the post.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import object_session

from content0.clock import utc_now
from content0.contracts.api import PostDetail, StatusChange
from content0.contracts.base import PostStatus
from content0.db.models import Asset, AuditEvent, Post
from content0.db.session import tenant_session
from content0.errors import Conflict, Forbidden
from content0.posts.revisions import WORKING_MESSAGE, record_revision
from content0.tenancy.context import Role, TenantContext, has_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

TRANSITIONS: dict[tuple[str, str], Role] = {
    ("draft", "in_review"): "editor",
    ("in_review", "draft"): "editor",
    ("in_review", "approved"): "admin",
    ("approved", "draft"): "editor",
}
NOT_RENDERED = "This post needs a selected visual that rendered before it can move on."
NEEDS_REASON = "A check failed on this post. Give a reason (10 to 500 characters) to approve it anyway."
_SUMMARIES = {
    ("draft", "in_review"): "Submitted for review",
    ("in_review", "draft"): "Returned to draft",
    ("in_review", "approved"): "Approved",
    ("approved", "draft"): "Returned to draft",
}


def _selected_asset(session: Session, post_id: str) -> Asset | None:
    return session.scalar(
        select(Asset).where(Asset.post_id == post_id, Asset.selected.is_(True)).order_by(Asset.option_index).limit(1)
    )


def _rendered(asset: Asset | None) -> bool:
    return asset is not None and asset.status in ("ready", "flagged")


def failed_slides(asset: Asset) -> int:
    """How many rendered slides of the asset have a failed check."""
    return sum(1 for row in asset.renditions if not (row.preflight or {}).get("passed", False))


def allowed(session: Session, ctx: TenantContext, post: Post, *, working: bool | None = None) -> list[PostStatus]:
    """The statuses this person can move the post to right now. Approval is listed for an admin even when
    a check failed: it then needs the written reason."""
    from content0.posts.service import is_working

    if working is None:
        working = is_working(session, ctx, post.id)
    if working:
        return []
    rendered = _rendered(_selected_asset(session, post.id))
    result: list[PostStatus] = []
    for (source, target), role in TRANSITIONS.items():
        if source != post.status or not has_role(ctx, role):
            continue
        if target in ("in_review", "approved") and not rendered:
            continue
        result.append(target)  # type: ignore[arg-type]
    return result


def allowed_transitions(ctx: TenantContext, post: Post) -> list[PostStatus]:
    session = object_session(post)
    if session is not None:
        return allowed(session, ctx, post)
    with tenant_session(ctx) as own:
        from content0.posts.service import post_row

        return allowed(own, ctx, post_row(own, post.id))


def change_status(ctx: TenantContext, post_id: str, body: StatusChange) -> PostDetail:
    """``Conflict`` when the transition is not allowed; ``Forbidden`` when the role is too low."""
    from content0.posts import service

    with tenant_session(ctx) as session:
        post = service.post_row(session, post_id)
        if service.is_working(session, ctx, post_id):
            raise Conflict("conflict", WORKING_MESSAGE)
        source, target = post.status, body.status
        role = TRANSITIONS.get((source, target))
        if role is None:
            raise Conflict("conflict", f"A post that is {_words(source)} cannot be moved to {_words(target)}.")
        if not has_role(ctx, role):
            raise Forbidden(f"This needs the {role} role.")

        selected = _selected_asset(session, post_id)
        summary = _SUMMARIES[(source, target)]
        if target in ("in_review", "approved") and not _rendered(selected):
            raise Conflict("conflict", NOT_RENDERED)
        if target == "approved":
            assert selected is not None
            failed = failed_slides(selected) if selected.renditions else 1
            reason = (body.override_reason or "").strip()
            if failed and len(reason) < 10:
                raise Conflict("conflict", NEEDS_REASON, details={"needs_override": True, "failed_slides": failed})
            post.approved_by = ctx.actor.sub
            post.approved_at = utc_now()
            post.override_reason = reason if failed else None
            if failed:
                summary = f"Approved with a failed check: {reason}"
                session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.approval_override",
                                       subject_type="post", subject_id=post_id,
                                       data={"reason": reason, "failed_slides": failed}))
        else:
            post.approved_by = None
            post.approved_at = None
            post.override_reason = None
        post.status = target
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.status", subject_type="post",
                               subject_id=post_id, data={"from": source, "to": target}))
        record_revision(session, ctx, post_id, "status", summary)
    return service.get_post(ctx, post_id)


def _words(status: str) -> str:
    return status.replace("_", " ")
