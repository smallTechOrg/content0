"""The hand-off of a publication to the connected posting service (A224, A225, A226).

State on the publication (``service_state``):

    none ──submit──> submitting ──answer──> accepted ──(Zernio posts it)──> status published / failed
                         │
                         └─timeout / 5xx / 409 idempotency_conflict──> unknown
    unknown or stale submitting ──reconcile: GET /posts?externalId=<key>──> accepted (adopted) or none (resend)
    accepted ──cancel──> cancel_pending ──DELETE──> none (a new key: the next hand-off is a new post on purpose)

Never twice: the key goes out as ``Idempotency-Key`` and ``externalId``; nothing is sent again from ``submitting`` or
``unknown`` before the service has been asked whether the post already exists.

Scheduling is option (b): a scheduled publication is handed over at once with ``scheduledFor``; Zernio posts it at
the time even if content0 is down. Status comes back by webhook, with polling on the tick as the fallback.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
from dataclasses import dataclass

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

log = get_logger(__name__)

STALE_SUBMIT = dt.timedelta(minutes=2)      # a "submitting" row older than this lost its answer
CANCEL_LIMIT = dt.timedelta(minutes=2)      # Zernio picks due posts every minute: too late to cancel inside this
POLL_EVERY = dt.timedelta(minutes=5)
LATE_LIMIT = dt.timedelta(hours=24)
MAX_RETRIES = 3
MEDIA_LIMIT = {"linkedin": 20, "x": 4, "instagram": 10}
NO_SERVICE = ("No posting service is connected for this brand. Post from the ready-to-post pack and mark the post "
              "as published.")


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


def _bump_key(row: Publication) -> None:
    attempt = int(row.idempotency_key.rsplit(":", 1)[-1]) + 1 if ":" in row.idempotency_key else 2
    row.idempotency_key = f"{row.id}:{attempt}"


def _error(code: str, message: str) -> dict:
    return ErrorInfo(code=code, message=message).model_dump(mode="json", exclude_none=True)


def _target(session, ctx: TenantContext, publication_id: str) -> tuple[Publication, _Target | None]:  # noqa: ANN001
    row = session.get(Publication, publication_id)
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
    row.service_synced_at = now
    status = remote.status
    if status == "published" and remote.url:
        row.service_state = "accepted"
        row.status, row.url, row.external_id = "published", remote.url, remote.platform_post_id
        row.published_at, row.published_by, row.error = remote.published_at or now, "publisher", None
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
        row.service_state, row.service_post_id = "none", None
        _bump_key(row)
        if post is not None:
            sync_post_status(session, ctx, post)
        return
    row.service_state = "accepted"
    row.mode = "publisher"
    if status == "publishing":
        row.status = "publishing"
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


def submit(ctx: TenantContext, publication_id: str, *, publish_now: bool = False,
           now: dt.datetime | None = None) -> str:
    """Hand one publication to the posting service, at most once. Returns what happened: ``accepted``, ``adopted``,
    ``published``, ``unknown`` (no clear answer; the tick reconciles), ``retry``, ``failed``, ``fallback`` (no
    service: ready to post) or ``skipped``."""
    from content0.publishing import posting

    now = now or utc_now()
    with tenant_session(ctx) as session:
        row, target = _target(session, ctx, publication_id)
        if target is None or row.status in ("published", "cancelled"):
            return "skipped"
        if target.service_state == "accepted" and target.service_post_id:
            pass                                       # already with the service: publish now moves it below
        elif not publish_now and target.scheduled_at is not None and target.attempts == 0 \
                and target.service_state == "none" and now - ensure_utc(target.scheduled_at) > LATE_LIMIT:
            row.status, row.mode = "ready_to_post", "by_hand"      # A61: more than a day late waits for a person
            row.error = _error("too_late", "This post is more than a day late; post it by hand or schedule it "
                                           "again.")
            return "fallback"
    resolved = posting.resolve(ctx, target.brand_id)
    if resolved is None:
        with tenant_session(ctx) as session:
            row = session.get(Publication, publication_id)
            row.status, row.mode, row.service_state = "ready_to_post", "by_hand", "none"
            row.error = _error("publisher_not_connected", NO_SERVICE)
        return "fallback"
    service = resolved.service

    if target.service_state == "accepted" and target.service_post_id:
        if not publish_now:
            return "accepted"
        return _move(ctx, publication_id, service, target.service_post_id, now)

    # Reconcile before anything is sent again (A225).
    if target.service_state in ("submitting", "unknown"):
        try:
            found = _run(service.find_by_key(target.key))
        except ServiceError as exc:
            _note_retry(ctx, publication_id, exc, now, state="unknown")
            return "unknown"
        if found is not None and found.status != "cancelled":
            with tenant_session(ctx) as session:
                row = session.get(Publication, publication_id)
                apply_remote(session, ctx, row, found)
            log.info("handoff_adopted", publication_id=publication_id, service=resolved.name)
            if publish_now and found.status == "scheduled":
                return _move(ctx, publication_id, service, found.id, now)
            return "adopted"

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        row.service_state, row.submitted_at, row.service = "submitting", now, resolved.name
        row.service_account_id, row.mode = target.account_id, "publisher"
        if publish_now:
            row.status = "publishing"
    try:
        media, document_title, caption = _media(ctx, service, target.post_id, target.channel)
        due = publish_now or target.scheduled_at is None or ensure_utc(target.scheduled_at) <= now
        request = ServicePostRequest(
            channel=target.channel, account_id=target.account_id, caption=caption, media=media, key=target.key,
            publish_now=due, scheduled_for=None if due else target.scheduled_at, account_urn=target.account_urn,
            title=target.title, document_title=document_title,
            metadata={"content0_tenant": ctx.tenant, "content0_publication": publication_id})
        remote = _run(service.create_post(request))
    except ServiceError as exc:
        if exc.unclear:
            _note_retry(ctx, publication_id, exc, now, state="unknown")
            log.info("handoff_unclear", publication_id=publication_id, error=exc.code)
            return "unknown"
        return _refused(ctx, publication_id, exc, now)
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        row.attempts, row.next_attempt_at = 0, None
        apply_remote(session, ctx, row, remote)
        result = "published" if row.status == "published" else ("failed" if row.status == "failed" else "accepted")
    log.info("handoff_done", publication_id=publication_id, service=resolved.name, result=result)
    return result


def _move(ctx: TenantContext, publication_id: str, service, post_id: str, at: dt.datetime) -> str:  # noqa: ANN001
    """Publish now a post the service already holds: move its time to now (a past time publishes at once)."""
    try:
        remote = _run(service.reschedule(post_id, at))
    except ServiceError as exc:
        raise Conflict("service_error", exc.message) from exc
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        apply_remote(session, ctx, row, remote)
        return "published" if row.status == "published" else "accepted"


def _note_retry(ctx: TenantContext, publication_id: str, exc: ServiceError, now: dt.datetime, *,
                state: str) -> None:
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        row.service_state = state
        row.attempts = (row.attempts or 0) + 1
        wait = dt.timedelta(seconds=exc.retry_after) if exc.retry_after else dt.timedelta(minutes=2 ** row.attempts)
        row.next_attempt_at = now + wait
        row.error = _error(exc.code, exc.message)
        if row.status == "publishing" and row.attempts > MAX_RETRIES * 2:
            row.status = "failed"


def _refused(ctx: TenantContext, publication_id: str, exc: ServiceError, now: dt.datetime) -> str:
    """A clear "no": nothing was created. Retry later when it can help, else failed with the reason."""
    from content0.publishing.service import sync_post_status

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        post = session.get(Post, row.post_id)
        row.service_state = "none"
        row.attempts = (row.attempts or 0) + 1
        row.error = _error(exc.code, exc.message)
        if exc.code == "needs_reconnect" and post is not None:
            _mark_account(session, post.brand_id, row.channel, "needs_reconnect", exc.message)
        if exc.retryable and row.attempts <= MAX_RETRIES:
            row.status = "scheduled" if row.scheduled_at is not None else row.status
            if row.status == "publishing":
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
                  enforce_limit: bool = True) -> bool:
    """Delete the service's copy of a scheduled publication. True when nothing remains there."""
    from content0.publishing import posting

    now = now or utc_now()
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        if row is None or not row.service_post_id or row.service_state not in ("accepted", "cancel_pending"):
            return True
        post = session.get(Post, row.post_id)
        if enforce_limit and row.scheduled_at is not None and ensure_utc(row.scheduled_at) - now < CANCEL_LIMIT \
                and row.status == "scheduled":
            raise Conflict("conflict", "This post goes out within 2 minutes and can no longer be cancelled.")
        post_id, brand_id = row.service_post_id, post.brand_id if post is not None else None
    resolved = posting.resolve(ctx, brand_id)
    if resolved is None:
        return False
    try:
        _run(resolved.service.delete_post(post_id))
    except ServiceError as exc:
        log.warning("handoff_cancel_failed", publication_id=publication_id, error=exc.code)
        return False                                # the state stays as it was: accepted, or cancel_pending
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        row.service_state, row.service_post_id = "none", None
        _bump_key(row)
    return True


