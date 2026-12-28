"""The hand-off of a publication to the connected posting service (A224, A225, A226).

State on the publication (``service_state``):

    none ──submit──> submitting ──answer──> accepted ──(Zernio posts it)──> status published / failed
                         │
                         └─timeout / 5xx / 409 idempotency_conflict──> unknown
    unknown or stale submitting ──reconcile: GET /posts?externalId=<key>──> accepted (adopted) or none (resend)
    any but none ──cancel──> cancel_pending ──DELETE──> none (a new key: the next hand-off is a new post on purpose)

Never twice (A225, A237): the key goes out as ``Idempotency-Key`` and ``externalId``; nothing is sent again from
``submitting`` or ``unknown`` before the service has been asked whether the post already exists, and a new version is
only sent once the service holds no earlier one. The key changes only then, since it is how an earlier copy is found.

Scheduling is option (b): a scheduled publication is handed over at once with ``scheduledFor``; Zernio posts it at
the time even if content0 is down. Status comes back by webhook, with polling on the tick as the fallback.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from content0.clock import ensure_utc, utc_now
from content0.contracts.base import ErrorInfo
from content0.db.models import ChannelAccount, Post, Publication, WebhookEvent
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.logging import get_logger
from content0.providers.posting.base import MediaRef, ServiceError, ServicePost, ServicePostRequest
from content0.tenancy.context import TenantContext, is_tenant_slug, system_context

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = get_logger(__name__)

STALE_SUBMIT = dt.timedelta(minutes=2)      # a "submitting" row older than this lost its answer
CANCEL_LIMIT = dt.timedelta(minutes=2)      # Zernio picks due posts every minute: too late to cancel inside this
POLL_EVERY = dt.timedelta(minutes=5)
LATE_LIMIT = dt.timedelta(hours=24)
MAX_RETRIES = 3
MEDIA_LIMIT = {"linkedin": 20, "x": 4, "instagram": 10}
NO_SERVICE = ("No posting service is connected for this brand. Post from the ready-to-post pack and mark the post "
              "as published.")
CONNECT_AGAIN = ("The Zernio account it was scheduled with is not connected any more: connect it again on Connections, "
                 "or delete the post in Zernio and say so on the post's page.")
STILL_HELD = ("An earlier version of this post is still on Zernio's schedule and may go out. content0 keeps trying to "
              "remove it; to be sure, delete it in Zernio.")
HELD_ELSEWHERE = "An earlier version of this post may still be on Zernio's schedule and go out."
NOT_VISIBLE = ("Zernio has this post, but content0 cannot see there whether it went out. Check Zernio on Connections.")
UNCONFIRMED_MOVE = ("Zernio did not answer clearly, so it is not certain when this post goes out. content0 asks again "
                    "every minute.")
GONE_OUT = "This post has already gone out."
OLD_VERSION = ("The version Zernio already had went out before it could be replaced. What was changed since is not on "
               "the page.")
NO_LINK = ("Zernio says this post is out but has given no link yet. content0 keeps asking; you can also paste the link "
           "yourself.")


@dataclass
class _Target:
    publication_id: str
    post_id: str
    brand_id: str
    channel: str
    key: str
    scheduled_at: dt.datetime | None
    account_id: str
    account_urn: str | None
    title: str
    status: str
    service_state: str
    service_post_id: str | None
    attempts: int


def _run(coro):  # noqa: ANN001, ANN202
    from content0.publishing.service import _run as run

    return run(coro)


def service_account(session, post: Post, channel: str) -> ChannelAccount | None:  # noqa: ANN001
    """The brand's picked posting-service account for this channel, when its mode is "through the publisher"."""
    row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == post.brand_id,
                                                      ChannelAccount.channel == channel))
    if row is None or not row.external_account_id or row.mode != "publisher":
        return None
    return row


def uses_service(session, row: Publication) -> bool:  # noqa: ANN001
    post = session.get(Post, row.post_id)
    return post is not None and service_account(session, post, row.channel) is not None


def may_be_held(row: Publication) -> bool:
    """The service holds a copy of this publication, or may (no clear answer yet, or a cancel still to send)."""
    return (row.service_state or "none") != "none"


def _bump_key(row: Publication) -> None:
    attempt = int(row.idempotency_key.rsplit(":", 1)[-1]) + 1 if ":" in row.idempotency_key else 2
    row.idempotency_key = f"{row.id}:{attempt}"


