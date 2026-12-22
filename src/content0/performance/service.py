"""Numbers per publication and what they say (Phase 4).

Numbers come from three origins stored as the same ``metric_snapshot`` rows: typed on the post (``typed``), a
pasted CSV (``csv``) and a connected ``MetricsSource`` (``source``; none today, browser automation later). The
latest snapshot of a publication is what counts; a number nobody supplied stays empty and never counts as zero.

Engagements = reactions + comments + shares + saves; the engagement rate = engagements / impressions, for
publications whose impressions were given (A194). "What works" compares groups (format, theme, visual type, video
vs still, channel) by mean engagement rate, needs at least two posts in each group compared, and says it in
plain words with the numbers behind it (A195). The same comparison becomes learned notes (kind ``what_works``)
and a ranking weight in the weekly batch.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from content0.channels import CHANNELS
from content0.clock import ensure_utc, utc_now
from content0.contracts.memory import MemoryEvidence
from content0.contracts.performance import (
    METRIC_FIELDS,
    ChannelMetrics,
    ChannelTotals,
    CsvImportResult,
    CsvRowError,
    Insight,
    MetricEntry,
    PerformanceSummary,
    PostMetrics,
    TopPost,
    WeekPoint,
)
from content0.contracts.performance import MetricSnapshot as SnapshotView
from content0.contracts.publishing import http_url
from content0.db.models import Asset, Brand, BrandMemory, MetricSnapshot, Post, Publication
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.logging import get_logger
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.settings import tenant_zone, week_start_of

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = get_logger(__name__)

NOT_PUBLISHED = "Mark this post as published on that channel first, then add its numbers."
MIN_GROUP = 2                   # posts per group before a comparison is stated
MIN_LIFT = 1.2                  # the best group must beat the next by 20% to be called out
MAX_CSV_ROWS = 2000
REFRESH_EVERY = dt.timedelta(hours=24)
FORMAT_WORDS = {"image": "single images", "carousel": "carousels", "video": "videos"}
VISUAL_WORDS = {"hero_number": "one big number", "stat_rows": "rows of stats", "compare_bars": "comparison bars",
                "ranked_bars": "ranked bars", "steps": "steps", "quote": "quotes"}


# --- rows and views ----------------------------------------------------------------------------------------------

def _view(row: MetricSnapshot) -> SnapshotView:
    return SnapshotView(id=row.id, publication_id=row.publication_id, post_id=row.post_id,
                        channel=row.channel, captured_at=row.captured_at, origin=row.origin,  # type: ignore[arg-type]
                        entered_by=row.entered_by, **{name: getattr(row, name) for name in METRIC_FIELDS})


def _numbers(values: dict[str, Any]) -> dict[str, int | None]:
    return {name: values.get(name) for name in METRIC_FIELDS}


def _store(session: Session, publication: Publication, numbers: dict[str, int | None], origin: str,
           by: str | None, at: dt.datetime | None = None) -> MetricSnapshot:
    row = MetricSnapshot(publication_id=publication.id, post_id=publication.post_id, channel=publication.channel,
                         captured_at=ensure_utc(at) if at else utc_now(), origin=origin, entered_by=by,
                         **numbers)
    session.add(row)
    return row


def add_metrics(ctx: TenantContext, post_id: str, body: MetricEntry) -> PostMetrics:
    """Typed numbers for one published channel of a post. At least one number is needed."""
    require_role(ctx, "editor")
    numbers = _numbers(body.model_dump())
    if all(value is None for value in numbers.values()):
        raise ValidationFailed("Type at least one number.")
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        publication = session.scalar(select(Publication).where(Publication.post_id == post_id,
                                                               Publication.channel == body.channel))
        if publication is None or publication.status != "published":
            raise Conflict("conflict", NOT_PUBLISHED)
        _store(session, publication, numbers, "typed", ctx.actor.sub)
        brand_id = post.brand_id
    refresh_what_works(ctx, brand_id)
    return post_metrics(ctx, post_id)


def post_metrics(ctx: TenantContext, post_id: str) -> PostMetrics:
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        publications = session.scalars(select(Publication).where(
            Publication.post_id == post_id, Publication.status == "published")).all()
        snapshots = session.scalars(select(MetricSnapshot).where(MetricSnapshot.post_id == post_id)
                                    .order_by(MetricSnapshot.captured_at.desc(), MetricSnapshot.id.desc())).all()
        order = {channel: index for index, channel in enumerate(post.channels or [])}
        channels = []
        for publication in sorted(publications, key=lambda row: order.get(row.channel, 9)):
            history = [_view(row) for row in snapshots if row.publication_id == publication.id]
            channels.append(ChannelMetrics(channel=publication.channel, publication_id=publication.id,  # type: ignore[arg-type]
                                           url=publication.url, latest=history[0] if history else None,
                                           history=history))
    return PostMetrics(post_id=post_id, channels=channels)


# --- CSV ---------------------------------------------------------------------------------------------------------

_ALIASES = {"link": "url", "live link": "url", "post url": "url", "likes": "reactions", "views": "impressions",
            "reposts": "shares", "retweets": "shares", "bookmarks": "saves", "date": "captured_at",
            "post": "post_id", "post id": "post_id", "network": "channel"}


def _int(value: str, name: str) -> int | None:
    text = (value or "").strip().replace(",", "").replace("_", "")
    if not text:
        return None
    if not text.isdigit():
        raise ValueError(f"{name} must be a whole number, not {value.strip()!r}.")
    return int(text)


def import_csv(ctx: TenantContext, text: str) -> CsvImportResult:
    """One row per published post: ``url`` (its live link) or ``post_id`` and ``channel``, then any of the six
    numbers and an optional ``date``. Bad rows are reported with their line number; the rest are imported."""
    require_role(ctx, "editor")
    reader = csv.reader(io.StringIO(text.strip("﻿")))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ValidationFailed("The CSV is empty.") from exc
    columns = [_ALIASES.get(name.strip().lower(), name.strip().lower()) for name in header]
    if "url" not in columns and not {"post_id", "channel"} <= set(columns):
        raise ValidationFailed("The first line must name the columns, with url (the live link) or post_id and "
                               "channel, then any of: " + ", ".join(METRIC_FIELDS) + ".")
    if not set(METRIC_FIELDS) & set(columns):
        raise ValidationFailed("The CSV has no number column. Use any of: " + ", ".join(METRIC_FIELDS) + ".")
    errors: list[CsvRowError] = []
    imported = 0
    brands: set[str] = set()
    with tenant_session(ctx) as session:
        by_url = {(row.url or "").rstrip("/"): row for row in session.scalars(
            select(Publication).where(Publication.status == "published"))}
        for line, values in enumerate(reader, start=2):
            if not any(value.strip() for value in values):
                continue
            if imported + len(errors) >= MAX_CSV_ROWS:
                errors.append(CsvRowError(line=line, message=f"Only {MAX_CSV_ROWS} rows are read at a time."))
                break
            row = dict(zip(columns, values, strict=False))
            try:
                publication = _match(session, row, by_url)
                numbers = {name: _int(row.get(name, ""), name) for name in METRIC_FIELDS}
                if all(value is None for value in numbers.values()):
                    raise ValueError("This row has no number.")
                at = None
                if (row.get("captured_at") or "").strip():
                    try:
                        at = dt.datetime.fromisoformat(row["captured_at"].strip())
                    except ValueError as exc:
                        raise ValueError("date must look like 2026-12-20 or 2026-12-20T09:00.") from exc
                    if at.tzinfo is None:
                        at = at.replace(tzinfo=tenant_zone(ctx))
            except ValueError as exc:
                errors.append(CsvRowError(line=line, message=str(exc)))
                continue
            _store(session, publication, numbers, "csv", ctx.actor.sub, at)
            post = session.get(Post, publication.post_id)
            if post is not None:
                brands.add(post.brand_id)
            imported += 1
    for brand_id in brands:
        refresh_what_works(ctx, brand_id)
    log.info("metrics_imported", rows=imported, errors=len(errors))
    return CsvImportResult(imported=imported, errors=errors)


def _match(session: Session, row: dict[str, str], by_url: dict[str, Publication]) -> Publication:
    url = (row.get("url") or "").strip()
    if url:
        try:
            http_url(url)
        except ValueError as exc:
            raise ValueError(f"{url!r} is not a live link.") from exc
        found = by_url.get(url.rstrip("/"))
        if found is None:
            raise ValueError("No published post has this link. Mark the post as published with it first.")
        return found
    post_id, channel = (row.get("post_id") or "").strip(), (row.get("channel") or "").strip().lower()
    if channel not in CHANNELS:
        raise ValueError("channel must be linkedin, x or instagram.")
    found = session.scalar(select(Publication).where(Publication.post_id == post_id,
                                                     Publication.channel == channel,
                                                     Publication.status == "published"))
    if found is None:
        raise ValueError("This post is not published on that channel.")
    return found


# --- what the numbers say ----------------------------------------------------------------------------------------

@dataclass
class Point:
    """The latest numbers of one published channel post, with what it was."""

    post_id: str
    title: str
    brand_id: str
    channel: str
    format: str
    pillar: str | None
    visual: str | None
    url: str | None
    published_at: dt.datetime
    numbers: dict[str, int | None] = field(default_factory=dict)

    @property
    def impressions(self) -> int:
        return self.numbers.get("impressions") or 0

    @property
    def engagements(self) -> int:
        return sum(self.numbers.get(name) or 0 for name in ("reactions", "comments", "shares", "saves"))

    @property
    def rate(self) -> float | None:
        return self.engagements / self.impressions if self.impressions > 0 else None


def _visual_type(spec: Any) -> str | None:
    """The first visual type in an asset's spec (image, carousel slide or video scene)."""
    if isinstance(spec, dict):
        visual = spec.get("visual")
        if isinstance(visual, dict) and isinstance(visual.get("type"), str):
            return visual["type"]
        for value in spec.values():
            found = _visual_type(value)
            if found:
                return found
    elif isinstance(spec, list):
        for value in spec:
            found = _visual_type(value)
            if found:
                return found
    return None


