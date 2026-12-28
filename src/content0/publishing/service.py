"""Scheduling, "due today", mark as published, and the hand-off to the one ``Publisher`` (Phase 4).

content0 calls no network API (A52). A person posts from the ready-to-post pack and pastes the live link; a
``Publisher`` (none connected today; browser automation later, Linear SMA-187) can post the same pack instead.

- One ``publication`` row per post and channel. Approving a post that came from a calendar slot schedules every
  channel at the slot's time (A190); any approved post can be scheduled by hand or marked as published at once.
- The post's status follows its publications: ``scheduled`` when every channel has a time, ``published`` when
  every channel was published, else ``approved`` (A192).
- At its time a publication is handed to the publisher only when the publisher is connected and the channel's
  account says ``publisher``; otherwise it becomes ``ready_to_post`` for a person (A61). A hand-off more than 24
  hours late waits for a person. Retryable failures are retried up to 3 times with growing waits and the same
  idempotency key; then ``failed``, with "retry" and "post by hand instead".
- A content change of an approved or scheduled post returns it to draft and cancels its unpublished
  publications (A13); a published post is read-only (A193).
"""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import TYPE_CHECKING

from sqlalchemy import select

from content0.channels import CHANNELS, channel_info
from content0.clock import ensure_utc, utc_now
from content0.contracts.base import ErrorInfo
from content0.contracts.publishing import (
    ApproveAndSchedule,
    ChannelAccountUpdate,
    DueItem,
    DueToday,
    MarkPublished,
    PublishingState,
    ScheduleRequest,
    http_url,
)
from content0.contracts.publishing import (
    ChannelAccount as ChannelAccountView,
)
from content0.contracts.publishing import Publication as PublicationView
from content0.db.models import (
    AppUser,
    AuditEvent,
    Brand,
    CalendarSlot,
    ChannelAccount,
    MetricSnapshot,
    Post,
    PostCaption,
    PropertyItem,
    Publication,
)
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.ids import new_id
from content0.logging import get_logger
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.settings import local_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = get_logger(__name__)

POSTABLE = ("approved", "scheduled", "published")      # statuses that have a pack
PENDING = ("scheduled", "ready_to_post", "publishing", "failed")
MAX_RETRIES = 3
NOT_CONNECTED_CODES = frozenset({"publisher_not_connected", "linkedin_not_connected", "linkedin_no_page"})
LATE_LIMIT = dt.timedelta(hours=24)
NOT_APPROVED = "Approve this post before you schedule or publish it."
NOT_ON_CHANNEL = "This post is not made for that channel."
PAST = "That time has already passed. Pick a later time, or publish it now."


# --- views -------------------------------------------------------------------------------------------------------

def view(row: Publication) -> PublicationView:
    return PublicationView(
        id=row.id, post_id=row.post_id, channel=row.channel, status=row.status, mode=row.mode,  # type: ignore[arg-type]
        scheduled_at=row.scheduled_at, url=row.url, published_at=row.published_at, published_by=row.published_by,
        attempts=row.attempts or 0, error=ErrorInfo.model_validate(row.error) if row.error else None,
        slot_id=row.slot_id, service=row.service if row.mode == "publisher" else None,
        handed_over=row.service_state == "accepted" and bool(row.service_post_id),
        missing_since=row.missing_since if row.status == "published" else None)


def _channels(post: Post) -> list[str]:
    return [channel for channel in (post.channels or []) if channel in CHANNELS]


def _post(session: Session, post_id: str) -> Post:
    post = session.get(Post, post_id)
    if post is None:
        raise NotFound("This post does not exist.")
    return post


def _rows(session: Session, post_id: str) -> dict[str, Publication]:
    return {row.channel: row for row in session.scalars(select(Publication).where(Publication.post_id == post_id))}


def _row_for(session: Session, post: Post, channel: str) -> Publication:
    """The post's publication on ``channel``, created when missing (one row per post and channel)."""
    row = _rows(session, post.id).get(channel)
    if row is None:
        row = Publication(id=new_id("pub_"), post_id=post.id, channel=channel, slot_id=post.slot_id,
                          status="ready_to_post", mode="by_hand")
        row.idempotency_key = f"{row.id}:1"
        session.add(row)
        session.flush()
    return row