def free(row: Publication) -> None:
    """The service holds nothing of this publication any more: whatever is sent next is a new post, with a new key."""
    row.service_state, row.service_post_id = "none", None
    _bump_key(row)
    if (row.error or {}).get("code") in ("still_held", "held_elsewhere", "unconfirmed"):
        row.error = None


def _error(code: str, message: str) -> dict:
    return ErrorInfo(code=code, message=message).model_dump(mode="json", exclude_none=True)


def _target(session, ctx: TenantContext, publication_id: str, *,  # noqa: ANN001
            lock: bool = False) -> tuple[Publication, _Target | None]:
    row = session.get(Publication, publication_id, with_for_update=lock)
    if row is None:
        raise NotFound("This publication does not exist.")
    post = session.get(Post, row.post_id)
    account = service_account(session, post, row.channel) if post is not None else None
    if post is None or account is None:
        return row, None
    return row, _Target(publication_id=row.id, post_id=post.id, brand_id=post.brand_id, channel=row.channel,
                        key=row.idempotency_key, scheduled_at=row.scheduled_at, account_id=account.external_account_id,
                        account_urn=account.account_urn, title=post.title or "", status=row.status,
                        service_state=row.service_state or "none", service_post_id=row.service_post_id,
                        attempts=row.attempts or 0)


# --- applying what the service says --------------------------------------------------------------------------------

def apply_remote(session, ctx: TenantContext, row: Publication, remote: ServicePost) -> None:  # noqa: ANN001
    """Bring the publication in line with the service's post (answer, poll or webhook)."""
    from content0.publishing.service import _record_on_slot, sync_post_status

    now = utc_now()
    post = session.get(Post, row.post_id)
    row.service_post_id = remote.id or row.service_post_id
    row.service_account_id = remote.account_id or row.service_account_id
    row.service_synced_at = now
    status = remote.status
    if row.service_state == "cancel_pending" and status != "published":
        if status == "cancelled":                     # gone there; what the person asked for since stays
            free(row)
        return
    # it was to be replaced or withdrawn, and went out first: never shown as if the latest version were on the page
    outdated = row.service_state == "cancel_pending" or (row.error or {}).get("code") == "old_no_link"
    if status == "published" and remote.url:
        row.service_state = "accepted"
        row.status, row.url, row.external_id = "published", remote.url, remote.platform_post_id
        row.published_at, row.published_by = remote.published_at or now, "publisher"
        row.error = _error("old_version", OLD_VERSION) if outdated else None
        row.next_attempt_at = None
        if post is not None:
            _record_on_slot(session, post, row.channel, remote.url)
            sync_post_status(session, ctx, post)
        return
    if status in ("failed", "partial"):
        row.service_state = "accepted"
        row.status = "failed"
        row.error = _error(f"service_{remote.error_code or 'failed'}",
                           remote.error_message or "Zernio could not publish this post.")
        if remote.error_code == "auth_expired" and post is not None:
            _mark_account(session, post.brand_id, row.channel, "needs_reconnect",
                          "The login expired. Reconnect this account in Zernio.")
        if post is not None:
            sync_post_status(session, ctx, post)
        return
    if status == "cancelled":
        if row.status != "cancelled":                 # cancelled in Zernio, not by content0: a person posts
            row.status, row.mode = "ready_to_post", "by_hand"
            row.error = _error("service_cancelled", "The post was cancelled in Zernio. Post it from the pack, or "
                                                    "schedule it again.")
        free(row)
        if post is not None:
            sync_post_status(session, ctx, post)
        return
    row.service_state = "accepted"
    row.mode = "publisher"
    if status in ("publishing", "published"):          # published without a link: asked again until it is there
        row.status = "publishing"
        row.error = _error("old_no_link", f"{OLD_VERSION} {NO_LINK}") if outdated else \
            _error("no_link", NO_LINK) if status == "published" else None
    elif status in ("scheduled", "pending_approval", "draft") and row.status not in ("published",):
        row.status = "scheduled"
        if remote.scheduled_for is not None:
            row.scheduled_at = remote.scheduled_for     # moved in Zernio: follow it
        row.error = None
    if post is not None:
        sync_post_status(session, ctx, post)


def _mark_account(session, brand_id: str, channel: str, state: str, reason: str) -> None:  # noqa: ANN001
    row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == brand_id,
                                                      ChannelAccount.channel == channel))
    if row is not None:
        row.account_state, row.account_reason = state, reason


