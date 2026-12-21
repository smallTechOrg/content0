"""Step ``collect`` of ``weekly_batch``: everything the proposal is made from, read by code in one place.

Open slots of the week (made from the cadence first, A65), the themes in effect, the idea backlog (pinned
first; ``used`` and ``dismissed`` ideas never), the last 90 days of posts, property items not yet repurposed,
the brand's strategy (pillars, offerings, goals), learned notes and "already said" passages. Company activity
is read by the job from the ``ActivityProvider`` (async).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import exists, select

from content0.agent.learning import notes as learning_notes
from content0.calendar import slots as calendar_slots
from content0.calendar.common import current_time
from content0.clock import ensure_utc
from content0.contracts.brand import BrandProfile
from content0.contracts.properties import SOCIAL_KINDS, AlreadySaid
from content0.db.models import (
    Brand,
    BrandVersion,
    CalendarTheme,
    Idea,
    Post,
    PostCaption,
    Property,
    PropertyItem,
    RepurposeCandidate,
    WeeklyBatch,
)
from content0.db.models import CalendarSlot as SlotRow
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.properties import context as property_context
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_today

PAST_DAYS = 90
RECENT_DAYS = 30
MAX_IDEAS = 40
MAX_ITEMS = 10
MAX_POSTS = 60
ITEM_EXCERPT = 600
ALREADY_SAID = 5
OPEN_IDEAS = ("new", "shortlisted")
HAND_NOTE = "The topic was set on the calendar."


@dataclass
class ThemeInfo:
    id: str
    name: str
    pillar: str | None
    notes: str


@dataclass
class OpenSlot:
    key: str                              # "S1": the slot's id in the prompt
    slot_id: str
    starts_at: dt.datetime
    local_date: dt.date
    local_time: str
    channel: str
    format: str                           # auto | image | carousel | video
    pillar: str | None
    theme: ThemeInfo | None
    hand_topic: str | None = None         # a topic set by hand on the calendar: the slot is not asked about
    hand_idea_id: str | None = None
    hand_direction: dict = field(default_factory=dict)

    @property
    def asked(self) -> bool:
        return not self.hand_topic


@dataclass
class IdeaInfo:
    id: str
    key: str                              # "I1"
    text: str
    pillar: str | None
    format: str | None
    priority: str
    pinned: bool
    source: str
    reason: str
    link: str | None
    created_at: dt.datetime


@dataclass
class ItemInfo:
    id: str
    key: str                              # "P1"
    title: str
    url: str | None
    property_name: str
    published_at: dt.datetime | None
    pillar: str | None
    excerpt: str


@dataclass
class PastPost:
    day: dt.date
    title: str
    topic: str
    pillar: str | None
    format: str
    channels: list[str]
    opening: str


@dataclass
class PlanningInputs:
    batch_id: str
    brand_id: str
    brand_name: str
    week_start: dt.date
    week_end: dt.date
    today: dt.date
    profile: BrandProfile | None
    slots: list[OpenSlot]
    ideas: list[IdeaInfo]
    items: list[ItemInfo]
    posts: list[PastPost]
    notes: list[str]
    already_said: list[AlreadySaid]
    activity: list[dict] = field(default_factory=list)       # {"id", "title", "text"} from the provider
    not_connected: list[str] = field(default_factory=list)

    @property
    def pillars(self) -> list[str]:
        return [pillar.name.strip() for pillar in (self.profile.pillars if self.profile else []) if pillar.name.strip()]

    def recent_topics(self) -> list[str]:
        """Topics and openings of the last 30 days: what a new topic should differ from."""
        since = self.today - dt.timedelta(days=RECENT_DAYS - 1)
        found: list[str] = []
        for post in self.posts:
            if post.day >= since:
                found.extend(text for text in (post.topic, post.opening) if text)
        return found


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _profile(session, brand: Brand) -> BrandProfile | None:  # type: ignore[no-untyped-def]
    if not brand.current_version_id:
        return None
    version = session.get(BrandVersion, brand.current_version_id)
    if version is None:
        return None
    try:
        return BrandProfile.model_validate(version.profile)
    except ValidationError:
        return None


def batch_week(ctx: TenantContext, batch_id: str) -> tuple[str, dt.date]:
    with tenant_session(ctx) as session:
        batch = session.get(WeeklyBatch, batch_id)
        if batch is None:
            raise NotFound("This weekly batch does not exist.")
        return batch.brand_id, batch.week_start


def open_slots(ctx: TenantContext, brand_id: str, week_start: dt.date, batch_id: str,
               now: dt.datetime) -> list[OpenSlot]:
    """The slots the batch covers: open slots of the week that start after ``now``, made from the cadence
    first. A slot with a hand-set topic is carried as it is (A73)."""
    week_end = week_start + dt.timedelta(days=6)
    calendar_slots.ensure_slots(ctx, brand_id, week_start, week_end)
    views = calendar_slots.slot_views(ctx, brand_id, week_start, week_end, statuses=("open", "proposed", "accepted"))
    chosen = [view for view in views
              if (view.status == "open" or view.batch_id == batch_id) and not view.post_id
              and ensure_utc(view.starts_at) > now]
    theme_ids = {view.theme_id for view in chosen if view.theme_id}
    themes: dict[str, ThemeInfo] = {}
    if theme_ids:
        with tenant_session(ctx) as session:
            for row in session.scalars(select(CalendarTheme).where(CalendarTheme.id.in_(theme_ids))):
                themes[row.id] = ThemeInfo(id=row.id, name=row.name, pillar=row.pillar, notes=row.notes or "")
    found: list[OpenSlot] = []
    for number, view in enumerate(chosen, start=1):
        hand = view.batch_id is None and bool((view.topic or "").strip())
        found.append(OpenSlot(
            key=f"S{number}", slot_id=view.id, starts_at=ensure_utc(view.starts_at), local_date=view.local_date,
            local_time=view.local_time, channel=view.channel, format=view.format, pillar=view.pillar,
            theme=themes.get(view.theme_id or ""),
            hand_topic=(view.topic or "").strip() if hand else None, hand_idea_id=view.idea_id if hand else None,
            hand_direction=view.direction.model_dump(mode="json", exclude_none=True) if hand else {}))
    return found


def collect(ctx: TenantContext, batch_id: str, now: dt.datetime | None = None) -> PlanningInputs:
    """Read everything the proposal needs (sync; call it in a worker thread)."""
    now = now or current_time()
    brand_id, week_start = batch_week(ctx, batch_id)
    today = local_today(ctx, now)
    slots = open_slots(ctx, brand_id, week_start, batch_id, now)
    since = dt.datetime.combine(today - dt.timedelta(days=PAST_DAYS + 1), dt.time(), tzinfo=dt.UTC)
    on_slots = {slot.hand_idea_id for slot in slots if slot.hand_idea_id}
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        if brand is None:
            raise NotFound("This brand does not exist.")
        brand_name = brand.name
        profile = _profile(session, brand)
        # ideas already sitting on another slot that is not produced yet are spoken for
        held = set(session.scalars(select(SlotRow.idea_id).where(
            SlotRow.brand_id == brand_id, SlotRow.idea_id.is_not(None), SlotRow.status.in_(("open", "proposed",
                                                                                            "accepted")),
            SlotRow.id.not_in([slot.slot_id for slot in slots]))))
        idea_rows = list(session.scalars(
            select(Idea).where(Idea.brand_id == brand_id, Idea.status.in_(OPEN_IDEAS))
            .order_by(Idea.pinned.desc(), Idea.created_at.desc(), Idea.id)))
        rank = {"high": 0, "normal": 1, "low": 2}
        idea_rows.sort(key=lambda row: (not row.pinned, rank.get(row.priority, 1)))
        ideas = [IdeaInfo(id=row.id, key="", text=_clip(row.text, 600), pillar=row.pillar, format=row.format,
                          priority=row.priority, pinned=row.pinned, source=row.source, reason=_clip(row.reason, 300),
                          link=row.link, created_at=ensure_utc(row.created_at))
                 for row in idea_rows if row.id not in held and row.id not in on_slots][:MAX_IDEAS]
        for number, idea in enumerate(ideas, start=1):
            idea.key = f"I{number}"

        repurposed = exists().where(RepurposeCandidate.item_id == PropertyItem.id)
        made = exists().where(Post.property_item_id == PropertyItem.id)
        item_rows = session.execute(
            select(PropertyItem, Property.name).join(Property, Property.id == PropertyItem.property_id)
            .where(PropertyItem.brand_id == brand_id, Property.kind.not_in(SOCIAL_KINDS), PropertyItem.text != "",
                   ~repurposed, ~made)
            .order_by(PropertyItem.published_at.desc().nulls_last(), PropertyItem.created_at.desc())
            .limit(MAX_ITEMS)).all()
        items = [ItemInfo(id=row.id, key=f"P{number}", title=_clip(row.title or row.url or "Untitled", 200),
                          url=row.url, property_name=name or "", published_at=ensure_utc(row.published_at)
                          if row.published_at else None, pillar=row.pillar, excerpt=_clip(row.text, ITEM_EXCERPT))
                 for number, (row, name) in enumerate(item_rows, start=1)]

        post_rows = list(session.scalars(
            select(Post).where(Post.brand_id == brand_id, Post.status != "archived", Post.created_at >= since)
            .order_by(Post.created_at.desc()).limit(MAX_POSTS)))
        openings: dict[str, str] = {}
        if post_rows:
            for post_id, text in session.execute(select(PostCaption.post_id, PostCaption.text).where(
                    PostCaption.post_id.in_([row.id for row in post_rows])).order_by(PostCaption.channel)):
                first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "")
                openings.setdefault(post_id, _clip(first, 160))
    posts = []
    for row in post_rows:
        day = ensure_utc(row.created_at).date()
        if day < today - dt.timedelta(days=PAST_DAYS - 1):
            continue
        posts.append(PastPost(day=day, title=_clip(row.title, 120), topic=_clip(row.topic, 200), pillar=row.pillar,
                              format=row.format, channels=list(row.channels or []), opening=openings.get(row.id, "")))

    pillars = [pillar.name for pillar in profile.pillars] if profile else []
    query = " ".join([*(slot.pillar or "" for slot in slots), *(idea.text for idea in ideas[:8]), *pillars])
    said = property_context.already_said(ctx, brand_id, query, ALREADY_SAID) if query.strip() else []
    return PlanningInputs(
        batch_id=batch_id, brand_id=brand_id, brand_name=brand_name, week_start=week_start,
        week_end=week_start + dt.timedelta(days=6), today=today, profile=profile, slots=slots, ideas=ideas,
        items=items, posts=posts, notes=list(learning_notes.enabled_notes(ctx, brand_id)), already_said=said)