def reschedule_remote(ctx: TenantContext, publication_id: str, at: dt.datetime) -> None:
    from content0.publishing import posting

    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        post = session.get(Post, row.post_id) if row is not None else None
        if row is None or post is None or not row.service_post_id:
            return
        post_id, brand_id = row.service_post_id, post.brand_id
    resolved = posting.resolve(ctx, brand_id)
    if resolved is None:
        return
    try:
        remote = _run(resolved.service.reschedule(post_id, at))
    except ServiceError as exc:
        raise Conflict("service_error", exc.message) from exc
    with tenant_session(ctx) as session:
        row = session.get(Publication, publication_id)
        apply_remote(session, ctx, row, remote)


# --- the tick ----------------------------------------------------------------------------------------------------

def sync(ctx: TenantContext, now: dt.datetime | None = None) -> dict[str, int]:
    """Send pending cancels; hand over scheduled publications not yet with the service (approvals, earlier
    failures); reconcile unclear hand-offs; poll the service for due ones (the webhook fallback)."""
    from content0.publishing import posting

    now = now or utc_now()
    counts = {"cancelled": 0, "submitted": 0, "reconciled": 0, "polled": 0}
    with tenant_session(ctx) as session:
        cancels = session.scalars(select(Publication.id).where(Publication.service_state == "cancel_pending")).all()
        pending = []
        for row in session.scalars(select(Publication).where(
                Publication.status.in_(("scheduled", "publishing")),
                Publication.service_state.in_(("none", "submitting", "unknown")))):
            if row.next_attempt_at is not None and ensure_utc(row.next_attempt_at) > now:
                continue
            if row.service_state == "submitting" and row.submitted_at is not None \
                    and now - ensure_utc(row.submitted_at) < STALE_SUBMIT:
                continue
            if row.service_state == "none" and row.status != "scheduled":
                continue
            if row.service_state == "none" and row.scheduled_at is None:
                continue
            if uses_service(session, row):
                pending.append((row.id, row.service_state))
        polls = [row.id for row in session.scalars(select(Publication).where(
            Publication.service_state == "accepted", Publication.service_post_id.is_not(None),
            Publication.status.in_(("scheduled", "publishing"))))
            if (row.status == "publishing" or (row.scheduled_at is not None and ensure_utc(row.scheduled_at) <= now))
            and (row.service_synced_at is None or now - ensure_utc(row.service_synced_at) >= POLL_EVERY)]
    for publication_id in cancels:
        counts["cancelled"] += int(cancel_remote(ctx, publication_id, now=now, enforce_limit=False))
    for publication_id, state in pending:
        try:
            outcome = submit(ctx, publication_id, now=now)
        except Exception as exc:  # noqa: BLE001 - one publication never stops the tick
            log.warning("handoff_tick_failed", publication_id=publication_id, error=type(exc).__name__)
            continue
        counts["reconciled" if state != "none" else "submitted"] += int(outcome not in ("skipped",))
    for publication_id in polls:
        with tenant_session(ctx) as session:
            row = session.get(Publication, publication_id)
            post = session.get(Post, row.post_id)
            remote_id, brand_id = row.service_post_id, post.brand_id if post is not None else None
        resolved = posting.resolve(ctx, brand_id)
        if resolved is None:
            continue
        try:
            remote = _run(resolved.service.get_post(remote_id))
        except ServiceError:
            continue
        with tenant_session(ctx) as session:
            row = session.get(Publication, publication_id)
            apply_remote(session, ctx, row, remote or ServicePost(id=remote_id, status="cancelled"))
        counts["polled"] += 1
    return counts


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
    if row is None:
        return "unmatched"
    if event == "post.platform.published" and not remote.url:
        return "ignored"
    apply_remote(session, ctx, row, remote)
    return row.status
