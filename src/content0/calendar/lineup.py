"""What is lined up for a brand (A235): how much is scheduled and until when, what still needs a date or a decision,
and the next free days to put posts on.

A free day is one with nothing scheduled, planned or published on it. The days and times are the brand's posting
schedule when it has one, else Monday to Friday at the time the brand usually posts (from posts whose live time is
sure, A231), else 10:00. Everything is in the tenant's time zone.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select

from content0.calendar import common
from content0.calendar.cadence import brand_rules
from content0.clock import ensure_utc
from content0.contracts.calendar import Lineup, LineupProblem
from content0.db.models import ExternalPost, Post, PropertyItem, Publication
from content0.db.session import tenant_session
from content0.posts.upload import publish_at
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_instant, local_parts, tenant_zone

DEFAULT_TIME = "10:00"
MAX_FREE = 60
MAX_PROBLEMS = 10
RECENT = dt.timedelta(days=7)                 # how long an old version that went out stays on the Calendar's list
HORIZON_DAYS = 370
LEAD = dt.timedelta(minutes=30)               # a day whose time is closer than this is no longer free
ENOUGH_POSTS = 5
UNDECIDED = ("draft", "in_review", "changes_requested")


def lineup(ctx: TenantContext, brand_id: str, free: int = 10) -> Lineup:
    now = common.current_time()
    zone = tenant_zone(ctx)
    with tenant_session(ctx) as session:
        common.brand_for_read(session, brand_id)
        rows = session.execute(
            select(Publication.post_id, Publication.status, Publication.scheduled_at, Publication.published_at)
            .join(Post, Post.id == Publication.post_id)
            .where(Post.brand_id == brand_id, Post.status != "archived", Publication.status != "cancelled")).all()
        external = [ensure_utc(at) for at in session.scalars(select(ExternalPost.scheduled_for).where(
            ExternalPost.brand_id == brand_id)) if ensure_utc(at) > now]
        posts = session.scalars(select(Post).where(Post.brand_id == brand_id,
                                                   Post.status.in_((*UNDECIDED, "approved")))).all()
        live = [ensure_utc(at) for at in session.scalars(select(PropertyItem.published_at).where(
            PropertyItem.brand_id == brand_id, PropertyItem.live_url.is_not(None),
            PropertyItem.published_at.is_not(None)))]
        # archived posts too: what was on its way out before may still go out
        troubled = session.execute(select(Publication, Post).join(Post, Post.id == Publication.post_id).where(
            Post.brand_id == brand_id, or_(Publication.status != "published", Publication.published_at > now - RECENT))
            .order_by(Publication.scheduled_at)).all()
        problems = [LineupProblem(post_id=post.id, title=post.title or "Untitled post",
                                  channel=row.channel, message=str(row.error.get("message") or ""))  # type: ignore[arg-type]
                    for row, post in troubled if row.error]
        undecided = [(post.status, publish_at(post)) for post in posts if post.status in UNDECIDED]
        approved = [post.id for post in posts if post.status == "approved"]
        rules = [(rule.weekday, rule.time) for rule in brand_rules(session, brand_id, active_only=True)]

    going_out = {}                            # post -> its earliest time still ahead (one post on two channels is one)
    for post_id, status, at, _published in rows:
        if status in ("scheduled", "publishing") and at is not None and ensure_utc(at) > now:
            going_out[post_id] = min(ensure_utc(at), going_out.get(post_id, ensure_utc(at)))
    planned = [ensure_utc(at) for _status, at in undecided if at is not None and ensure_utc(at) > now]
    published = [ensure_utc(at) for _post, _status, _at, at in rows if at is not None]
    timed = {post_id for post_id, status, at, _published in rows if at is not None or status == "published"}
    times = [*going_out.values(), *external]
    taken = {local_parts(zone, at)[0] for at in [*times, *planned, *published]}
    return Lineup(
        scheduled=len(going_out), scheduled_external=len(external), next_at=min(times, default=None),
        last_at=max(times, default=None), drafts=sum(1 for status, _at in undecided if status != "in_review"),
        in_review=sum(1 for status, _at in undecided if status == "in_review"),
        approved_unscheduled=sum(1 for post_id in approved if post_id not in timed),
        free_times=free_times(zone, now, taken, rules or [(day, usual_time(zone, live)) for day in range(5)],
                              min(free, MAX_FREE)), problems=problems[:MAX_PROBLEMS])


def usual_time(zone: ZoneInfo, live: list[dt.datetime]) -> str:
    """The half hour the brand's posts most often went live at; 10:00 with too few posts to say."""
    if len(live) < ENOUGH_POSTS:
        return DEFAULT_TIME
    counted: Counter[str] = Counter()
    for at in live:
        local = at.astimezone(zone)
        counted[f"{local.hour:02d}:{0 if local.minute < 30 else 30:02d}"] += 1
    return max(counted.items(), key=lambda item: (item[1], item[0]))[0]


def free_times(zone: ZoneInfo, now: dt.datetime, taken: set[dt.date], rules: list[tuple[int, str]],
               count: int) -> list[dt.datetime]:
    """The next ``count`` free days, one time a day (the day's earliest that is still ahead)."""
    found: list[dt.datetime] = []
    day = local_parts(zone, now)[0]
    for _ in range(HORIZON_DAYS):
        if len(found) >= count:
            break
        if day not in taken:
            open_times = [at for weekday, time in rules if weekday == day.weekday()
                          if (at := local_instant(zone, day, time)) >= now + LEAD]
            if open_times:
                found.append(min(open_times))
        day += dt.timedelta(days=1)
    return found
