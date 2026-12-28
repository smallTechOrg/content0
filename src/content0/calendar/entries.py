"""A230: the Calendar's whole picture of a range: content0's slots plus what is already on the brand's pages.

``published``: every post read from the posting service or the page export (property items with origin ``service`` or
``export``) on its day, marked when that day is only LinkedIn's creation date (A231), and
content0's own published publications with their latest numbers. A page post that is one of content0's
publications (same live link, or the platform post id in the link) is shown once, as content0's publication.
``scheduled_external``: posts scheduled in the posting service outside content0 (``external_post``, A230).
``planned``: uploaded posts with a time that nobody approved yet (A235).
Dates are in the tenant's time zone, like the slots.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from content0.calendar import slots
from content0.calendar.common import brand_for_read, check_range
from content0.contracts.calendar import CalendarEntries, ExternalScheduled, PlannedEntry, PublishedEntry
from content0.contracts.properties import SOCIAL_KINDS
from content0.db.models import ExternalPost, MetricSnapshot, Post, Property, PropertyItem, Publication
from content0.db.session import tenant_session
from content0.posts.upload import publish_at
from content0.properties.linkedin_dates import created_time
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_instant, local_parts, tenant_zone

NUMBERS = ("impressions", "reactions", "comments", "shares", "clicks", "saves", "follows")
MAX_TEXT = 3000


def _norm(url: str | None) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()


def _ints(values: dict | None) -> dict[str, int]:
    return {key: int(values[key]) for key in NUMBERS
            if values and isinstance(values.get(key), int | float) and not isinstance(values.get(key), bool)}


def calendar_entries(ctx: TenantContext, brand_id: str, start: dt.date, end: dt.date) -> CalendarEntries:
    """``GET /api/calendar/entries``: at most ``slots.MAX_RANGE_DAYS`` days. ``NotFound`` for another tenant's
    brand (the slot read checks it first)."""
    check_range(start, end, max_days=slots.MAX_RANGE_DAYS)
    listed = slots.list_slots(ctx, brand_id, start, end)
    zone = tenant_zone(ctx)
    lower = local_instant(zone, start, "00:00")
    upper = local_instant(zone, end + dt.timedelta(days=1), "00:00")
    published: list[PublishedEntry] = []
    with tenant_session(ctx) as session:
        brand_for_read(session, brand_id)
        own = session.execute(
            select(Publication, Post).join(Post, Post.id == Publication.post_id)
            .where(Post.brand_id == brand_id, Publication.status == "published")).all()
        own_urls = {_norm(row.url) for row, _ in own if row.url}
        own_ids = [row.external_id for row, _ in own if row.external_id]
        in_range = [(row, post) for row, post in own
                    if row.published_at is not None and lower <= row.published_at < upper]
        latest: dict[str, MetricSnapshot] = {}
        if in_range:
            for snap in session.scalars(select(MetricSnapshot).where(
                    MetricSnapshot.publication_id.in_([row.id for row, _ in in_range]))
                    .order_by(MetricSnapshot.captured_at)):
                latest[snap.publication_id] = snap
        for row, post in in_range:
            snap = latest.get(row.id)
            day, time = local_parts(zone, row.published_at)  # type: ignore[arg-type]
            published.append(PublishedEntry(
                id=row.id, channel=row.channel, published_at=row.published_at, local_date=day,  # type: ignore[arg-type]
                local_time=time, text=post.title or "", url=row.url,
                numbers={key: getattr(snap, key) for key in NUMBERS if getattr(snap, key) is not None} if snap else {},
                post_id=post.id, publication_id=row.id, missing=row.missing_since is not None))
        items = session.execute(
            select(PropertyItem, Property.kind).join(Property, Property.id == PropertyItem.property_id)
            .where(PropertyItem.brand_id == brand_id, PropertyItem.origin.in_(("service", "export")),
                   Property.kind.in_(SOCIAL_KINDS), PropertyItem.published_at.is_not(None),
                   PropertyItem.published_at >= lower, PropertyItem.published_at < upper)
            .order_by(PropertyItem.published_at)).all()
        for item, kind in items:
            link = _norm(item.url)
            if link in own_urls or any(pid and pid.lower() in link for pid in own_ids):
                continue                                    # content0's own publication: shown once, as that
            day, time = local_parts(zone, item.published_at)  # type: ignore[arg-type]
            published.append(PublishedEntry(
                id=item.id, channel=kind, published_at=item.published_at, local_date=day,  # type: ignore[arg-type]
                local_time=time, text=(item.text or item.title)[:MAX_TEXT], url=item.url,
                numbers=_ints(item.metrics), property_id=item.property_id, item_id=item.id,
                date_unconfirmed=(not item.live_url and created_time(item.url) is not None
                                  and (item.metrics or {}).get("dated_by") != "hand")))
        scheduled = [
            ExternalScheduled(id=row.id, channel=row.channel, service=row.service,  # type: ignore[arg-type]
                              scheduled_for=row.scheduled_for, local_date=local_parts(zone, row.scheduled_for)[0],
                              local_time=local_parts(zone, row.scheduled_for)[1], text=row.text[:MAX_TEXT])
            for row in session.scalars(select(ExternalPost).where(
                ExternalPost.brand_id == brand_id, ExternalPost.scheduled_for >= lower,
                ExternalPost.scheduled_for < upper).order_by(ExternalPost.scheduled_for))]
        planned = []                                        # A235: slots show their own post already
        for post in session.scalars(select(Post).where(
                Post.brand_id == brand_id, Post.slot_id.is_(None),
                Post.status.in_(("draft", "in_review", "changes_requested")))):
            at = publish_at(post)
            if at is not None and lower <= at < upper:
                day, time = local_parts(zone, at)
                planned.append(PlannedEntry(post_id=post.id, title=post.title or "Untitled post",
                                            channels=list(post.channels or []), status=post.status,  # type: ignore[arg-type]
                                            publish_at=at, local_date=day, local_time=time))
    planned.sort(key=lambda entry: entry.publish_at)
    published.sort(key=lambda entry: entry.published_at)
    return CalendarEntries(items=listed.items, total=listed.total, timezone=listed.timezone, published=published,
                           scheduled_external=scheduled, planned=planned)
