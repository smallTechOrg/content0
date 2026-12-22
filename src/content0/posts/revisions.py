"""Post revisions: a snapshot of captions, specs and the selected asset on every change."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import delete, select

from content0.db.models import Asset, AuditEvent, Post, PostCaption, PostRevision
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

RevisionKind = Literal["generated", "edit", "refine", "redesign", "rerender", "restore", "status"]
MAX_REVISIONS = 50
WORKING_MESSAGE = "The agent is still working on this post."


def snapshot_post(session: Session, post: Post) -> dict[str, Any]:
    """Captions (channel, text), asset specs and modes, the selected asset, status and brand version."""
    captions = session.scalars(select(PostCaption).where(PostCaption.post_id == post.id)).all()
    assets = session.scalars(
        select(Asset).where(Asset.post_id == post.id).order_by(Asset.option_index, Asset.created_at)
    ).all()
    order = {channel: index for index, channel in enumerate(post.channels or [])}
    return {
        "captions": [{"channel": c.channel, "text": c.text}
                     for c in sorted(captions, key=lambda c: order.get(c.channel, 99))],
        "assets": [{"id": a.id, "kind": a.kind, "option_index": a.option_index, "mode": a.mode,
                    "spec": a.spec, "selected": a.selected} for a in assets],
        "selected_asset_id": next((a.id for a in assets if a.selected), None),
        "status": post.status,
        "brand_version_id": post.brand_version_id,
    }


def record_revision(session: Session, ctx: TenantContext, post_id: str, kind: RevisionKind,
                    summary: str) -> int:
    """Snapshot the post as it is in ``session`` (pending changes are flushed first), bump
    ``post.revision`` and return the new number. Keeps at most 50 revisions; revision 1 is never dropped."""
    session.flush()
    post = session.get(Post, post_id)
    if post is None:
        raise NotFound("This post does not exist.")
    latest = session.scalar(
        select(PostRevision.number).where(PostRevision.post_id == post_id)
        .order_by(PostRevision.number.desc()).limit(1)
    )
    number = max(latest or 0, post.revision or 0) + 1
    session.add(PostRevision(post_id=post_id, number=number, kind=kind, summary=summary,
                             snapshot=snapshot_post(session, post), created_by=ctx.actor.sub))
    post.revision = number
    session.flush()
    numbers = list(session.scalars(
        select(PostRevision.number).where(PostRevision.post_id == post_id).order_by(PostRevision.number)
    ))
    excess = len(numbers) - MAX_REVISIONS
    if excess > 0:
        drop = [n for n in numbers if n != 1][:excess]
        session.execute(delete(PostRevision).where(PostRevision.post_id == post_id,
                                                   PostRevision.number.in_(drop)))
    return number


def restore_revision(ctx: TenantContext, post_id: str, number: int) -> str:
    """Restore the captions and specs of revision ``number`` at once, record revision ``restore``, and
    submit ``render_post`` for every asset. Returns the job id.

    An approved post returns to ``draft`` (A13). ``Conflict`` while a job is running on the post.
    """
    from content0.jobs import runner
    from content0.posts.service import is_working, refuse_if_archived

    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        refuse_if_archived(post)
        if is_working(session, ctx, post_id):
            raise Conflict("conflict", WORKING_MESSAGE)
        revision = session.scalar(
            select(PostRevision).where(PostRevision.post_id == post_id, PostRevision.number == number)
        )
        if revision is None:
            raise NotFound("This revision does not exist.")
        snapshot = revision.snapshot or {}

        captions = {c.channel: c for c in session.scalars(
            select(PostCaption).where(PostCaption.post_id == post_id))}
        for item in snapshot.get("captions", []):
            caption = captions.get(item.get("channel"))
            if caption is not None:
                caption.text = item.get("text", "")
            else:
                session.add(PostCaption(post_id=post_id, channel=item["channel"], text=item.get("text", "")))

        assets = {a.id: a for a in session.scalars(select(Asset).where(Asset.post_id == post_id))}
        restored = [item for item in snapshot.get("assets", []) if item.get("id") in assets]
        for item in restored:
            asset = assets[item["id"]]
            asset.spec = item.get("spec") or asset.spec
            asset.mode = item.get("mode") or asset.mode
        selected = snapshot.get("selected_asset_id")
        if selected in assets:
            for asset in assets.values():
                asset.selected = asset.id == selected

        if post.status == "approved":
            post.status = "draft"
            post.approved_by = None
            post.approved_at = None
            post.override_reason = None
            session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.status", subject_type="post",
                                   subject_id=post_id,
                                   data={"from": "approved", "to": "draft", "reason": "restore"}))
        record_revision(session, ctx, post_id, "restore", f"Restored revision {number}")
        animated = session.scalar(select(Asset.id).where(Asset.post_id == post_id, Asset.kind == "animation"))
        if animated is not None:        # an animation is checked and exported again by its own job (P3-B)
            job_id = runner.enqueue(session, ctx, "produce_animation", {"post_id": post_id, "model": False},
                                    subject=("post", post_id))
        else:
            job_id = runner.enqueue(session, ctx, "render_post", {"post_id": post_id, "asset_id": None},
                                    subject=("post", post_id))
        post.job_id = job_id

    runner.dispatch(job_id)
    return job_id
