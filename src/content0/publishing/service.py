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
from collections.abc import Callable, Iterable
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
    PublicationNotice,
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
from content0.db.session import after_commit, tenant_session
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
BEING_PUBLISHED = "This post is being published right now."
ALREADY_OUT = "This post has already gone out. To post it again, first mark it as deleted, or add it as a new post."
UNCONFIRMED = ("Zernio has not confirmed that this post is off its schedule, so it may still go out. Try again in a "
               "minute.")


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


def cancel_pending(session: Session, ctx: TenantContext, post_id: str) -> int:
    """Cancel every unpublished publication of the post (a content change, or the post left approval). A copy that
    Zernio cannot be made to drop is named on the post and on the Calendar until it is gone (``notices``)."""
    from content0.publishing.handoff import may_be_held

    count, held = 0, []
    for row in _rows(session, post_id).values():
        if row.status in PENDING:
            row.status, row.next_attempt_at, row.error = "cancelled", None, None
            if may_be_held(row):
                row.service_state = "cancel_pending"      # A224: the service's copy goes too
                held.append(row.id)
            count += 1
    if held:
        after_commit(session, lambda: _cancel_held(ctx, held))
    return count


def _cancel_held(ctx: TenantContext, publication_ids: list[str]) -> None:
    """Right after the change is saved, so that the old version cannot go out meanwhile; the tick tries again."""
    from content0.publishing import handoff

    for publication_id in publication_ids:
        try:
            handoff.cancel_remote(ctx, publication_id, enforce_limit=False)
        except Exception as exc:  # noqa: BLE001 - the change itself is saved; the tick cancels
            log.warning("cancel_after_change_failed", publication_id=publication_id, error=type(exc).__name__)


def release(ctx: TenantContext, publication_id: str,
            then: Callable[[Session, Publication], None] | None = None, *, enforce_limit: bool = True) -> None:
    """Take the publication off the posting service's schedule and apply ``then`` in the same step, or refuse (409)
    when it is not certain that nothing goes out any more."""
    from content0.publishing import handoff

    outcome = handoff.cancel_remote(ctx, publication_id, enforce_limit=enforce_limit, then=then)
    if outcome == "live":
        raise Conflict("conflict", handoff.GONE_OUT)
    if outcome == "not_connected":
        raise Conflict("publisher_not_connected", f"Zernio holds this post. {handoff.CONNECT_AGAIN}")
    if outcome != "gone":
        raise Conflict("conflict", UNCONFIRMED)


def on_approved(session: Session, ctx: TenantContext, post: Post) -> None:
    """A190: a post made for a calendar slot is scheduled at the slot's time when it is approved; each channel that
    had a time before an edit keeps that time (A237). A time that has passed schedules nothing on a channel the
    posting service posts to: it would go out at once, unasked (A235)."""
    from content0.posts.upload import publish_at
    from content0.publishing.handoff import service_account

    slot = session.get(CalendarSlot, post.slot_id) if post.slot_id else None
    rows = _rows(session, post.id)
    for channel in _channels(post):
        before = rows.get(channel)
        at = before.scheduled_at if before is not None and before.status == "cancelled" else None
        at = at or publish_at(post) or (slot.starts_at if slot is not None else None)      # A205
        if at is None or (ensure_utc(at) <= utc_now() and service_account(session, post, channel) is not None):
            continue
        own = before is not None and before.status == "cancelled" and before.mode == "by_hand"
        row = _schedule_row(session, post, channel, at)
        if own and row.status == "scheduled":
            row.mode = "by_hand"                    # an approval never turns "I post it myself" into "Zernio does"
    sync_post_status(session, ctx, post)