# --- the hand-off ------------------------------------------------------------------------------------------------

def _media(ctx: TenantContext, service, post_id: str, channel: str) -> tuple[list[MediaRef], str | None, str]:  # noqa: ANN001
    """Upload the pack's files for this channel (in posting order) and return them as media, the document title
    and the caption."""
    from content0.deps import get_deps
    from content0.posts.pack import build_pack

    pack = next((item for item in build_pack(ctx, post_id).channels if item.channel == channel), None)
    if pack is None:
        raise Conflict("conflict", "This post is not made for that channel.")
    files = sorted(pack.files, key=lambda item: item.index)
    documents = [item for item in files if item.role == "document"]
    videos = [item for item in files if item.role == "video"]
    images = [item for item in files if item.role in ("image", "slide")]
    if channel == "linkedin" and documents:
        chosen, kind = documents[:1], "document"
    elif videos:
        chosen, kind = videos[:1], "video"
    else:
        chosen, kind = images[:MEDIA_LIMIT.get(channel, 4)], "image"
    store = get_deps().files
    media: list[MediaRef] = []
    for item in chosen:
        url = _run(service.upload(item.name, item.file.mime, store.read(ctx, item.file.id)))
        media.append(MediaRef(type=kind, url=url, title=None))   # type: ignore[arg-type]
    return media, (pack.label if documents else None), pack.caption


def _wanted(row: Publication, target: _Target | None, publish_now: bool) -> bool:
    """A person still wants this to go out through the service, at a time they named (never "no time" = at once)."""
    return target is not None and row.status in ("scheduled", "publishing") and row.mode == "publisher" \
        and (publish_now or row.scheduled_at is not None)


def submit(ctx: TenantContext, publication_id: str, *, publish_now: bool = False,
           now: dt.datetime | None = None) -> str:
    """Hand one publication to the posting service, at most once. Returns what happened: ``accepted``, ``published``,
    ``unknown`` (no clear answer; the tick reconciles), ``waiting`` (an earlier version is still to be removed there;
    the tick tries again), ``old_out`` (that earlier version went out instead), ``in_progress`` (another
    request is handing it over; it uses the latest time), ``retry``,
    ``failed``, ``fallback`` (no service: ready to post) or ``skipped`` (no longer wanted)."""
    from content0.publishing import posting

    now = now or utc_now()
    with tenant_session(ctx) as session:
        row, target = _target(session, ctx, publication_id)
        if not _wanted(row, target, publish_now):
            return "skipped"
    if target.service_state == "cancel_pending" \
            and cancel_remote(ctx, publication_id, now=now, enforce_limit=False) != "gone":
        return _waiting(ctx, publication_id)
    resolved = posting.resolve(ctx, target.brand_id)

    # Take it, in one step: only what is still wanted, and one hand-off at a time.
    with tenant_session(ctx) as session:
        row, target = _target(session, ctx, publication_id, lock=True)
        if not _wanted(row, target, publish_now) or target.service_state == "cancel_pending":
            return "skipped"
        state = target.service_state
        if state == "none" and not publish_now and target.attempts == 0 \
                and now - ensure_utc(target.scheduled_at) > LATE_LIMIT:
            row.status, row.mode = "ready_to_post", "by_hand"      # A61: more than a day late waits for a person
            row.error = _error("too_late", "This post is more than a day late; post it by hand or schedule it "
                                           "again.")
            return "fallback"
        if resolved is None:
            if state != "none":                                    # it may be there: never forget that
                row.error = _error("unconfirmed", NOT_VISIBLE)
                return "waiting"
            row.status, row.mode = "ready_to_post", "by_hand"
            row.error = _error("publisher_not_connected", NO_SERVICE)
            return "fallback"
        held = state == "accepted" and bool(target.service_post_id)
        if held and not publish_now:
            return "accepted"
        if state == "submitting" and _in_flight(row, now):
            return "in_progress"
        if not held:
            row.service_state, row.submitted_at, row.service = "submitting", now, resolved.name
            row.service_account_id = target.account_id
            if publish_now:
                row.status = "publishing"
    service = resolved.service
    if held:
        return _move(ctx, publication_id, service, target.service_post_id, now, publish_now=True)

    # Reconcile before anything is sent again (A225).
    if state in ("submitting", "unknown", "accepted"):
        try:
            found = _run(service.find_by_key(target.key))
        except ServiceError as exc:
            _note_retry(ctx, publication_id, exc, now, target.key)
            return "unknown"
        if found is not None and found.status != "cancelled":
            log.info("handoff_adopted", publication_id=publication_id, service=resolved.name)
            return _settle(ctx, publication_id, service, found, target.key, now, publish_now=publish_now)

    try:
        media, document_title, caption = _media(ctx, service, target.post_id, target.channel)
    except ServiceError as exc:                       # an upload; no post was asked for yet
        return _refused(ctx, publication_id, exc, now, target.key)
    except Exception as exc:  # noqa: BLE001 - a missing file, say: told to the person, never stuck without a word
        log.warning("handoff_files_failed", publication_id=publication_id, error=type(exc).__name__)
        reason = exc.message if isinstance(exc, Conflict) else "content0 could not read this post's files."
        return _refused(ctx, publication_id, ServiceError("files", reason, retryable=True), now, target.key)
    with tenant_session(ctx) as session:              # uploads take a while: is it still wanted, and for when?
        row = session.get(Publication, publication_id, with_for_update=True)
        if _withdrawn(row, target.key) or (row.scheduled_at is None and not publish_now):
            if row is not None and row.idempotency_key == target.key:
                free(row)                             # nothing was sent, so nothing is there to remove
            return "skipped"
        row.submitted_at = max(now, utc_now())
        at = row.scheduled_at
    due = publish_now or ensure_utc(at) <= now
    request = ServicePostRequest(
        channel=target.channel, account_id=target.account_id, caption=caption, media=media, key=target.key,
        publish_now=due, scheduled_for=None if due else at, account_urn=target.account_urn,
        title=target.title, document_title=document_title,
        metadata={"content0_tenant": ctx.tenant, "content0_publication": publication_id, "content0_key": target.key})
    try:
        remote = _run(service.create_post(request))
    except ServiceError as exc:
        if exc.unclear:
            _note_retry(ctx, publication_id, exc, now, target.key)
            log.info("handoff_unclear", publication_id=publication_id, error=exc.code)
            return "unknown"
        return _refused(ctx, publication_id, exc, now, target.key)
    return _settle(ctx, publication_id, service, remote, target.key, now, publish_now=due)


