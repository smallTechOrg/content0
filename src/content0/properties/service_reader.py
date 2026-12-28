"""A227: a social property read from the connected posting service: every post on the page (made through content0
or not) becomes or updates an item ("already said") with its numbers, kept as history; numbers of content0's own
publications are stored as readings with origin ``source``.

On demand ("Read from Zernio" on Properties) and on the property's daily refresh (the tick).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from content0 import clock
from content0.channels import channel_info
from content0.clock import ensure_utc
from content0.contracts.posting import ServiceReadResult
from content0.contracts.properties import SOCIAL_KINDS
from content0.db.models import (
    AuditEvent,
    Brand,
    ChannelAccount,
    ExternalPost,
    ItemMetric,
    MetricSnapshot,
    Post,
    PostCaption,
    Property,
    PropertyItem,
    Publication,
)
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.logging import get_logger
from content0.properties import history, linkedin_dates
from content0.properties.index import MAX_ITEM_CHARS, content_hash, replace_item_chunks, topics_of
from content0.providers.posting.base import Numbers, PagePost, PostingService, ServiceError, ServicePost
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

HISTORY_DAYS = 365
READ_EVERY = dt.timedelta(hours=24)
SETTLE = dt.timedelta(hours=1)               # a post this fresh may not be in the platform's list yet
SAME_DAY = dt.timedelta(hours=24)
FORMATS = {"image": "image", "carousel": "carousel", "video": "video"}
NUMBERS = ("impressions", "reactions", "comments", "shares", "clicks", "saves", "follows")


def _norm(url: str | None) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()


def _account(session, prop: Property) -> ChannelAccount | None:  # noqa: ANN001
    row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == prop.brand_id,
                                                      ChannelAccount.channel == prop.kind))
    return row if row is not None and row.external_account_id else None


def _lock(session, property_id: str) -> Property:  # noqa: ANN001
    """One read of a property is stored at a time: a person's read and the tick's may run at the same moment, and the
    second must see what the first stored, or every post would be there twice."""
    return session.get(Property, property_id, with_for_update=True)


def readable(ctx: TenantContext, property_id: str) -> bool:
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
        return prop is not None and prop.kind in SOCIAL_KINDS and _account(session, prop) is not None


def read_from_service(ctx: TenantContext, property_id: str, *, now: dt.datetime | None = None) -> ServiceReadResult:
    from content0.publishing import posting
    from content0.publishing.service import _run

    require_role(ctx, "editor")
    now = now or clock.utc_now()
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
        if prop is None:
            raise NotFound("This property does not exist.")
        if prop.kind not in SOCIAL_KINDS:
            raise Conflict("conflict", "Only a LinkedIn, X or Instagram property is read from the posting service.")
        account = _account(session, prop)
        if account is None:
            raise Conflict("conflict", f"No {channel_info(prop.kind).label} account is picked for this brand. Pick it "
                                       "on Connections first.")
        brand_id, account_id, account_name = prop.brand_id, account.external_account_id, account.account_name
        prop_kind = prop.kind
    resolved = posting.resolve(ctx, brand_id)
    if resolved is None:
        raise Conflict("publisher_not_connected", posting.NOT_CONNECTED)
    try:
        page = _run(resolved.service.page_posts(account_id, now - dt.timedelta(days=HISTORY_DAYS)))
    except ServiceError as exc:
        with tenant_session(ctx) as session:
            prop = session.get(Property, property_id)
            prop.last_read_at, prop.error = now, exc.message
        raise Conflict("service_error", exc.message) from exc
    page = _without_deleted(ctx, page)
    imported, updated = _store_items(ctx, property_id, page, now)
    numbers = _store_publication_numbers(ctx, property_id, page, now)
    scheduled = None
    try:                    # A230: what is scheduled on the page outside content0 (a failure keeps the last read)
        upcoming = _run(resolved.service.scheduled_posts(account_id))
    except ServiceError as exc:
        log.warning("scheduled_posts_read_failed", property_id=property_id, error=exc.message)
    else:
        scheduled = _store_scheduled(ctx, property_id, brand_id, prop_kind, resolved.service.name, account_id, upcoming,
                                     now)
    missing = _check_live(ctx, brand_id, prop_kind, resolved.service, account_id, page, now)
    log.info("property_read_from_service", property_id=property_id, imported=imported, updated=updated,
             numbers=numbers, scheduled=scheduled, missing=missing)
    return ServiceReadResult(property_id=property_id, imported=imported, updated=updated, numbers=numbers,
                             account_name=account_name, scheduled=scheduled or 0, missing=missing)


def _without_deleted(ctx: TenantContext, page: list[PagePost]) -> list[PagePost]:
    """Zernio keeps listing, with its numbers, a post that was deleted on the page: leave out those a person marked as
    deleted (A236), or the next read would bring them back."""
    with tenant_session(ctx) as session:
        deleted = [str(data["url"]) for data in session.scalars(
            select(AuditEvent.data).where(AuditEvent.action == "publication.deleted")) if data and data.get("url")]
        published = list(session.scalars(select(Publication.url).where(
            Publication.status == "published", Publication.url.is_not(None))))
    # a link marked as published again since then counts as live
    gone = [url for url in deleted if not any(linkedin_dates.same_link(url, other) for other in published)]
    return [post for post in page if not any(linkedin_dates.same_link(post.url, url) for url in gone)]


def _check_live(ctx: TenantContext, brand_id: str, channel: str, service: PostingService, account_id: str,
                page: list[PagePost], now: dt.datetime) -> int:
    """A236: mark the brand's posts content0 published on this page that the platform no longer lists, and clear the
    mark of those it does. A hint for a person, never a change of the post: the listing has left posts out before.
    LinkedIn only (the one platform this was checked on); a failure keeps what was known."""
    from content0.publishing.service import _run

    if channel != "linkedin":
        return 0
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(Publication.id, Publication.url, Publication.published_at, Publication.missing_since,
                   PostCaption.text)
            .join(Post, Post.id == Publication.post_id)
            .outerjoin(PostCaption, (PostCaption.post_id == Post.id) & (PostCaption.channel == Publication.channel))
            .where(Post.brand_id == brand_id, Publication.channel == channel, Publication.status == "published",
                   # only what content0 published on this very page: not a link pasted by hand, not another page
                   Publication.published_by == "publisher", Publication.service_account_id == account_id,
                   Publication.url.is_not(None), Publication.published_at.is_not(None))).all()
    settled = [row for row in rows if now - ensure_utc(row.published_at) >= SETTLE]
    if not settled:
        return 0
    try:
        live = _run(service.live_posts(account_id))
    except ServiceError as exc:
        log.warning("live_posts_read_failed", error=exc.message)
        return 0
    created = [at for _link, _text, at in live.posts if at is not None]
    if not created:                         # an empty list says nothing
        return 0
    oldest = min(created)
    gone = {row.id for row in settled
            if (live.complete or ensure_utc(row.published_at) > oldest) and not _is_live(row, live.posts, page)}
    with tenant_session(ctx) as session:
        for row in session.scalars(select(Publication).where(Publication.id.in_([item.id for item in settled]))):
            row.missing_since = (row.missing_since or now) if row.id in gone else None
    return len(gone)


def _is_live(row, posts: list[tuple[str, str, dt.datetime | None]], page: list[PagePost]) -> bool:  # noqa: ANN001
    """By its link, else by its text on a post made around the same day (LinkedIn may name it by another id)."""
    if any(linkedin_dates.same_link(link, row.url) for link, _text, _at in posts):
        return True
    words, when = linkedin_dates.opening(row.text), ensure_utc(row.published_at)
    listed = [*((text, at) for _link, text, at in posts), *((post.text, post.published_at) for post in page
                                                           if not linkedin_dates.same_link(post.url, row.url))]
    return bool(words) and any(at is not None and abs(ensure_utc(at) - when) < SAME_DAY
                               and linkedin_dates.same_text(linkedin_dates.opening(text), words)
                               for text, at in listed)


def _numbers(numbers: Numbers) -> dict[str, int]:
    return {key: value for key, value in numbers.as_dict().items() if value is not None}


def _store_items(ctx: TenantContext, property_id: str, page: list[PagePost], now: dt.datetime) -> tuple[int, int]:
    imported = updated = 0
    with tenant_session(ctx) as session:
        prop = _lock(session, property_id)
        existing = {_norm(item.url): item for item in session.scalars(
            select(PropertyItem).where(PropertyItem.property_id == prop.id))}
        own = {_norm(url) for url in session.scalars(select(Publication.url).where(
            Publication.status == "published", Publication.url.is_not(None)))}
        # A231: a post the page export brought in first is known by its activity link only; it is the same post
        for new, known in linkedin_dates.pair(
                [linkedin_dates.Known(post, post.text, at) for post in page
                 if _norm(post.url) not in existing and (at := linkedin_dates.created_time(post.url))],
                [linkedin_dates.Known(item, item.text, at) for item in list(existing.values())
                 if item.live_url and item.live_url == item.url and (at := linkedin_dates.live_time(item.live_url))]):
            known.of.url = new.of.url
            known.of.origin = "publication" if _norm(new.of.url) in own else "service"
            existing[_norm(new.of.url)] = known.of
        last = {}
        if existing:
            for metric in session.scalars(select(ItemMetric).where(
                    ItemMetric.property_item_id.in_([item.id for item in existing.values()]))
                    .order_by(ItemMetric.captured_at)):
                last[metric.property_item_id] = {key: getattr(metric, key) for key in NUMBERS}
        for post in page:
            text = post.text.strip() or f"Post of {post.published_at.date().isoformat() if post.published_at else ''}"
            values = _numbers(post.numbers)
            item = existing.get(_norm(post.url))
            if item is None:
                item = PropertyItem(property_id=prop.id, brand_id=prop.brand_id, url=post.url,
                                    title=history.title_of(text)[:300], published_at=post.published_at,
                                    origin="publication" if _norm(post.url) in own else "service",
                                    text=text[:MAX_ITEM_CHARS],
                                    content_hash=content_hash(post.url, text), topics=topics_of(text), pillar=None,
                                    format=FORMATS.get(post.media_type or ""), metrics={**values,
                                                                                        "read_at": now.isoformat()})
                session.add(item)
                session.flush()
                replace_item_chunks(session, item)
                existing[_norm(post.url)] = item
                imported += 1
            else:
                if post.text.strip() and post.text.strip()[:MAX_ITEM_CHARS] != (item.text or ""):
                    item.text = post.text.strip()[:MAX_ITEM_CHARS]
                    item.title = history.title_of(item.text)[:300]
                    item.topics = topics_of(item.text)
                    item.content_hash = content_hash(post.url, item.text)
                    session.flush()
                    replace_item_chunks(session, item)
                item.published_at = item.published_at or post.published_at
                item.format = item.format or FORMATS.get(post.media_type or "")
                item.metrics = {**(item.metrics or {}), **values, "read_at": now.isoformat()}
                updated += 1
            if values and last.get(item.id) != {key: values.get(key) for key in NUMBERS}:
                session.add(ItemMetric(property_item_id=item.id, captured_at=post.captured_at or now,
                                       origin="service", **{key: values.get(key) for key in NUMBERS}))
        prop.last_read_at = prop.last_good_read_at = now
        prop.status, prop.error = "ready", None
    return imported, updated


def _store_scheduled(ctx: TenantContext, property_id: str, brand_id: str, channel: str, service: str,  # noqa: PLR0913
                     account_id: str, posts: list[ServicePost], now: dt.datetime) -> int:
    """A230: replace the brand's posts scheduled on this channel outside content0 with what the service lists now.
    A post content0 handed over (its id on a publication, or a content0 idempotency key as ``externalId``) is
    content0's own and is left out; so is anything already due."""
    with tenant_session(ctx) as session:
        _lock(session, property_id)
        own_ids = set(session.scalars(select(Publication.service_post_id).where(
            Publication.service_post_id.is_not(None))))
        own_keys = set(session.scalars(select(Publication.idempotency_key)))
        keep = {post.id: post for post in posts
                if post.id not in own_ids and post.scheduled_for is not None and ensure_utc(post.scheduled_for) > now
                and not (post.key and (post.key in own_keys or post.key.split(":")[0] in own_keys
                                       or post.key.startswith("pub_")))}
        rows = {row.service_post_id: row for row in session.scalars(select(ExternalPost).where(
            ExternalPost.brand_id == brand_id, ExternalPost.channel == channel, ExternalPost.service == service))}
        for post_id, row in rows.items():
            if post_id not in keep:
                session.delete(row)
        for post_id, post in keep.items():
            row = rows.get(post_id)
            if row is None:
                row = ExternalPost(brand_id=brand_id, channel=channel, service=service, service_post_id=post_id)
                session.add(row)
            row.account_id, row.text = account_id, post.text.strip()[:MAX_ITEM_CHARS]
            row.scheduled_for, row.read_at = ensure_utc(post.scheduled_for), now  # type: ignore[arg-type]
    return len(keep)