def _audit(session: Session, ctx: TenantContext, action: str, post_id: str, data: dict) -> None:
    session.add(AuditEvent(actor_sub=ctx.actor.sub, action=action, subject_type="post", subject_id=post_id,
                           data=data))


def sync_post_status(session: Session, ctx: TenantContext, post: Post) -> None:
    """``published`` when every channel is published; ``scheduled`` when every channel has a pending time;
    otherwise ``approved``. Only moves a post that is approved, scheduled or published."""
    if post.status not in POSTABLE:
        return
    session.flush()
    rows = _rows(session, post.id)
    channels = _channels(post)
    live = [rows.get(channel) for channel in channels]
    if channels and all(row is not None and row.status == "published" for row in live):
        target = "published"
    elif channels and all(row is not None and row.status != "cancelled" and
                          (row.status == "published" or row.scheduled_at is not None) for row in live):
        target = "scheduled"
    else:
        target = "approved"
    if target != post.status:
        from content0.posts.revisions import record_revision

        source = post.status
        post.status = target
        _audit(session, ctx, "post.status", post.id, {"from": source, "to": target})
        summary = {"published": "Published", "scheduled": "Scheduled", "approved": "Back to approved"}[target]
        record_revision(session, ctx, post.id, "status", summary)


def cancel_pending(session: Session, post_id: str) -> int:
    """Cancel every unpublished publication of the post (a content change, or the post left approval)."""
    count = 0
    for row in _rows(session, post_id).values():
        if row.status in PENDING:
            row.status, row.next_attempt_at, row.error = "cancelled", None, None
            if row.service_post_id and row.service_state == "accepted":
                row.service_state = "cancel_pending"      # A224: the tick deletes the service's copy
            count += 1
    return count


def on_approved(session: Session, ctx: TenantContext, post: Post) -> None:
    """A190: a post made for a calendar slot is scheduled at the slot's time when it is approved. A time that has
    passed schedules nothing on a channel the posting service posts to: it would go out at once, unasked (A235)."""
    from content0.posts.upload import publish_at
    from content0.publishing.handoff import service_account

    slot = session.get(CalendarSlot, post.slot_id) if post.slot_id else None
    at = slot.starts_at if slot is not None and slot.starts_at is not None else publish_at(post)   # A205
    if at is None:
        return
    passed = ensure_utc(at) <= utc_now()
    for channel in _channels(post):
        if not (passed and service_account(session, post, channel) is not None):
            _schedule_row(session, post, channel, at)
    sync_post_status(session, ctx, post)


def _schedule_row(session: Session, post: Post, channel: str, at: dt.datetime) -> Publication:
    row = _row_for(session, post, channel)
    if row.status == "published":
        return row
    if row.status in ("cancelled", "failed", "publishing"):
        attempt = int(row.idempotency_key.rsplit(":", 1)[-1]) + 1 if ":" in row.idempotency_key else 2
        row.idempotency_key = f"{row.id}:{attempt}"     # a new hand-off after a cancel is a new post
        row.attempts = 0
    row.status, row.scheduled_at, row.error, row.next_attempt_at = "scheduled", ensure_utc(at), None, None
    return row


# --- the state of a post -----------------------------------------------------------------------------------------

def _warnings(ctx: TenantContext, post_id: str) -> list[str]:
    from content0.posts.pack import PDF_NOTE, build_pack

    try:
        pack = build_pack(ctx, post_id)
    except (Conflict, NotFound):
        return []
    return [f"{item.label}: {note}" for item in pack.channels for note in item.notes
            if note != PDF_NOTE and not note.startswith("Approved with a failed check")]


def publishing_state(ctx: TenantContext, post_id: str) -> PublishingState:
    from content0.deps import get_deps

    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        rows = _rows(session, post_id)
        slot = session.get(CalendarSlot, post.slot_id) if post.slot_id else None
        publications = [view(rows[channel]) for channel in _channels(post)
                        if channel in rows and rows[channel].status != "cancelled"]
        status, brand_id = post.status, post.brand_id
    publisher = get_deps().providers.publisher
    state, channels = _publisher_for(ctx, publisher, brand_id)
    return PublishingState(
        post_id=post_id, post_status=status, publisher=state,  # type: ignore[arg-type]
        publisher_channels=sorted(channels),  # type: ignore[arg-type]
        publications=publications, suggested_at=slot.starts_at if slot is not None else None,
        warnings=_warnings(ctx, post_id) if status in POSTABLE else [])