def _schedule_row(session: Session, post: Post, channel: str, at: dt.datetime) -> Publication:
    """Give the channel this time. Not for a copy the service holds and keeps: that one moves there first."""
    from content0.publishing.handoff import _bump_key, may_be_held, service_account

    row = _row_for(session, post, channel)
    account = service_account(session, post, channel)
    if row.status == "published" or (row.status == "publishing" and row.service_state == "accepted"):
        return row                                      # out, or on its way out
    if may_be_held(row) and (row.status != "scheduled" or _other_account(row, account)):
        row.service_state = "cancel_pending"            # the earlier copy goes first, then this one gets a new key
    elif not may_be_held(row) and row.status in ("cancelled", "failed", "publishing"):
        _bump_key(row)                                  # a new hand-off after a cancel is a new post
    # what the person sees when they confirm the time: posted for them, or by themselves (A237)
    row.mode = "publisher" if account is not None else "by_hand"
    row.status, row.scheduled_at, row.error, row.next_attempt_at = "scheduled", ensure_utc(at), None, None
    row.attempts = 0
    return row


def _other_account(row: Publication, account: ChannelAccount | None) -> bool:
    """The service holds it for another page than the one picked now: whoever schedules it again means the new one."""
    return account is not None and row.service_account_id not in (None, account.external_account_id)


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
        said = notices(post, rows.values())
        status, brand_id = post.status, post.brand_id
    publisher = get_deps().providers.publisher
    state, channels = _publisher_for(ctx, publisher, brand_id)
    return PublishingState(
        post_id=post_id, post_status=status, publisher=state,  # type: ignore[arg-type]
        publisher_channels=sorted(channels),  # type: ignore[arg-type]
        publications=publications, suggested_at=slot.starts_at if slot is not None else None,
        warnings=_warnings(ctx, post_id) if status in POSTABLE else [], notices=said)


def notices(post: Post, rows: Iterable[Publication]) -> list[PublicationNotice]:
    """What someone must know although the post itself does not show it: an earlier version that is still on Zernio's
    schedule, or one that went out while the post was being changed (A237)."""
    found = []
    for row in rows:
        message, url = None, None
        code = (row.error or {}).get("code")
        if row.error and (row.status == "cancelled" or code in ("still_held", "held_elsewhere", "old_version")):
            message, url = row.error.get("message"), row.url
        elif row.status == "published" and post.status in ("draft", "in_review", "changes_requested"):
            message = "The earlier version of this post is out. Your changes since then are not on the page."
            url = row.url
        if message:
            found.append(PublicationNotice(channel=row.channel, message=message, url=url,  # type: ignore[arg-type]
                                           removable=code == "held_elsewhere"))
    return found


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
        if row.status == "publishing" and handoff.may_be_held(row):
            raise Conflict("conflict", BEING_PUBLISHED)
        if not _held(row) or _other_account(row, handoff.service_account(session, post, channel)):
            _schedule_row(session, post, channel, utc_now())
        publication_id = row.id
    outcome = handoff.submit(ctx, publication_id, publish_now=True)
    log.info("publish_now", publication_id=publication_id, channel=channel, outcome=outcome)
    if outcome == "old_out":
        raise Conflict("conflict", handoff.OLD_VERSION)
    return publishing_state(ctx, post_id)


def _held(row: Publication) -> bool:
    """On the service's schedule, confirmed: its time changes only when it changed there (A237)."""
    return row.status == "scheduled" and row.service_state == "accepted" and bool(row.service_post_id)


def _service_follow_up(ctx: TenantContext, post_id: str, channels: list[str], at: dt.datetime,
                       held: list[str]) -> None:
    """After scheduling: move the copies the posting service holds (``held``) and hand it the others. One that fails
    does not stop the others; the first problem is raised at the end."""
    from content0.posts.upload import set_publish_at
    from content0.publishing import handoff

    problem: Conflict | None = None
    for publication_id in held:
        try:
            handoff.reschedule_remote(ctx, publication_id, at)
        except Conflict as exc:
            problem = problem or exc
    with tenant_session(ctx) as session:
        new = [row.id for channel, row in _rows(session, post_id).items()
               if channel in channels and row.id not in held and row.status == "scheduled"
               and handoff.uses_service(session, row)]
    for publication_id in new:
        try:
            if handoff.submit(ctx, publication_id) == "old_out":
                problem = problem or Conflict("conflict", handoff.OLD_VERSION)
        except Conflict as exc:
            problem = problem or exc
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        if problem is None and set(channels) >= {channel for channel in _channels(post)
                                                 if channel not in _published_channels(session, post_id)}:
            set_publish_at(post, ensure_utc(at))        # one time for the whole post; else each channel has its own
        sync_post_status(session, ctx, post)
    if problem is not None:
        raise problem