def _store_publication_numbers(ctx: TenantContext, property_id: str, page: list[PagePost],
                               now: dt.datetime) -> int:
    """Readings (origin ``source``) for content0's publications on this page, when the numbers changed."""
    by_url = {_norm(post.url): post for post in page}
    by_id = {post.service_post_id: post for post in page if post.service_post_id}
    stored = 0
    with tenant_session(ctx) as session:
        _lock(session, property_id)
        rows = session.scalars(select(Publication).where(Publication.status == "published",
                                                         Publication.url.is_not(None))).all()
        for row in rows:
            found = (by_id.get(row.service_post_id) if row.service_post_id else None) or by_url.get(_norm(row.url))
            if found is None:
                continue
            values = found.numbers.as_dict()
            if all(value is None for value in values.values()):
                continue
            latest = session.scalar(select(MetricSnapshot).where(MetricSnapshot.publication_id == row.id)
                                    .order_by(MetricSnapshot.captured_at.desc()).limit(1))
            if latest is not None and all(getattr(latest, key) == values.get(key) for key in NUMBERS):
                continue
            session.add(MetricSnapshot(publication_id=row.id, post_id=row.post_id, channel=row.channel,
                                       captured_at=found.captured_at or now, origin="source", **values))
            stored += 1
    return stored


def properties_due(ctx: TenantContext, now: dt.datetime) -> list[str]:
    """Social properties with a picked account whose last read is a day old (the tick)."""
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(Property.id, Property.kind, Property.brand_id, Property.last_read_at)
            .join(Brand, Brand.id == Property.brand_id)
            .where(Property.kind.in_(SOCIAL_KINDS), Brand.archived_at.is_(None))).all()
        picked = {(row.brand_id, row.channel) for row in session.scalars(select(ChannelAccount).where(
            ChannelAccount.external_account_id.is_not(None)))}
    return [row.id for row in rows if (row.brand_id, row.kind) in picked
            and (row.last_read_at is None or now - ensure_utc(row.last_read_at) >= READ_EVERY)]