def _publisher_for(ctx: TenantContext, publisher: object, brand_id: str):  # noqa: ANN202
    """The publisher state and channels for one brand: the posting service's picked channels (A229) when there
    are any, else the deployment publisher's."""
    from content0.contracts.api import ConnState
    from content0.publishing import posting

    if getattr(publisher, "key", "none") == "zernio":
        channels = posting.brand_channels(ctx, brand_id)
        if channels:
            return ConnState(state="connected", reason="Posted through Zernio."), channels
        return publisher.state(ctx), set()  # type: ignore[attr-defined]
    return publisher.state(ctx), publisher_channels(publisher)  # type: ignore[attr-defined]


def publisher_channels(publisher: object) -> set[str]:
    """The channels the connected publisher can post to (every channel when it does not say)."""
    if getattr(publisher, "key", "none") == "none":
        return set()
    return set(getattr(publisher, "channels", None) or CHANNELS)


def acting_for(session: Session, ctx: TenantContext, post: Post) -> str | None:
    """Whose borrowed connection a hand-off uses: the signed-in person, else whoever approved, else made, the post."""
    if ctx.actor.email and "@" in ctx.actor.email and ctx.actor.sub not in ("system", ""):
        return ctx.actor.email
    for sub in (post.approved_by, post.created_by):
        if sub:
            email = session.scalar(select(AppUser.email).where(AppUser.sub == sub))
            if email:
                return email
    return None


def publish_now(ctx: TenantContext, post_id: str, channel: str) -> PublishingState:
    """"Publish to LinkedIn page": hand this channel's pack to the connected publisher now (after the person
    confirmed the exact text and files in the web app). A failure is shown in plain words with retry and
    "post by hand instead"; the pack stays the fallback (A210)."""
    from content0.deps import get_deps
    from content0.posts.pack import build_pack
    from content0.providers.base import PublishRequest

    require_role(ctx, "editor")
    publisher = get_deps().providers.publisher
    with tenant_session(ctx) as session:
        brand_id = _post(session, post_id).brand_id
    state, channels = _publisher_for(ctx, publisher, brand_id)
    if state.state != "connected":
        raise Conflict("publisher_not_connected", state.reason, hint=state.action_url)
    if getattr(publisher, "key", "none") == "zernio":
        return _publish_now_service(ctx, post_id, channel, channels)
    if channel not in publisher_channels(publisher):
        raise ValidationFailed(f"The connected publisher does not post to {channel_info(channel).label}.")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _row_for(session, post, channel)
        if row.status == "published":
            raise Conflict("conflict", "This channel is already published.")
        if row.status == "publishing":
            raise Conflict("conflict", "This post is being published right now.")
        if row.status in ("cancelled", "failed"):
            _schedule_row(session, post, channel, utc_now())
        row.status, row.mode, row.error = "publishing", "publisher", None
        publication_id, key, title = row.id, row.idempotency_key, post.title
        who = acting_for(session, ctx, post)
    pack = next(item for item in build_pack(ctx, post_id).channels if item.channel == channel)
    try:
        result = _run(publisher.publish(ctx, PublishRequest(publication_id=publication_id, post_id=post_id,
                                                            account=None, pack=pack, idempotency_key=key,
                                                            title=title, on_behalf_of=who)))
    except Exception as exc:  # noqa: BLE001 - shown to the person, never a 500
        from content0.providers.base import PublishResult

        result = PublishResult(status="failed", retryable=False,
                               error=ErrorInfo(code="publish_failed", message=str(exc) or type(exc).__name__))
    counts = {"ready": 0, "handed": 1, "published": 0, "failed": 0}
    _store_result(ctx, publication_id, result, utc_now(), counts, immediate=True)
    log.info("publish_handoff", publication_id=publication_id, channel=channel, publisher=publisher.key,
             status=result.status, retryable=result.retryable, error=result.error.code if result.error else None)
    return publishing_state(ctx, post_id)