def points(ctx: TenantContext, brand_id: str | None, since: dt.datetime | None) -> tuple[list[Point], int]:
    """(published channel posts with numbers, all published channel posts) in the window."""
    with tenant_session(ctx) as session:
        query = select(Publication, Post).join(Post, Post.id == Publication.post_id).where(
            Publication.status == "published")
        if brand_id:
            query = query.where(Post.brand_id == brand_id)
        if since is not None:
            query = query.where(Publication.published_at >= since)
        rows = session.execute(query.order_by(Publication.published_at)).all()
        ids = [publication.id for publication, _post in rows]
        latest: dict[str, MetricSnapshot] = {}
        for start in range(0, len(ids), 500):
            for snap in session.scalars(select(MetricSnapshot).where(
                    MetricSnapshot.publication_id.in_(ids[start:start + 500]))):
                held = latest.get(snap.publication_id)
                if held is None or (snap.captured_at, snap.id) > (held.captured_at, held.id):
                    latest[snap.publication_id] = snap
        post_ids = list({post.id for _publication, post in rows})
        visuals: dict[str, str | None] = {}
        for start in range(0, len(post_ids), 500):
            for asset in session.scalars(select(Asset).where(Asset.post_id.in_(post_ids[start:start + 500]),
                                                             Asset.selected.is_(True))):
                visuals.setdefault(asset.post_id, _visual_type(asset.spec))
        found = []
        for publication, post in rows:
            snap = latest.get(publication.id)
            if snap is None:
                continue
            found.append(Point(post_id=post.id, title=post.title or "Untitled post", brand_id=post.brand_id,
                               channel=publication.channel, format=post.format, pillar=post.pillar,
                               visual=visuals.get(post.id), url=publication.url,
                               published_at=ensure_utc(publication.published_at or publication.updated_at),
                               numbers={name: getattr(snap, name) for name in METRIC_FIELDS}))
    return found, len(rows)


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def pooled_rate(items: list[Point]) -> float:
    """Engagements over impressions of a group, summed first (a small post cannot swing it)."""
    impressions = sum(point.impressions for point in items)
    return sum(point.engagements for point in items) / impressions if impressions else 0.0