def _in_flight(row: Publication, now: dt.datetime) -> bool:
    """The request that sends it may still be running, so "not found there" proves nothing yet."""
    return row.submitted_at is not None and now - ensure_utc(row.submitted_at) < STALE_SUBMIT


def _withdrawn(row: Publication | None, key: str) -> bool:
    """The version sent under ``key`` is no longer wanted: edited, cancelled or deleted since."""
    return row is None or row.idempotency_key != key or row.status not in ("scheduled", "publishing") \
        or (row.service_state or "none") in ("none", "cancel_pending")


def _settle(ctx: TenantContext, publication_id: str, service, remote: ServicePost, key: str,  # noqa: ANN001
            now: dt.datetime, *, publish_now: bool) -> str:
    """The service has the post: the publication follows it, unless the person changed their mind meanwhile. They
    withdrew it: it goes again. They moved it: it moves there too."""
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        withdrawn = _withdrawn(row, key)
        result, wanted = "skipped", None
        if not withdrawn:
            wanted = row.scheduled_at                 # as of now, not as of when the hand-off began
            row.attempts, row.next_attempt_at = 0, None
            apply_remote(session, ctx, row, remote)
            result = row.status if row.status in ("published", "failed") else "accepted"
    log.info("handoff_done", publication_id=publication_id, result=result)
    if withdrawn:
        _remove_withdrawn(ctx, publication_id, service, remote.id, key)
        return "skipped"
    if remote.status != "scheduled" or remote.scheduled_for is None:
        return result
    at = now if publish_now or wanted is None else ensure_utc(wanted)
    if _same_time(remote.scheduled_for, at):
        return result
    try:
        return _move(ctx, publication_id, service, remote.id, at, publish_now=at <= now)
    except Conflict as exc:                           # nobody may be looking: the publication says so too
        _note(ctx, publication_id, "not_moved", exc.message, post_id=remote.id)
        raise


