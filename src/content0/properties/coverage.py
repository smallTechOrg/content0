"""Coverage of a brand: pillar x channel x format over 30 and 90 days against targets (A67). Counted by code.

Owner: slice P2-D. Consumers: the properties screen (``GET /api/properties/coverage``), the ``gap_ideas`` job
(P2-D) and the ``coverage`` step of ``weekly_batch`` (P2-B). Never calls the model.

Counts (tenant time zone, ``as_of`` included; the 30-day window is ``as_of - 29 .. as_of``): every post of the
brand that is not archived and not a failed draft (A90), by ``created_at`` and ``post.pillar``, once per channel
it is made for; plus social history items (``property_item`` of a LinkedIn, X or Instagram property with a
``format`` and a ``published_at``), on the property's channel. Targets: each active cadence rule yields one slot
per matching weekday in the window (format ``auto`` counts as ``image``, A04); a rule with a pillar puts its
slots on that pillar, the others are split over the profile's pillars by ``share`` (A91). A brand without
pillars gets themes in their place (``derived_pillars``: calendar themes, then the pillars and topics of its
posts and items), so its gaps can still be found and filled.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import select

from content0.contracts.brand import BrandProfile, Pillar
from content0.contracts.planning import CoverageCell, CoverageGap, CoverageMatrix
from content0.contracts.properties import SOCIAL_KINDS
from content0.db.models import (
    Asset,
    Brand,
    BrandVersion,
    CadenceRule,
    CalendarTheme,
    Job,
    Post,
    Property,
    PropertyItem,
)
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

WINDOWS: tuple[int, int] = (30, 90)
CHANNELS: tuple[str, ...] = ("linkedin", "x", "instagram")
FORMATS: tuple[str, ...] = ("image", "carousel", "video")
Key = tuple[str | None, str, str]                     # (pillar, channel, format)
MAX_DERIVED = 5                                       # themes standing in for pillars when the profile has none


def brand_pillars(session: Session, brand_id: str) -> list[Pillar]:
    """The pillars of the brand's current profile ([] when there is no readable saved version)."""
    brand = session.get(Brand, brand_id)
    if brand is None or not brand.current_version_id:
        return []
    version = session.get(BrandVersion, brand.current_version_id)
    if version is None:
        return []
    try:
        return list(BrandProfile.model_validate(version.profile).pillars)
    except ValidationError:
        return []


def derived_pillars(session: Session, brand_id: str, since: dt.datetime, start: dt.date,
                    until: dt.date) -> list[Pillar]:
    """Themes that stand in for pillars when the brand's profile has none, so gaps can still be found: the
    calendar themes running from ``start`` to ``until`` (their pillar, else their name), then the pillars the
    brand's posts and history carry since ``since``, then the most frequent topics of its property items. At
    most ``MAX_DERIVED``, equal shares; [] when the brand has none of these."""
    found: dict[str, str] = {}

    def take(values: list[str | None]) -> None:
        for value in values:
            name = " ".join((value or "").split())[:120]
            if name and name.lower() not in found and len(found) < MAX_DERIVED:
                found[name.lower()] = name

    themes = session.execute(
        select(CalendarTheme.pillar, CalendarTheme.name)
        .where(CalendarTheme.brand_id == brand_id, CalendarTheme.ends_on >= start, CalendarTheme.starts_on <= until)
        .order_by(CalendarTheme.starts_on, CalendarTheme.created_at)).all()
    take([row.pillar or row.name for row in themes])
    take(list(session.scalars(
        select(Post.pillar).where(Post.brand_id == brand_id, Post.status != "archived", Post.pillar.is_not(None),
                                  Post.created_at >= since).order_by(Post.created_at.desc()).limit(200))))
    take(list(session.scalars(
        select(PropertyItem.pillar).where(PropertyItem.brand_id == brand_id, PropertyItem.pillar.is_not(None))
        .order_by(PropertyItem.published_at.desc()).limit(200))))
    if len(found) < MAX_DERIVED:
        topics: Counter[str] = Counter()
        for row_topics in session.scalars(
                select(PropertyItem.topics).where(PropertyItem.brand_id == brand_id)
                .order_by(PropertyItem.published_at.desc()).limit(200)):
            topics.update(str(topic) for topic in (row_topics or [])[:MAX_DERIVED] if str(topic).strip())
        take([topic for topic, _count in topics.most_common()])
    return [Pillar(name=name) for name in found.values()]