def _groups(rated: list[Point], key) -> dict[str, list[Point]]:  # noqa: ANN001
    groups: dict[str, list[Point]] = defaultdict(list)
    for point in rated:
        name = key(point)
        if name:
            groups[name].append(point)
    return {name: items for name, items in groups.items() if len(items) >= MIN_GROUP}


def _compare(dimension: str, groups: dict[str, list[Point]], words: dict[str, str]) -> Insight | None:
    """The best group against the runner-up, when both have enough posts and the gap is real."""
    if len(groups) < 2:
        return None
    means = sorted(((pooled_rate(items), name) for name, items in groups.items()), reverse=True)
    (best_rate, best), (next_rate, runner) = means[0], means[1]
    if best_rate <= 0 or (next_rate > 0 and best_rate / next_rate < MIN_LIFT):
        return None
    best_words, runner_words = words.get(best, best), words.get(runner, runner)
    lift = f"{best_rate / next_rate:.1f}× the engagement rate of" if next_rate > 0 else "more engagement than"
    text = {
        "format": f"{best_words.capitalize()} get {lift} {runner_words}.",
        "theme": f"Posts about {best_words} get {lift} posts about {runner_words}.",
        "visual": f"Visuals with {best_words} get {lift} {runner_words}.",
        "motion": f"{best_words.capitalize()} get {lift} {runner_words}.",
        "channel": f"Your posts do best on {best_words}: {lift} {runner_words}.",
    }[dimension]
    count_best, count_next = len(groups[best]), len(groups[runner])
    evidence = (f"{count_best} {best_words} vs {count_next} {runner_words}; engagement rate "
                f"{_pct(best_rate)} vs {_pct(next_rate)}")
    post_ids = list(dict.fromkeys(p.post_id for p in groups[best] + groups[runner]))
    return Insight(dimension=dimension, text=text, evidence=evidence, post_ids=post_ids)  # type: ignore[arg-type]