def _remove_withdrawn(ctx: TenantContext, publication_id: str, service, remote_id: str,  # noqa: ANN001
                      key: str) -> None:
    try:
        _run(service.delete_post(remote_id))
        removed = True
    except ServiceError as exc:
        removed = False
        log.warning("handoff_withdrawn_not_removed", publication_id=publication_id, service_post_id=remote_id,
                    error=exc.code)
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None or row.idempotency_key != key:
            return                                    # deleted, or a newer version is on its way
        if removed:
            free(row)
        else:
            row.service_state, row.service_post_id = "cancel_pending", remote_id
            row.error = _error("still_held", STILL_HELD)


def _waiting(ctx: TenantContext, publication_id: str) -> str:
    """The earlier version is not off the service's schedule yet (``cancel_remote`` noted why), so this one waits."""
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is None or row.status == "published":  # the earlier version went out before it could be removed
            return "old_out" if row is not None else "skipped"
        if row.status == "publishing" and row.service_state == "cancel_pending":
            row.status = "scheduled"
    return "waiting"


def _note(ctx: TenantContext, publication_id: str, code: str, message: str, *, post_id: str | None = None) -> None:
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is not None and (post_id is None or row.service_post_id == post_id) and row.status != "published":
            row.error = _error(code, message)


def _same_time(one: dt.datetime | None, other: dt.datetime | None) -> bool:
    return one is not None and other is not None \
        and abs(ensure_utc(one) - ensure_utc(other)) < dt.timedelta(minutes=1)


def _move(ctx: TenantContext, publication_id: str, service, post_id: str, at: dt.datetime, *,  # noqa: ANN001
          publish_now: bool = False) -> str:
    """Change the time of the copy the service holds (a time that has come publishes at once). The publication then
    shows what the service has, which is read back after a lost answer or a refusal. Raises ``Conflict`` in words when
    that is not what was asked for."""
    refusal: ServiceError | None = None
    try:
        remote = _run(service.reschedule(post_id, at))
    except ServiceError as exc:
        refusal = exc
        try:
            remote = _run(service.get_post(post_id))
        except ServiceError:
            remote = None
        if remote is None:                            # the tick asks again
            _note(ctx, publication_id, "unconfirmed", UNCONFIRMED_MOVE, post_id=post_id)
            raise Conflict("service_error", UNCONFIRMED_MOVE if exc.unclear else
                           f"The post was not moved: {exc.message}") from exc
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None or row.service_post_id != post_id or row.service_state != "accepted":
            raise Conflict("conflict", "This post was changed meanwhile. Reload the page and look again.")
        if refusal is None and remote.scheduled_for is None and remote.status == "scheduled":
            row.scheduled_at = ensure_utc(at)
        apply_remote(session, ctx, row, remote)
        status, shown = row.status, row.scheduled_at
    if publish_now and status in ("published", "publishing"):
        return "published" if status == "published" else "accepted"
    if status == "scheduled" and _same_time(shown, at):
        return "accepted"
    if status in ("published", "publishing"):
        raise Conflict("conflict", GONE_OUT)
    raise Conflict("service_error", "The post was not moved: "
                                    f"{refusal.message if refusal else 'Zernio kept its earlier time.'}")


def _note_retry(ctx: TenantContext, publication_id: str, exc: ServiceError, now: dt.datetime, key: str) -> None:
    """No clear answer: it may be there. The tick looks it up."""
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None or row.idempotency_key != key:
            return
        if _withdrawn(row, key):                      # the tick looks it up and removes it
            row.service_state = "cancel_pending"
            row.error = _error("still_held", STILL_HELD)
            return
        row.service_state = "unknown"
        row.attempts = (row.attempts or 0) + 1
        wait = dt.timedelta(seconds=exc.retry_after) if exc.retry_after else dt.timedelta(minutes=2 ** row.attempts)
        row.next_attempt_at = now + wait
        row.error = _error(exc.code, exc.message)
        if row.status == "publishing" and row.attempts > MAX_RETRIES * 2:
            row.status = "failed"