def pillar_shares(pillars: list[Pillar]) -> dict[str | None, float]:
    """How a rule's slots split over the pillars: by ``share``; pillars without a share split the rest evenly;
    shares that add up to more than 1 (or leave a rest nobody takes) are scaled to 1. No pillar: ``{None: 1}``."""
    names = list(dict.fromkeys(p.name.strip() for p in pillars if p.name.strip()))
    if not names:
        return {None: 1.0}
    shares = {name: 0.0 for name in names}
    for pillar in pillars:
        if pillar.name.strip() in shares:
            shares[pillar.name.strip()] += pillar.share
    given = sum(shares.values())
    without = [name for name, share in shares.items() if share <= 0]
    if given >= 1 or not without:
        return {name: share / given for name, share in shares.items()} if given > 0 else \
            {name: 1 / len(names) for name in names}
    rest = (1 - given) / len(without)
    return {name: (share if share > 0 else rest) for name, share in shares.items()}


def weekday_count(start: dt.date, end: dt.date, weekday: int) -> int:
    """How many days from ``start`` to ``end`` (both included) fall on ``weekday`` (Monday = 0)."""
    if end < start:
        return 0
    days = (end - start).days + 1
    full, extra = divmod(days, 7)
    offset = (weekday - start.weekday()) % 7
    return full + (1 if offset < extra else 0)


def _local_date(instant: dt.datetime, zone: ZoneInfo) -> dt.date:
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=dt.UTC)
    return instant.astimezone(zone).date()


def _failed_drafts(session: Session, posts: list[Post]) -> set[str]:
    """Drafts whose last production run failed and that have no visual (A90)."""
    drafts = {post.id: post.job_id for post in posts if post.status == "draft" and post.job_id}
    if not drafts:
        return set()
    failed_jobs = set(session.scalars(select(Job.id).where(Job.id.in_(set(drafts.values())), Job.status == "failed")))
    suspects = [post_id for post_id, job_id in drafts.items() if job_id in failed_jobs]
    if not suspects:
        return set()
    with_assets = set(session.scalars(select(Asset.post_id).where(Asset.post_id.in_(suspects)).distinct()))
    return {post_id for post_id in suspects if post_id not in with_assets}