def insights(found: list[Point]) -> list[Insight]:
    rated = [point for point in found if point.rate is not None]
    channel_words = {key: info.label for key, info in CHANNELS.items()}
    checks = [
        ("format", _groups(rated, lambda p: p.format), FORMAT_WORDS),
        ("motion", _groups(rated, lambda p: "video" if p.format == "video" else "still"),
         {"video": "videos", "still": "still images and carousels"}),
        ("theme", _groups(rated, lambda p: (p.pillar or "").strip()), {}),
        ("visual", _groups(rated, lambda p: p.visual if p.format != "video" else None), VISUAL_WORDS),
        ("channel", _groups(rated, lambda p: p.channel), channel_words),
    ]
    found_insights = [_compare(dimension, groups, words) for dimension, groups, words in checks]
    result = [item for item in found_insights if item is not None]
    if any(item.dimension == "format" for item in result):     # the format line already says video vs still
        result = [item for item in result if item.dimension != "motion"]
    return result


def summary(ctx: TenantContext, brand_id: str | None, days: int = 90,
            now: dt.datetime | None = None) -> PerformanceSummary:
    from content0.deps import get_deps

    now = now or utc_now()
    if brand_id:
        with tenant_session(ctx) as session:
            if session.get(Brand, brand_id) is None:
                raise NotFound("This brand does not exist.")
    found, published = points(ctx, brand_id, now - dt.timedelta(days=days))
    totals = []
    for channel in CHANNELS:
        mine = [point for point in found if point.channel == channel]
        if not mine:
            continue
        impressions = sum(point.impressions for point in mine)
        engagements = sum(point.engagements for point in mine)
        with_impressions = [point for point in mine if point.impressions > 0]
        rate_base = sum(point.impressions for point in with_impressions)
        rate = (sum(point.engagements for point in with_impressions) / rate_base) if rate_base else None
        totals.append(ChannelTotals(channel=channel, posts=len(mine), impressions=impressions,  # type: ignore[arg-type]
                                    engagements=engagements,
                                    clicks=sum(point.numbers.get("clicks") or 0 for point in mine),
                                    engagement_rate=rate))
    zone = tenant_zone(ctx)
    weeks: dict[dt.date, list[Point]] = defaultdict(list)
    for point in found:
        weeks[week_start_of(point.published_at.astimezone(zone).date())].append(point)
    week_points = [WeekPoint(week_start=day.isoformat(), posts=len(items),
                             impressions=sum(p.impressions for p in items),
                             engagements=sum(p.engagements for p in items))
                   for day, items in sorted(weeks.items())]
    ranked = sorted(found, key=lambda p: (p.rate is not None, p.rate or 0, p.engagements), reverse=True)
    top = [TopPost(post_id=p.post_id, title=p.title, channel=p.channel, format=p.format, url=p.url,  # type: ignore[arg-type]
                   impressions=p.impressions, engagements=p.engagements, engagement_rate=p.rate)
           for p in ranked[:5]]
    return PerformanceSummary(brand_id=brand_id, days=days, published=published, with_numbers=len(found),
                              totals=totals, weeks=week_points, top_posts=top, insights=insights(found),
                              source=get_deps().providers.performance.state(ctx))


# --- feeding planning and learning -------------------------------------------------------------------------------