def _refused(ctx: TenantContext, publication_id: str, exc: ServiceError, now: dt.datetime, key: str) -> str:
    """A clear "no": nothing was created. Retry later when it can help, else failed with the reason."""
    from content0.publishing.service import sync_post_status

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if _withdrawn(row, key):                      # edited, cancelled or deleted meanwhile
            if row is not None and row.idempotency_key == key:
                free(row)
            return "skipped"
        post = session.get(Post, row.post_id)
        row.service_state = "none"
        row.attempts = (row.attempts or 0) + 1
        row.error = _error(exc.code, exc.message)
        if exc.code == "needs_reconnect" and post is not None:
            _mark_account(session, post.brand_id, row.channel, "needs_reconnect", exc.message)
        if exc.retryable and row.attempts <= MAX_RETRIES:
            row.status = "scheduled"
            row.scheduled_at = row.scheduled_at or now
            row.next_attempt_at = now + dt.timedelta(minutes=2 ** row.attempts)
            return "retry"
        row.status, row.next_attempt_at = "failed", None
        if post is not None:
            sync_post_status(session, ctx, post)
    log.info("handoff_refused", publication_id=publication_id, error=exc.code)
    return "failed"


# --- cancel and reschedule ---------------------------------------------------------------------------------------

def cancel_remote(ctx: TenantContext, publication_id: str, *, now: dt.datetime | None = None,
                  enforce_limit: bool = True, then: Callable[[Session, Publication], None] | None = None) -> str:
    """Make sure the service holds no copy of this publication that can still go out, also one it never confirmed
    (looked up by its key). Returns

    - ``gone``: nothing remains there. ``then(session, row)`` was applied in the same step, so that the tick never
      sees a publication that is free again but not yet changed as the person asked;
    - ``live``: it has gone out, or is going out right now; the publication says so;
    - ``unsure``: no certain answer yet, ask again;
    - ``not_connected``: the Zernio account that holds it cannot be asked."""
    from content0.publishing import posting

    now = now or utc_now()
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None or not may_be_held(row):
            if row is not None and then is not None:
                then(session, row)
            return "gone"
        post = session.get(Post, row.post_id)
        at = ensure_utc(row.scheduled_at) if row.scheduled_at is not None else None
        if enforce_limit and row.status == "scheduled" and at is not None and now <= at < now + CANCEL_LIMIT:
            raise Conflict("conflict", "This post goes out within 2 minutes and can no longer be cancelled.")
        post_id, key, brand_id = row.service_post_id, row.idempotency_key, post.brand_id if post is not None else None
        account_id, in_flight = row.service_account_id, _in_flight(row, now)
    resolved = posting.resolve(ctx, brand_id)
    if resolved is None:
        return _still_there(ctx, publication_id, key, "not_connected")
    service = resolved.service
    try:
        found = None
        if post_id is None:
            found = _run(service.find_by_key(key))
            if found is None and in_flight:
                return _still_there(ctx, publication_id, key, "unsure")
            post_id = found.id if found is not None and found.status != "cancelled" else None
        gone_out = found is not None and found.status in ("published", "publishing")
        existed = not gone_out and post_id is not None and _run(service.delete_post(post_id))
        if not existed and not gone_out and not _reaches(service, account_id):
            return _still_there(ctx, publication_id, key, "not_connected")     # another Zernio account's key
    except ServiceError as exc:                       # also Zernio's "no" for a post that has gone out
        log.warning("handoff_cancel_failed", publication_id=publication_id, error=exc.code)
        try:
            found = _run(service.get_post(post_id)) if post_id is not None else None
        except ServiceError:
            found = None
        if found is None or found.status not in ("published", "publishing"):
            return _still_there(ctx, publication_id, key, "unsure")
        gone_out = True
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None:
            return "gone"
        if gone_out:
            if row.idempotency_key == key:
                row.service_post_id = found.id
                apply_remote(session, ctx, row, found)
            return "live"
        if row.idempotency_key == key:
            free(row)
        elif may_be_held(row):
            return "unsure"                           # a newer version was handed over meanwhile: that one stays
        if then is not None:
            then(session, row)
    return "gone"


def _still_there(ctx: TenantContext, publication_id: str, key: str, outcome: str) -> str:
    """A copy that was to be removed is still on the service's schedule: say so on the publication."""
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is not None and row.idempotency_key == key and row.service_state == "cancel_pending":
            row.error = _error("still_held", STILL_HELD) if outcome == "unsure" else \
                _error("held_elsewhere", f"{HELD_ELSEWHERE} {CONNECT_AGAIN}")
    return outcome


def _reaches(service, account_id: str | None) -> bool:  # noqa: ANN001
    """The saved key belongs to the Zernio account this post went to, so "no such post" there means it is gone."""
    return account_id is None or any(item.id == account_id for item in _run(service.list_accounts()))