def _publish_now_service(ctx: TenantContext, post_id: str, channel: str, channels: set[str]) -> PublishingState:
    """A224: hand the channel to the posting service with ``publishNow`` (or move its scheduled copy to now)."""
    from content0.publishing import handoff

    if channel not in channels:
        raise ValidationFailed(f"{channel_info(channel).label} has no connected account for this brand. Pick one on "
                               "Connections, or post from the pack.")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _row_for(session, post, channel)
        if row.status == "published":
            raise Conflict("conflict", "This channel is already published.")
        if row.status == "publishing" and row.service_state in ("submitting", "unknown", "accepted"):
            raise Conflict("conflict", "This post is being published right now.")
        if row.status in ("cancelled", "failed", "ready_to_post") and row.service_state != "accepted":
            _schedule_row(session, post, channel, utc_now())
        row.mode, row.error = "publisher", None
        publication_id = row.id
    outcome = handoff.submit(ctx, publication_id, publish_now=True)
    log.info("publish_now", publication_id=publication_id, channel=channel, outcome=outcome)
    return publishing_state(ctx, post_id)


def _service_follow_up(ctx: TenantContext, post_id: str, channels: list[str], at: dt.datetime) -> None:
    """After scheduling: hand new times to the posting service, or move the time of a copy it already holds."""
    from content0.publishing import handoff

    with tenant_session(ctx) as session:
        rows = [(row.id, row.service_state, row.service_post_id) for channel, row in _rows(session, post_id).items()
                if channel in channels and handoff.uses_service(session, row) and row.status == "scheduled"]
    for publication_id, state, remote_id in rows:
        if state == "accepted" and remote_id:
            handoff.reschedule_remote(ctx, publication_id, at)
        else:
            handoff.submit(ctx, publication_id)


def _require_postable(post: Post) -> None:
    if post.status not in POSTABLE or post.approved_at is None:
        raise Conflict("conflict", NOT_APPROVED)


def _require_channel(post: Post, channel: str) -> None:
    if channel not in _channels(post):
        raise ValidationFailed(NOT_ON_CHANNEL, details={"channels": _channels(post)})


def schedule(ctx: TenantContext, post_id: str, body: ScheduleRequest) -> PublishingState:
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        channels = body.channels or _channels(post)
        for channel in channels:
            _require_channel(post, channel)
        _schedule_channels(session, ctx, post, channels, body.at)
    _service_follow_up(ctx, post_id, channels, body.at)
    return publishing_state(ctx, post_id)


def _schedule_channels(session: Session, ctx: TenantContext, post: Post, channels: list[str],
                       at: dt.datetime) -> None:
    from content0.posts.upload import set_publish_at
    from content0.publishing.handoff import service_account

    if ensure_utc(at) <= utc_now() and any(service_account(session, post, channel) for channel in channels):
        raise ValidationFailed(PAST)              # the posting service would post it at once
    for channel in channels:
        _schedule_row(session, post, channel, at)
    set_publish_at(post, ensure_utc(at))
    _audit(session, ctx, "post.scheduled", post.id, {"at": at.isoformat(), "channels": channels})
    sync_post_status(session, ctx, post)


def approve_and_schedule(ctx: TenantContext, post_id: str, body: ApproveAndSchedule) -> PublishingState:
    """A235: one step for a finished post: submit, approve and schedule it, under the same rules as the three steps
    (admin; a selected visual; a failed check still needs its written reason on the post's page)."""
    from content0.posts.status import apply_transition

    require_role(ctx, "admin")
    if ensure_utc(body.at) <= utc_now():
        raise ValidationFailed(PAST)
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        if post.status in ("published", "archived"):
            raise Conflict("conflict", f"This post is {post.status}, so it cannot be scheduled.")
        channels = _channels(post)
        if not channels:
            raise ValidationFailed("Pick at least one channel.")
        texts = {row.channel: row.text for row in session.scalars(
            select(PostCaption).where(PostCaption.post_id == post_id))}
        empty = [channel_info(channel).label for channel in channels if not (texts.get(channel) or "").strip()]
        if empty:
            raise ValidationFailed(f"Write the caption for {' and '.join(empty)} first.",
                                   details={"field": "caption"})
        if post.status in ("draft", "changes_requested"):
            apply_transition(session, ctx, post, "in_review", announce=False)
        if post.status == "in_review":
            apply_transition(session, ctx, post, "approved")
        _schedule_channels(session, ctx, post, channels, body.at)
    _service_follow_up(ctx, post_id, channels, body.at)
    return publishing_state(ctx, post_id)