def _published_channels(session: Session, post_id: str) -> set[str]:
    return {channel for channel, row in _rows(session, post_id).items() if row.status == "published"}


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
        held = _schedule_channels(session, ctx, post, channels, body.at)
    _service_follow_up(ctx, post_id, channels, body.at, held)
    return publishing_state(ctx, post_id)


def _schedule_channels(session: Session, ctx: TenantContext, post: Post, channels: list[str],
                       at: dt.datetime) -> list[str]:
    """Give the channels this time. Returns the publications the posting service holds: those keep their time until
    it is changed there (``_service_follow_up``)."""
    from content0.publishing.handoff import may_be_held, service_account

    rows = {channel: row for channel, row in _rows(session, post.id).items() if channel in channels}
    if any(row.status == "publishing" and may_be_held(row) for row in rows.values()):
        raise Conflict("conflict", BEING_PUBLISHED)
    if set(channels) <= _published_channels(session, post.id):
        raise Conflict("conflict", ALREADY_OUT)
    held = [row.id for channel, row in rows.items()
            if _held(row) and not _other_account(row, service_account(session, post, channel))]
    if ensure_utc(at) <= utc_now() and (any(may_be_held(row) for row in rows.values())
                                        or any(service_account(session, post, item) for item in channels)):
        raise ValidationFailed(PAST)              # the posting service would post it at once
    for channel in channels:
        if channel not in rows or rows[channel].id not in held:
            _schedule_row(session, post, channel, at)
    _audit(session, ctx, "post.scheduled", post.id, {"at": at.isoformat(), "channels": channels})
    sync_post_status(session, ctx, post)
    return held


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
        held = _schedule_channels(session, ctx, post, channels, body.at)
    _service_follow_up(ctx, post_id, channels, body.at, held)
    return publishing_state(ctx, post_id)


def unschedule(ctx: TenantContext, post_id: str) -> PublishingState:
    from content0.posts.upload import set_publish_at

    def free(_session: Session, row: Publication) -> None:
        if row.status in PENDING:
            row.scheduled_at, row.next_attempt_at, row.error = None, None, None
            row.status = "ready_to_post"

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        _require_postable(_post(session, post_id))
        waiting = [row.id for row in _rows(session, post_id).values() if row.status in PENDING]
    problem: Conflict | None = None
    for publication_id in waiting:                  # A224: cancel the service's copy first (refused when too late)
        try:
            release(ctx, publication_id, free)
        except Conflict as exc:
            problem = problem or exc
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        if problem is None:
            set_publish_at(post, None)
            _audit(session, ctx, "post.unscheduled", post_id, {})
        sync_post_status(session, ctx, post)
    if problem is not None:
        raise problem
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
    from content0.publishing import handoff

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _rows(session, _post(session, post_id).id).get(channel)
        leftover = row.id if row is not None and row.service_state == "cancel_pending" else None
    if leftover:
        handoff.cancel_remote(ctx, leftover, enforce_limit=False)
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _require_postable(post)
        _require_channel(post, channel)
        row = _row_for(session, post, channel)
        code = (row.error or {}).get("code")
        by_service = row.status == "publishing" and code in ("no_link", "old_no_link")
        if handoff.may_be_held(row) and row.status != "published" and not by_service:
            raise Conflict("conflict", "Zernio holds this post and will publish it. Cancel the schedule first if you "
                                       "post it by hand.")
        row.status, row.url, row.error, row.next_attempt_at = "published", body.url, None, None
        row.published_at = body.published_at or utc_now()
        row.published_by = "publisher" if by_service else ctx.actor.sub
        if code == "old_no_link":
            row.error = handoff._error("old_version", handoff.OLD_VERSION)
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
    """A failed hand-off is tried again at the next tick, with a fresh round of retries; one the posting service took
    and could not publish is dropped there first (or found to be out after all) and sent again now, as a new post."""
    from content0.publishing import handoff

    def again(session: Session, row: Publication) -> None:
        if row.status == "failed":
            row.status, row.attempts, row.error = "scheduled", 0, None
            row.scheduled_at, row.next_attempt_at = utc_now(), None
            if handoff.uses_service(session, row):
                row.mode = "publisher"

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _publication(session, publication_id)
        if row.status != "failed":
            raise Conflict("conflict", "Only a failed publication can be retried.")
        post_id, held = row.post_id, handoff.may_be_held(row)
    release(ctx, publication_id, again, enforce_limit=False)
    if held:
        handoff.submit(ctx, publication_id, publish_now=True)
    return publishing_state(ctx, post_id)