def reschedule_remote(ctx: TenantContext, publication_id: str, at: dt.datetime) -> None:
    """Move the copy the service holds; the publication's time follows its answer. Refused when the service cannot be
    asked or says no: content0 never shows a time the service does not have (A237)."""
    from content0.publishing import posting

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        post = session.get(Post, row.post_id) if row is not None else None
        if row is None or post is None:
            raise NotFound("This publication does not exist.")
        post_id, brand_id = row.service_post_id, post.brand_id
    resolved = posting.resolve(ctx, brand_id) if post_id else None
    if resolved is None:
        raise Conflict("publisher_not_connected", "Zernio holds this post at its earlier time, and Zernio is not "
                                                  "connected any more. Connect it again, or move the post in Zernio.")
    _move(ctx, publication_id, resolved.service, post_id, at)


# --- the tick ----------------------------------------------------------------------------------------------------

def sync(ctx: TenantContext, now: dt.datetime | None = None) -> dict[str, int]:
    """Send pending cancels; hand over scheduled publications not yet with the service (approvals, earlier
    failures); reconcile unclear hand-offs; poll the service for due ones (the webhook fallback)."""
    now = now or utc_now()
    counts = {"cancelled": 0, "submitted": 0, "reconciled": 0, "polled": 0}

    def cancel(ids: list[str]) -> None:
        for publication_id in ids:
            try:
                gone = cancel_remote(ctx, publication_id, now=now, enforce_limit=False) == "gone"
            except Exception as exc:  # noqa: BLE001 - one publication never stops the tick
                log.warning("handoff_tick_failed", publication_id=publication_id, error=type(exc).__name__)
                continue
            counts["cancelled"] += int(gone)

    with tenant_session(ctx) as session:
        cancels = list(session.scalars(select(Publication.id).where(Publication.service_state == "cancel_pending")))
    cancel(cancels)                                 # first, so that a newer version can follow in the same tick
    unpicked = []
    with tenant_session(ctx) as session:
        pending = []
        for row in session.scalars(select(Publication).where(
                Publication.status.in_(("scheduled", "publishing")),
                Publication.service_state.in_(("none", "submitting", "unknown")))):
            if row.next_attempt_at is not None and ensure_utc(row.next_attempt_at) > now:
                continue
            if row.service_state == "submitting" and _in_flight(row, now):
                continue
            if row.service_state == "none" and (row.status != "scheduled" or row.scheduled_at is None):
                continue
            if row.service_state == "none" and row.mode != "publisher":
                continue                            # scheduled as "you post it yourself": nobody confirmed more (A237)
            if uses_service(session, row):
                pending.append((row.id, row.service_state))
            elif row.service_state != "none":
                unpicked.append(row.id)             # by hand since, and never confirmed there: make sure it is gone
        polls = [row.id for row in session.scalars(select(Publication).where(
            Publication.service_state == "accepted", Publication.service_post_id.is_not(None),
            Publication.status.in_(("scheduled", "publishing")))) if _to_poll(row, now)]
    cancel(unpicked)
    for publication_id, state in pending:
        try:
            outcome = submit(ctx, publication_id, now=now)
        except Exception as exc:  # noqa: BLE001 - one publication never stops the tick
            log.warning("handoff_tick_failed", publication_id=publication_id, error=type(exc).__name__)
            continue
        counts["reconciled" if state != "none" else "submitted"] += int(outcome not in ("skipped",))
    for publication_id in polls:
        counts["polled"] += int(_poll(ctx, publication_id))
    return counts


def _to_poll(row: Publication, now: dt.datetime) -> bool:
    if (row.error or {}).get("code") == "unconfirmed":
        return True
    due = row.status == "publishing" or (row.scheduled_at is not None and ensure_utc(row.scheduled_at) <= now)
    return due and (row.service_synced_at is None or now - ensure_utc(row.service_synced_at) >= POLL_EVERY)