def unschedule(ctx: TenantContext, post_id: str) -> PublishingState:
    from content0.posts.upload import set_publish_at
    from content0.publishing import handoff

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        held = [row.id for row in _rows(session, post_id).values()
                if row.status in PENDING and row.service_state == "accepted" and row.service_post_id]
    for publication_id in held:                     # A224: cancel the service's copy first (refused when too late)
        if not handoff.cancel_remote(ctx, publication_id):
            raise Conflict("conflict", "Zernio could not cancel this post yet. Try again in a minute; until then it "
                                       "stays scheduled there.")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        for row in _rows(session, post_id).values():
            if row.status in PENDING:
                row.scheduled_at, row.next_attempt_at, row.error = None, None, None
                row.status = "ready_to_post"
        set_publish_at(post, None)
        _audit(session, ctx, "post.unscheduled", post_id, {})
        sync_post_status(session, ctx, post)
    return publishing_state(ctx, post_id)


def _record_on_slot(session: Session, post: Post, channel: str, url: str | None) -> None:
    slot = session.get(CalendarSlot, post.slot_id) if post.slot_id else None
    if slot is None or (slot.channel != channel and slot.channel in _channels(post)):
        return
    if url is None:
        if slot.status == "published":
            slot.status, slot.published_url = "produced", None
    else:
        slot.status, slot.published_url = "published", url


def mark_published(ctx: TenantContext, post_id: str, channel: str, body: MarkPublished) -> PublishingState:
    """The person posted from the pack: store the live link, who and when; the post follows (A192)."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _row_for(session, post, channel)
        if row.service_state in ("accepted", "submitting", "unknown") and row.status != "published":
            raise Conflict("conflict", "Zernio holds this post and will publish it. Cancel the schedule first if you "
                                       "post it by hand.")
        row.status, row.url, row.error, row.next_attempt_at = "published", body.url, None, None
        row.published_at = body.published_at or utc_now()
        row.published_by = ctx.actor.sub
        _record_on_slot(session, post, channel, body.url)
        _audit(session, ctx, "publication.published", post_id, {"channel": channel, "url": body.url, "by": "hand"})
        sync_post_status(session, ctx, post)
    log.info("publication_marked", post_id=post_id, channel=channel)
    return publishing_state(ctx, post_id)


def unmark_published(ctx: TenantContext, post_id: str, channel: str) -> PublishingState:
    """Undo a mistaken "mark as published": the channel is ready to post again."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _rows(session, post_id).get(channel)
        if row is None or row.status != "published":
            raise Conflict("conflict", "This channel is not marked as published.")
        _not_published(session, post, row)
        _audit(session, ctx, "publication.unpublished", post_id, {"channel": channel})
        sync_post_status(session, ctx, post)
    return publishing_state(ctx, post_id)


def _not_published(session: Session, post: Post, row: Publication) -> None:
    """The channel is ready to post again, as a new post: nothing ties it to the one that went out before."""
    from content0.posts.upload import set_publish_at
    from content0.publishing.handoff import _bump_key

    row.status, row.url, row.external_id = "ready_to_post", None, None
    row.published_at, row.published_by, row.scheduled_at = None, None, None
    row.service_state, row.service_post_id, row.missing_since, row.error = "none", None, None, None
    row.attempts, row.next_attempt_at = 0, None
    _bump_key(row)
    set_publish_at(post, None)
    _record_on_slot(session, post, row.channel, None)


def mark_deleted(ctx: TenantContext, post_id: str, channel: str) -> PublishingState:
    """A236: the person deleted the live post on the channel (or confirms it is gone). The channel becomes ready to
    post again; its numbers and its copy among the page's posts go, since they describe a post that is no more."""
    from content0.properties.linkedin_dates import same_link

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _rows(session, post_id).get(channel)
        if row is None or row.status != "published":
            raise Conflict("conflict", "This channel is not marked as published.")
        url = row.url
        for snapshot in session.scalars(select(MetricSnapshot).where(MetricSnapshot.publication_id == row.id)):
            session.delete(snapshot)
        for item in session.scalars(select(PropertyItem).where(PropertyItem.brand_id == post.brand_id,
                                                               PropertyItem.origin.in_(("publication", "service")))):
            if url and same_link(item.url, url):
                session.delete(item)
        _not_published(session, post, row)
        _audit(session, ctx, "publication.deleted", post_id, {"channel": channel, "url": url})
        sync_post_status(session, ctx, post)
    log.info("publication_marked_deleted", post_id=post_id, channel=channel)
    return publishing_state(ctx, post_id)