def confirm_removed(ctx: TenantContext, post_id: str, channel: str) -> PublishingState:
    """A237: the person deleted Zernio's copy there themselves, where content0 cannot look (its account is not
    connected any more). Asked first all the same; a copy that is in reach is removed and nobody's word is needed."""
    from content0.publishing import handoff

    def freed(_session: Session, row: Publication) -> None:
        if not replaced and row.status in PENDING:      # nothing newer waits for it: back to "ready to post"
            row.status, row.scheduled_at, row.error, row.next_attempt_at = "ready_to_post", None, None, None

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _rows(session, _post(session, post_id).id).get(channel)
        if row is None or row.status == "published" or not handoff.may_be_held(row):
            raise Conflict("conflict", "Zernio holds nothing of this post that content0 knows of.")
        publication_id, replaced = row.id, row.service_state == "cancel_pending"
    try:
        release(ctx, publication_id, freed, enforce_limit=False)
    except Conflict as exc:
        if exc.code != "publisher_not_connected":
            raise
        with tenant_session(ctx) as session:
            row = _publication(session, publication_id)
            handoff.free(row)
            freed(session, row)
    with tenant_session(ctx) as session:
        post = _post(session, post_id)
        _audit(session, ctx, "publication.removed_in_service", post_id, {"channel": channel})
        sync_post_status(session, ctx, post)
    handoff.submit(ctx, publication_id)                 # a newer version that waited for this
    return publishing_state(ctx, post_id)


def by_hand(ctx: TenantContext, publication_id: str) -> PublishingState:
    """"Post by hand instead": the publication waits for a person and the publisher is never called for it."""
    from content0.publishing import handoff

    def to_person(_session: Session, row: Publication) -> None:
        if row.status in PENDING:
            row.status, row.mode, row.error, row.next_attempt_at = "ready_to_post", "by_hand", None, None

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _publication(session, publication_id)
        if row.status not in PENDING:
            raise Conflict("conflict", "This publication is not waiting to be posted.")
        post_id = row.post_id
        refused = row.status == "failed" and row.service_state == "accepted"     # it said no: nothing goes out
    try:
        release(ctx, publication_id, to_person, enforce_limit=not refused)
    except Conflict as exc:
        if not (refused and exc.code == "publisher_not_connected"):
            raise
        with tenant_session(ctx) as session:        # nobody can ask Zernio, and what it has did not go out
            row = _publication(session, publication_id)
            handoff.free(row)
            to_person(session, row)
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
    from content0.publishing.handoff import may_be_held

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
            service = getattr(publisher, "key", "none") == "zernio"
            if may_be_held(row) or (service and row.mode == "publisher" and account is not None
                                    and account.external_account_id and account.mode == "publisher"):
                continue                            # A224: the posting service holds it, or gets it (handoff.sync)
            late = now - ensure_utc(row.scheduled_at) > LATE_LIMIT and row.attempts == 0
            who = acting_for(session, ctx, post) if post is not None else None
            if (connected and not service and account is not None and account.mode == "publisher" and not late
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