def compute_coverage(ctx: TenantContext, brand_id: str, as_of: dt.date | None = None) -> CoverageMatrix:
    """The matrix up to and including ``as_of`` (today in the tenant's time zone when None); gaps largest
    first. Raises ``NotFound`` for a brand of another tenant."""
    from content0.tenancy.settings import local_today, tenant_zone

    as_of = as_of or local_today(ctx)
    zone = tenant_zone(ctx)
    starts = {window: as_of - dt.timedelta(days=window - 1) for window in WINDOWS}
    earliest = starts[max(WINDOWS)]
    lower_bound = dt.datetime.combine(earliest - dt.timedelta(days=2), dt.time(), tzinfo=dt.UTC)
    counts: dict[int, dict[Key, int]] = {window: defaultdict(int) for window in WINDOWS}
    targets: dict[int, dict[Key, float]] = {window: defaultdict(float) for window in WINDOWS}

    with tenant_session(ctx) as session:
        if session.get(Brand, brand_id) is None:
            raise NotFound("This brand does not exist.")
        pillars = brand_pillars(session, brand_id) or derived_pillars(
            session, brand_id, lower_bound, earliest, as_of + dt.timedelta(days=max(WINDOWS)))
        canonical = {p.name.strip().lower(): p.name.strip() for p in pillars if p.name.strip()}

        def pillar_of(raw: str | None) -> str | None:
            if not raw or not raw.strip():
                return None
            return canonical.get(raw.strip().lower(), raw.strip())

        def count(day: dt.date, key: Key) -> None:
            for window in WINDOWS:
                if starts[window] <= day <= as_of:
                    counts[window][key] += 1

        posts = list(session.scalars(select(Post).where(
            Post.brand_id == brand_id, Post.status != "archived", Post.created_at >= lower_bound)))
        failed = _failed_drafts(session, posts)
        for post in posts:
            if post.id in failed or post.format not in FORMATS:
                continue
            day = _local_date(post.created_at, zone)
            for channel in dict.fromkeys(post.channels or []):
                if channel in CHANNELS:
                    count(day, (pillar_of(post.pillar), channel, post.format))

        history = session.execute(
            select(PropertyItem.published_at, PropertyItem.pillar, PropertyItem.format, Property.kind)
            .join(Property, Property.id == PropertyItem.property_id)
            .where(PropertyItem.brand_id == brand_id, Property.kind.in_(SOCIAL_KINDS),
                   PropertyItem.format.is_not(None), PropertyItem.published_at.is_not(None),
                   PropertyItem.published_at >= lower_bound)
        ).all()
        for row in history:
            if row.format in FORMATS:
                count(_local_date(row.published_at, zone), (pillar_of(row.pillar), row.kind, row.format))

        rules = list(session.scalars(select(CadenceRule).where(
            CadenceRule.brand_id == brand_id, CadenceRule.active.is_(True)).order_by(CadenceRule.created_at)))

    shares = pillar_shares(pillars)
    for rule in rules:
        if rule.channel not in CHANNELS:
            continue
        rule_format = "image" if rule.format not in FORMATS else rule.format
        split = {pillar_of(rule.pillar): 1.0} if pillar_of(rule.pillar) else shares
        for window in WINDOWS:
            slots = weekday_count(starts[window], as_of, rule.weekday)
            for pillar, fraction in split.items():
                targets[window][(pillar, rule.channel, rule_format)] += slots * fraction

    names = list(canonical.values())
    extra = {key[0] for window in WINDOWS for key in (*counts[window], *targets[window])
             if key[0] is not None and key[0] not in names}
    names.extend(sorted(extra))
    order = {name: index for index, name in enumerate(names)}

    def sort_key(key: Key) -> tuple[int, int, int]:
        pillar, channel, kind = key
        return (order.get(pillar, len(order)) if pillar is not None else len(order) + 1,
                CHANNELS.index(channel), FORMATS.index(kind))

    keys = sorted({key for window in WINDOWS for key in (*counts[window], *targets[window])
                   if counts[window].get(key) or targets[window].get(key)}, key=sort_key)
    cells = [CoverageCell(pillar=key[0], channel=key[1], format=key[2],  # type: ignore[arg-type]
                          count_30=counts[30].get(key, 0), count_90=counts[90].get(key, 0),
                          target_30=round(targets[30].get(key, 0.0), 2), target_90=round(targets[90].get(key, 0.0), 2))
             for key in keys]
    gaps: list[CoverageGap] = []
    for cell in cells:
        if cell.pillar is None:
            continue
        for window, have, want in ((30, cell.count_30, cell.target_30), (90, cell.count_90, cell.target_90)):
            if have < want:
                gaps.append(CoverageGap(pillar=cell.pillar, channel=cell.channel, format=cell.format,
                                        window=window, count=have, target=want,  # type: ignore[arg-type]
                                        missing=round(want - have, 2)))
    gaps.sort(key=lambda gap: (-gap.missing, gap.window, *sort_key((gap.pillar, gap.channel, gap.format))))
    return CoverageMatrix(brand_id=brand_id, as_of=as_of, pillars=names, cells=cells, gaps=gaps)