def _publication(session: Session, publication_id: str) -> Publication:
    row = session.get(Publication, publication_id)
    if row is None:
        raise NotFound("This publication does not exist.")
    return row


def retry(ctx: TenantContext, publication_id: str) -> PublishingState:
    """A failed hand-off is tried again at the next tick, with a fresh round of retries."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _publication(session, publication_id)
        if row.status != "failed":
            raise Conflict("conflict", "Only a failed publication can be retried.")
        if row.service_post_id:                     # the service holds the failed post: the retry is a new post
            row.service_state = "cancel_pending" if row.service_state == "accepted" else row.service_state
            stale = row.service_post_id
        else:
            stale = None
        row.status, row.attempts, row.error = "scheduled", 0, None
        row.scheduled_at, row.next_attempt_at = utc_now(), None
        post_id = row.post_id
    if stale:
        _retry_with_service(ctx, publication_id)
    return publishing_state(ctx, post_id)


def _retry_with_service(ctx: TenantContext, publication_id: str) -> None:
    from content0.publishing import handoff

    handoff.cancel_remote(ctx, publication_id, enforce_limit=False)   # drops the failed copy and makes a new key
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is not None and row.service_state == "cancel_pending":
            return                                  # the delete did not go through; the tick tries again
    handoff.submit(ctx, publication_id, publish_now=True)


def by_hand(ctx: TenantContext, publication_id: str) -> PublishingState:
    """"Post by hand instead": the publication waits for a person and the publisher is never called for it."""
    from content0.publishing import handoff

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _publication(session, publication_id)
        if row.status not in PENDING:
            raise Conflict("conflict", "This publication is not waiting to be posted.")
        held = row.service_state == "accepted" and bool(row.service_post_id) and row.status != "failed"
    if held and not handoff.cancel_remote(ctx, publication_id):
        raise Conflict("conflict", "Zernio could not cancel its copy yet; try again in a minute.")
    with tenant_session(ctx) as session:
        row = _publication(session, publication_id)
        row.status, row.mode, row.error, row.next_attempt_at = "ready_to_post", "by_hand", None, None
        post_id = row.post_id
    return publishing_state(ctx, post_id)


# --- due today ---------------------------------------------------------------------------------------------------

def due_today(ctx: TenantContext, now: dt.datetime | None = None) -> DueToday:
    """What to post today (tenant zone) or is overdue, earliest first, and how many approved posts have no time."""
    from content0.posts.service import post_summary

    now = now or utc_now()
    local = local_now(ctx, now)
    end = (local.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=1)).astimezone(dt.UTC)
    items: list[DueItem] = []
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(Publication, Post).join(Post, Post.id == Publication.post_id)
            .where(Publication.status.in_(("scheduled", "ready_to_post", "failed", "publishing")),
                   Publication.scheduled_at.is_not(None), Publication.scheduled_at < end,
                   Post.status.in_(("scheduled", "approved")))
            .order_by(Publication.scheduled_at, Publication.id).limit(50)
        ).all()
        summaries: dict[str, object] = {}
        for publication, post in rows:
            if post.id not in summaries:
                summaries[post.id] = post_summary(session, ctx, post)
            summary = summaries[post.id]
            items.append(DueItem(
                publication_id=publication.id, post_id=post.id, title=post.title or "Untitled post",
                brand_id=post.brand_id, brand_name=summary.brand_name,  # type: ignore[attr-defined]
                channel=publication.channel, status=publication.status,  # type: ignore[arg-type]
                scheduled_at=publication.scheduled_at, thumbnail=summary.thumbnail))  # type: ignore[attr-defined]
        timed = set(session.scalars(select(Publication.post_id).where(
            Publication.status != "cancelled", Publication.scheduled_at.is_not(None))))
        approved = session.scalars(select(Post.id).where(Post.status == "approved")).all()
    return DueToday(date=local.date().isoformat(), items=items,
                    unscheduled=sum(1 for post_id in approved if post_id not in timed))


def upcoming(ctx: TenantContext, start: dt.date | None = None, end: dt.date | None = None) -> list:
    """A229: scheduled publications from ``start`` (default today) to ``end`` (default six weeks on), earliest
    first, for the Calendar. "handed_over" says the posting service holds it."""
    from content0.contracts.posting import UpcomingItem

    begin = dt.datetime.combine(start or utc_now().date(), dt.time.min, tzinfo=dt.UTC)
    finish = dt.datetime.combine(end, dt.time.min, tzinfo=dt.UTC) if end else begin + dt.timedelta(weeks=6)
    if finish <= begin or finish - begin > dt.timedelta(days=400):
        raise ValidationFailed("Pick a range of at most 400 days, with the end after the start.")
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(Publication, Post).join(Post, Post.id == Publication.post_id)
            .where(Publication.status.in_(("scheduled", "publishing")), Publication.scheduled_at.is_not(None),
                   Publication.scheduled_at >= begin, Publication.scheduled_at < finish)
            .order_by(Publication.scheduled_at, Publication.id).limit(500)).all()
        return [UpcomingItem(publication_id=row.id, post_id=post.id, title=post.title or "Untitled post",
                             brand_id=post.brand_id, channel=row.channel, status=row.status,  # type: ignore[arg-type]
                             scheduled_at=row.scheduled_at, service=row.service if row.mode == "publisher" else None,
                             handed_over=row.service_state == "accepted" and bool(row.service_post_id))
                for row, post in rows]


# --- channel accounts --------------------------------------------------------------------------------------------

def _brand(session: Session, brand_id: str) -> Brand:
    brand = session.get(Brand, brand_id)
    if brand is None:
        raise NotFound("This brand does not exist.")
    return brand


def channel_accounts(ctx: TenantContext, brand_id: str) -> list[ChannelAccountView]:
    with tenant_session(ctx) as session:
        _brand(session, brand_id)
        rows = {row.channel: row for row in session.scalars(
            select(ChannelAccount).where(ChannelAccount.brand_id == brand_id))}
    return [_account_view(brand_id, channel, rows.get(channel)) for channel in CHANNELS]


def _account_view(brand_id: str, channel: str, row: ChannelAccount | None) -> ChannelAccountView:
    if row is None:
        return ChannelAccountView(brand_id=brand_id, channel=channel, handle="", page_url="",  # type: ignore[arg-type]
                                  mode="by_hand")
    return ChannelAccountView(brand_id=brand_id, channel=channel, handle=row.handle,  # type: ignore[arg-type]
                              page_url=row.page_url, mode=row.mode, service=row.service,  # type: ignore[arg-type]
                              account_id=row.external_account_id, account_name=row.account_name,
                              account_kind=row.account_kind, account_state=row.account_state,
                              account_reason=row.account_reason)


def set_channel_account(ctx: TenantContext, brand_id: str, channel: str,
                        body: ChannelAccountUpdate) -> list[ChannelAccountView]:
    require_role(ctx, "admin")
    if channel not in CHANNELS:
        raise NotFound("This channel does not exist.")
    if body.page_url:
        try:
            http_url(body.page_url)
        except ValueError as exc:
            raise ValidationFailed(str(exc)) from exc
    with tenant_session(ctx) as session:
        _brand(session, brand_id)
        row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == brand_id,
                                                          ChannelAccount.channel == channel))
        if row is None:
            row = ChannelAccount(brand_id=brand_id, channel=channel)
            session.add(row)
        if body.handle is not None:
            row.handle = body.handle.strip()
        if body.page_url is not None:
            row.page_url = body.page_url.strip()
        if body.mode is not None:
            row.mode = body.mode
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="channel_account.update", subject_type="brand",
                               subject_id=brand_id, data={"channel": channel, "mode": row.mode}))
    return channel_accounts(ctx, brand_id)


# --- the due tick and the hand-off -------------------------------------------------------------------------------

def _run(coro):  # noqa: ANN001, ANN202 - run a coroutine from the tick's thread
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result()


def process_due(ctx: TenantContext, now: dt.datetime | None = None) -> dict[str, int]:
    """Move every due publication on: to the publisher (connected, account mode ``publisher``, not more than 24 h
    late) or to ``ready_to_post``. Idempotent: a publication is handed over at most once per due time."""
    from content0.deps import get_deps
    from content0.posts.pack import build_pack
    from content0.providers.base import PublishRequest

    now = now or utc_now()
    publisher = get_deps().providers.publisher
    # a publisher that borrows a person's connection is asked per publication (state_for); others once
    connected = hasattr(publisher, "state_for") or publisher.state(ctx).state == "connected"
    can_post = publisher_channels(publisher)
    counts = {"ready": 0, "handed": 0, "published": 0, "failed": 0}
    with tenant_session(ctx) as session:
        due = session.scalars(select(Publication).where(
            Publication.status == "scheduled", Publication.scheduled_at.is_not(None),
            Publication.scheduled_at <= now).order_by(Publication.scheduled_at)).all()
        work: list[tuple[str, str, str, str, str | None, str, str | None]] = []
        for row in due:
            if row.next_attempt_at is not None and row.next_attempt_at > now:
                continue
            post = session.get(Post, row.post_id)
            account = session.scalar(select(ChannelAccount).where(
                ChannelAccount.brand_id == post.brand_id, ChannelAccount.channel == row.channel)) if post else None
            if account is not None and account.external_account_id and account.mode == "publisher" \
                    and getattr(publisher, "key", "none") == "zernio":
                continue                            # A224: the posting service holds it (handoff.sync)
            late = now - ensure_utc(row.scheduled_at) > LATE_LIMIT and row.attempts == 0
            who = acting_for(session, ctx, post) if post is not None else None
            if (connected and account is not None and account.mode == "publisher" and not late
                    and row.channel in can_post and post is not None
                    and (not hasattr(publisher, "state_for")
                         or publisher.state_for(ctx, who).state == "connected")):
                row.status, row.mode = "publishing", "publisher"
                work.append((row.id, row.post_id, row.channel, row.idempotency_key,
                             account.handle or account.page_url or None, post.title, who))
            else:
                row.status = "ready_to_post"
                counts["ready"] += 1
    for publication_id, post_id, channel, key, handle, title, who in work:
        counts["handed"] += 1
        try:
            pack = next(item for item in build_pack(ctx, post_id).channels if item.channel == channel)
            result = _run(publisher.publish(ctx, PublishRequest(
                publication_id=publication_id, post_id=post_id, account=handle, pack=pack, idempotency_key=key,
                title=title, on_behalf_of=who)))
        except Exception as exc:  # noqa: BLE001 - a hand-off failure never stops the tick
            from content0.providers.base import PublishResult

            result = PublishResult(status="failed", retryable=not isinstance(exc, (Conflict, StopIteration)),
                                   error=ErrorInfo(code="publish_failed", message=str(exc) or type(exc).__name__))
        _store_result(ctx, publication_id, result, now, counts)
        log.info("publish_handoff", publication_id=publication_id, channel=channel, publisher=publisher.key,
                 status=result.status, retryable=result.retryable,
                 error=result.error.code if result.error else None)
    return counts


def _store_result(ctx: TenantContext, publication_id: str, result, now: dt.datetime,  # noqa: ANN001
                  counts: dict[str, int], *, immediate: bool = False) -> None:
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is None:
            return
        post = session.get(Post, row.post_id)
        if result.status == "published" and result.url:
            row.status, row.url, row.external_id = "published", result.url, result.external_id
            row.published_at, row.published_by, row.error = result.published_at or now, "publisher", None
            if post is not None:
                _record_on_slot(session, post, row.channel, result.url)
                sync_post_status(session, ctx, post)
            counts["published"] += 1
            return
        row.attempts = (row.attempts or 0) + 1
        error = result.error or ErrorInfo(code="publish_failed", message="The publisher gave no live link.")
        row.error = error.model_dump(mode="json", exclude_none=True)
        if error.code in NOT_CONNECTED_CODES and not immediate:     # the pack is the fallback (A210)
            row.status = "ready_to_post"
        elif result.retryable and row.attempts <= MAX_RETRIES and not immediate:
            row.status = "scheduled"
            row.next_attempt_at = now + dt.timedelta(minutes=2 ** row.attempts)
        else:
            row.status = "failed"
            counts["failed"] += 1