def planning_weights(ctx: TenantContext, brand_id: str) -> dict[str, dict[str, float]]:
    """{"pillar": {name: lift}, "format": {name: lift}}: how much better (or worse) than the brand's mean
    engagement rate a pillar or format did, from -0.5 to 1.0; only groups with at least two rated posts."""
    found, _published = points(ctx, brand_id, utc_now() - dt.timedelta(days=180))
    rated = [point for point in found if point.rate is not None]
    if len(rated) < 2 * MIN_GROUP:
        return {"pillar": {}, "format": {}}
    mean = pooled_rate(rated)
    weights: dict[str, dict[str, float]] = {}
    for name, key in (("pillar", lambda p: (p.pillar or "").strip().lower()), ("format", lambda p: p.format)):
        weights[name] = {}
        if mean <= 0:
            continue
        for group, items in _groups(rated, key).items():
            lift = pooled_rate(items) / mean - 1
            weights[name][group] = max(-0.5, min(1.0, lift))
    return weights


def refresh_what_works(ctx: TenantContext, brand_id: str) -> int:
    """Learned ``what_works`` notes follow the numbers: each insight becomes a note with its evidence; notes a
    person edited are kept as they are; learned notes the numbers no longer support are removed."""
    found, _published = points(ctx, brand_id, utc_now() - dt.timedelta(days=180))
    rated = [point for point in found if point.rate is not None]
    found_insights = insights(found)
    with tenant_session(ctx) as session:
        existing = session.scalars(select(BrandMemory).where(BrandMemory.brand_id == brand_id,
                                                             BrandMemory.kind == "what_works")).all()
        by_text = {row.text: row for row in existing if row.origin == "learned"}
        keep: set[str] = set()
        for item in found_insights:
            evidence = MemoryEvidence(summary=item.evidence, count=len(item.post_ids), total=len(rated),
                                      post_ids=item.post_ids[:20]).model_dump(mode="json")
            row = by_text.get(item.text)
            if row is None:
                session.add(BrandMemory(brand_id=brand_id, kind="what_works", text=item.text, evidence=evidence,
                                        enabled=True, origin="learned"))
            else:
                row.evidence = evidence
            keep.add(item.text)
        for text, row in by_text.items():
            if text not in keep:
                session.delete(row)
    return len(keep)


# --- the MetricsSource -------------------------------------------------------------------------------------------

def refresh_from_source(ctx: TenantContext, now: dt.datetime | None = None) -> int:
    """Ask a connected ``MetricsSource`` for the numbers of the last 90 days' published posts; nothing is called
    when none is connected. Readings are stored with origin ``source``; a failure leaves the numbers as they were."""
    from content0.deps import get_deps
    from content0.providers.base import PublishedRef
    from content0.publishing.service import _run

    source = get_deps().providers.performance
    if source.state(ctx).state != "connected":
        return 0
    now = now or utc_now()
    with tenant_session(ctx) as session:
        rows = session.scalars(select(Publication).where(
            Publication.status == "published", Publication.url.is_not(None),
            Publication.published_at >= now - dt.timedelta(days=90))).all()
        refs = [PublishedRef(publication_id=row.id, channel=row.channel, url=row.url,  # type: ignore[arg-type]
                             published_at=row.published_at) for row in rows]
    if not refs:
        return 0
    readings = _run(source.fetch(ctx, refs))
    stored = 0
    brands: set[str] = set()
    with tenant_session(ctx) as session:
        for reading in readings:
            publication = session.get(Publication, reading.publication_id)
            if publication is None or publication.status != "published":
                continue
            numbers = _numbers(reading.model_dump())
            if all(value is None for value in numbers.values()):
                continue
            _store(session, publication, numbers, "source", None, reading.captured_at)
            post = session.get(Post, publication.post_id)
            if post is not None:
                brands.add(post.brand_id)
            stored += 1
    for brand_id in brands:
        refresh_what_works(ctx, brand_id)
    return stored


def refresh_due(ctx: TenantContext, now: dt.datetime | None = None) -> int:
    """The tick's daily pull: only when a source is connected and its last reading is a day old."""
    from content0.deps import get_deps

    if get_deps().providers.performance.state(ctx).state != "connected":
        return 0
    now = now or utc_now()
    with tenant_session(ctx) as session:
        last = session.scalar(select(MetricSnapshot.created_at).where(MetricSnapshot.origin == "source")
                              .order_by(MetricSnapshot.created_at.desc()).limit(1))
    if last is not None and now - ensure_utc(last) < REFRESH_EVERY:
        return 0
    return refresh_from_source(ctx, now)


__all__ = ["add_metrics", "import_csv", "insights", "planning_weights", "post_metrics",
           "refresh_due", "refresh_from_source", "refresh_what_works", "summary"]