def _poll(ctx: TenantContext, publication_id: str) -> bool:
    from content0.publishing import posting

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        post = session.get(Post, row.post_id)
        remote_id, account_id = row.service_post_id, row.service_account_id
        brand_id = post.brand_id if post is not None else None
    resolved = posting.resolve(ctx, brand_id)
    if resolved is None:                            # its time has come, or a move is open, and nobody can look
        _note(ctx, publication_id, "unconfirmed", NOT_VISIBLE, post_id=remote_id)
        return False
    try:
        remote = _run(resolved.service.get_post(remote_id))
        if remote is None and not _reaches(resolved.service, account_id):
            _note(ctx, publication_id, "unconfirmed", NOT_VISIBLE, post_id=remote_id)
            return False
    except ServiceError as exc:
        if not exc.retryable:
            _note(ctx, publication_id, "unconfirmed", NOT_VISIBLE, post_id=remote_id)
        return False
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id, with_for_update=True)
        if row is None or row.service_post_id != remote_id:
            return False                            # changed while the service was asked
        apply_remote(session, ctx, row, remote or ServicePost(id=remote_id, status="cancelled"))
    return True


# --- webhooks ----------------------------------------------------------------------------------------------------

def verify(body: bytes, signature: str, secret: str) -> bool:
    """Zernio's ``X-Zernio-Signature``: lowercase hex HMAC-SHA256 of the raw body (a ``sha256=`` prefix tolerated)."""
    given = (signature or "").strip().lower()
    if given.startswith("sha256="):
        given = given[7:]
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return bool(given) and hmac.compare_digest(given, expected)


def receive_webhook(tenant: str, connection_id: str, body: bytes, headers: dict[str, str]) -> tuple[int, str]:
    """A signed Zernio event for one connection: (HTTP status, what was done). Unknown tenant or connection: 404;
    bad signature: 401; an event already applied: 200 ``duplicate``."""
    from content0.db.system import list_tenants
    from content0.providers.posting.zernio import post_of
    from content0.publishing import posting

    if not is_tenant_slug(tenant) or tenant not in list_tenants():   # never create a tenant from a URL
        return 404, "unknown"
    ctx = system_context(tenant)
    try:
        secret = posting.webhook_secret(ctx, connection_id)
    except Exception:  # noqa: BLE001 - an unknown tenant has no tables to read
        return 404, "unknown"
    if not secret:
        return 404, "unknown"
    lowered = {key.lower(): value for key, value in headers.items()}
    if not verify(body, lowered.get("x-zernio-signature") or lowered.get("x-late-signature") or "", secret):
        return 401, "bad_signature"
    try:
        payload = json.loads(body)
    except ValueError:
        return 400, "bad_body"
    event_id = str(lowered.get("x-zernio-event-id") or payload.get("id") or "")[:100]
    event = str(lowered.get("x-zernio-event") or payload.get("event") or "")[:60]
    if not event_id:
        return 400, "no_event_id"
    try:
        with tenant_session(ctx) as session:
            session.add(WebhookEvent(event_id=event_id, connection_id=connection_id, event=event))
            session.flush()
            done = _apply_event(session, ctx, event, payload, post_of)
    except IntegrityError:
        return 200, "duplicate"
    log.info("webhook_received", service="zernio", event_name=event, result=done)
    return 200, done


def _apply_event(session, ctx: TenantContext, event: str, payload: dict, post_of) -> str:  # noqa: ANN001
    if event.startswith("account."):
        account = payload.get("account") or {}
        account_id = str(account.get("accountId") or "")
        if event == "account.disconnected" and account_id:
            for row in session.scalars(select(ChannelAccount).where(ChannelAccount.external_account_id == account_id)):
                row.account_state = "needs_reconnect"
                row.account_reason = str(account.get("reason") or "Zernio says this account was disconnected. "
                                                                  "Reconnect it.")[:300]
            return "account"
        return "ignored"
    raw = payload.get("post")
    if not event.startswith("post.") or not isinstance(raw, dict):
        return "ignored"
    remote = post_of(raw)
    row = session.scalar(select(Publication).where(Publication.service_post_id == remote.id)) if remote.id else None
    if row is None:
        publication_id = str((raw.get("metadata") or {}).get("content0_publication") or "")
        row = session.get(Publication, publication_id) if publication_id else None
        # Only for the very version it is about, and while content0 does not know its id yet: an event about an
        # earlier one, such as its deletion by content0, says nothing about the version sent after it.
        key = raw.get("externalId") or (raw.get("metadata") or {}).get("content0_key")
        if row is not None and (row.service_post_id or key != row.idempotency_key or not may_be_held(row)):
            row = None
    if row is None:
        return "unmatched"
    if event == "post.platform.published" and not remote.url:
        return "ignored"
    apply_remote(session, ctx, row, remote)
    return row.status
