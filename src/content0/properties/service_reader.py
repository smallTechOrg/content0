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
    Brand,
    ChannelAccount,
    ExternalPost,
    ItemMetric,
    MetricSnapshot,
    Property,
    PropertyItem,
    Publication,
)
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.logging import get_logger
from content0.properties import history, linkedin_dates
from content0.properties.index import MAX_ITEM_CHARS, content_hash, replace_item_chunks, topics_of
from content0.providers.posting.base import Numbers, PagePost, ServiceError, ServicePost
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

HISTORY_DAYS = 365
READ_EVERY = dt.timedelta(hours=24)
FORMATS = {"image": "image", "carousel": "carousel", "video": "video"}
NUMBERS = ("impressions", "reactions", "comments", "shares", "clicks", "saves", "follows")


def _norm(url: str | None) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()


def _account(session, prop: Property) -> ChannelAccount | None:  # noqa: ANN001
    row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == prop.brand_id,
                                                      ChannelAccount.channel == prop.kind))
    return row if row is not None and row.external_account_id else None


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
    imported, updated = _store_items(ctx, property_id, page, now)
    numbers = _store_publication_numbers(ctx, page, now)
    scheduled = None
    try:                    # A230: what is scheduled on the page outside content0 (a failure keeps the last read)
        upcoming = _run(resolved.service.scheduled_posts(account_id))
    except ServiceError as exc:
        log.warning("scheduled_posts_read_failed", property_id=property_id, error=exc.message)
    else:
        scheduled = _store_scheduled(ctx, brand_id, prop_kind, resolved.service.name, account_id, upcoming, now)
    log.info("property_read_from_service", property_id=property_id, imported=imported, updated=updated,
             numbers=numbers, scheduled=scheduled)
    return ServiceReadResult(property_id=property_id, imported=imported, updated=updated, numbers=numbers,
                             account_name=account_name, scheduled=scheduled or 0)


def _numbers(numbers: Numbers) -> dict[str, int]:
    return {key: value for key, value in numbers.as_dict().items() if value is not None}


def _store_items(ctx: TenantContext, property_id: str, page: list[PagePost], now: dt.datetime) -> tuple[int, int]:
    imported = updated = 0
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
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


def _store_scheduled(ctx: TenantContext, brand_id: str, channel: str, service: str, account_id: str,  # noqa: PLR0913
                     posts: list[ServicePost], now: dt.datetime) -> int:
    """A230: replace the brand's posts scheduled on this channel outside content0 with what the service lists now.
    A post content0 handed over (its id on a publication, or a content0 idempotency key as ``externalId``) is
    content0's own and is left out; so is anything already due."""
    with tenant_session(ctx) as session:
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


def _store_publication_numbers(ctx: TenantContext, page: list[PagePost], now: dt.datetime) -> int:
    """Readings (origin ``source``) for content0's publications on this page, when the numbers changed."""
    by_url = {_norm(post.url): post for post in page}
    by_id = {post.service_post_id: post for post in page if post.service_post_id}
    stored = 0
    with tenant_session(ctx) as session:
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
