"""Calendar and backlog shapes (api.md › Calendar, Ideas). ``frontend/src/api/types.ts`` mirrors them.

Dates (``starts_on``, ``from``) are calendar dates in the tenant's time zone, ``YYYY-MM-DD``; times of day
(``time``) are ``HH:MM`` in that zone; instants (``starts_at``) are UTC ending in ``Z`` (A57).
"""

from __future__ import annotations

import datetime as dt
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from content0.contracts.base import ApiModel, Channel, Contract, ErrorInfo, PostStatus, UtcDateTime
from content0.contracts.production import Direction, RequestFormat

HHMM = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
Weekday = Literal[0, 1, 2, 3, 4, 5, 6]                 # Monday = 0 (A49)
SlotStatus = Literal["open", "proposed", "accepted", "produced", "skipped", "published"]   # published: Phase 4
SlotOrigin = Literal["cadence", "manual"]
IdeaSource = Literal["person", "agent", "activity", "property", "gap"]
IdeaStatus = Literal["new", "shortlisted", "used", "dismissed"]
IdeaPriority = Literal["high", "normal", "low"]
SuggestedFormat = Literal["image", "carousel", "video"]

__all__ = [
    "CadenceRule", "CadenceRuleCreate", "CadenceRuleUpdate", "CalendarSettings", "CalendarSettingsUpdate",
    "CalendarEntries", "CalendarSlot", "ExternalScheduled", "Idea", "IdeaCreate", "IdeaDraft", "IdeaUpdate",
    "Lineup", "PlannedEntry", "PublishedEntry", "SlotCreate", "SlotList", "SlotUpdate",
    "TenantSettings", "Theme", "ThemeCreate", "ThemeUpdate", "WeeklyRun",
]


# --- tenant settings ----------------------------------------------------------------------------------------

class WeeklyRun(ApiModel):
    """When the weekly batch runs by itself, in the tenant's time zone (A49: Friday 09:00)."""

    enabled: bool = True
    weekday: Weekday = 4
    time: str = Field(default="09:00", pattern=HHMM)


class TenantSettings(Contract):
    """``tenant.settings`` (data.md › tenant; A63). Read and written only by ``tenancy/settings.py``."""

    timezone: str | None = None                         # IANA name; None until an admin sets it (UTC is used)
    weekly_run: WeeklyRun = WeeklyRun()


class CalendarSettings(ApiModel):
    timezone: str | None                                # IANA name; null until set (the web app offers the browser's)
    effective_timezone: str                             # the zone dates are computed in: timezone, else "UTC"
    weekly_run: WeeklyRun


class CalendarSettingsUpdate(ApiModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=64)   # must be a known IANA zone
    weekly_run: WeeklyRun | None = None


# --- themes ---------------------------------------------------------------------------------------------------

class Theme(ApiModel):
    id: str
    brand_id: str
    name: str
    pillar: str | None
    starts_on: dt.date
    ends_on: dt.date
    notes: str
    created_at: UtcDateTime


class ThemeCreate(ApiModel):
    brand_id: str
    name: str = Field(min_length=1, max_length=120)
    pillar: str | None = Field(default=None, max_length=120)
    starts_on: dt.date
    ends_on: dt.date
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _ordered(self) -> ThemeCreate:
        if self.ends_on < self.starts_on:
            raise ValueError("ends_on must not be before starts_on")
        return self


class ThemeUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    pillar: str | None = Field(default=None, max_length=120)
    starts_on: dt.date | None = None
    ends_on: dt.date | None = None
    notes: str | None = Field(default=None, max_length=2000)


# --- cadence --------------------------------------------------------------------------------------------------

class CadenceRule(ApiModel):
    id: str
    brand_id: str
    channel: Channel
    weekday: Weekday
    time: str                                           # "HH:MM" in the tenant's time zone
    format: RequestFormat
    pillar: str | None
    active: bool


class CadenceRuleCreate(ApiModel):
    brand_id: str
    channel: Channel
    weekday: Weekday
    time: str = Field(pattern=HHMM)
    format: RequestFormat = "auto"
    pillar: str | None = Field(default=None, max_length=120)


class CadenceRuleUpdate(ApiModel):
    channel: Channel | None = None
    weekday: Weekday | None = None
    time: str | None = Field(default=None, pattern=HHMM)
    format: RequestFormat | None = None
    pillar: str | None = Field(default=None, max_length=120)
    active: bool | None = None


# --- slots ----------------------------------------------------------------------------------------------------

class CalendarSlot(ApiModel):
    id: str
    brand_id: str
    starts_at: UtcDateTime
    local_date: dt.date                                 # the date in the tenant's time zone
    local_time: str                                     # "HH:MM" in the tenant's time zone
    channel: Channel
    format: RequestFormat
    pillar: str | None
    origin: SlotOrigin
    status: SlotStatus
    theme_id: str | None
    topic: str | None                                   # the accepted topic, once curated
    direction: Direction                                # creative direction set on the slot
    idea_id: str | None
    post_id: str | None
    post_status: PostStatus | None                      # the post's status from production on
    batch_id: str | None
    error: ErrorInfo | None = None                      # why production failed for this slot


class SlotList(ApiModel):
    items: list[CalendarSlot]
    total: int
    timezone: str                                       # the zone the local fields are in ("UTC" when unset)


class PublishedEntry(ApiModel):
    """A230: a post already on a page, on its day. Read from the posting service (``post_id`` null: made outside
    content0, ``item_id`` is its property item), or content0's own publication (``post_id`` set)."""

    id: str                                             # the property item id, or the publication id
    channel: Channel
    published_at: UtcDateTime
    local_date: dt.date
    local_time: str
    text: str
    numbers: dict[str, int]                             # impressions, reactions, comments, shares, clicks, ...
    url: str | None = None
    property_id: str | None = None
    item_id: str | None = None
    post_id: str | None = None
    publication_id: str | None = None
    date_unconfirmed: bool = False                      # A231: LinkedIn's creation date; it may have gone live later
    missing: bool = False                               # A236: content0 published it and the page no longer lists it


class ExternalScheduled(ApiModel):
    """A230: a post scheduled in the posting service outside content0 (read-only here)."""

    id: str
    channel: Channel
    service: str                                        # zernio
    scheduled_for: UtcDateTime
    local_date: dt.date
    local_time: str
    text: str


class PlannedEntry(ApiModel):
    """A235: an uploaded post with a planned time that is not approved yet, so it will not go out by itself."""

    post_id: str
    title: str
    channels: list[Channel]
    status: PostStatus                                  # draft, in_review or changes_requested
    publish_at: UtcDateTime
    local_date: dt.date
    local_time: str


class CalendarEntries(SlotList):
    """``GET /api/calendar/entries``: the range's slots (as ``/calendar/slots``) plus what is on the pages."""

    published: list[PublishedEntry]
    scheduled_external: list[ExternalScheduled]
    planned: list[PlannedEntry]


class LineupProblem(ApiModel):
    """A post whose publication needs a look: it failed, waits, or an earlier version may still go out (A237)."""

    post_id: str
    title: str
    channel: Channel
    message: str


class Lineup(ApiModel):
    """A235: what is lined up for a brand, and the next free days."""

    scheduled: int                                      # posts with a time ahead, made in content0
    scheduled_external: int                             # posts scheduled in Zernio outside content0 (A230)
    next_at: UtcDateTime | None
    last_at: UtcDateTime | None                         # the last day something goes out: how far the page is covered
    drafts: int                                         # drafts and posts sent back for changes
    in_review: int
    approved_unscheduled: int
    free_times: list[UtcDateTime]                       # the next free days at the brand's usual time, soonest first
    problems: list[LineupProblem] = []


class SlotCreate(ApiModel):
    brand_id: str
    date: dt.date                                       # in the tenant's time zone
    time: str = Field(pattern=HHMM)
    channel: Channel
    format: RequestFormat = "auto"
    pillar: str | None = Field(default=None, max_length=120)
    topic: str | None = Field(default=None, min_length=3, max_length=2000)
    idea_id: str | None = None


class SlotUpdate(ApiModel):
    """Hand edits of one slot: put a backlog idea on it, set its topic or direction, link a post."""

    format: RequestFormat | None = None
    pillar: str | None = Field(default=None, max_length=120)
    topic: str | None = Field(default=None, min_length=3, max_length=2000)
    idea_id: str | None = None
    post_id: str | None = None
    direction: Direction | None = None


# --- ideas ----------------------------------------------------------------------------------------------------

class Idea(ApiModel):
    id: str
    brand_id: str
    text: str
    link: str | None
    source: IdeaSource
    source_ref: str | None                              # property item, activity or gap the agent took it from
    reason: str                                         # why the agent suggests it; "" for a person's idea
    priority: IdeaPriority
    pinned: bool
    status: IdeaStatus
    pillar: str | None
    format: SuggestedFormat | None
    post_ids: list[str]                                 # posts made from it (post.idea_id)
    created_by: str
    created_at: UtcDateTime
    updated_at: UtcDateTime


def web_link(value: str | None) -> str | None:
    """An idea's link is a web address: http or https with a host. Blank stays blank."""
    if value is None or not value.strip():
        return value
    parts = urlsplit(value.strip())
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("the link must be a web address starting with http:// or https://")
    return value.strip()


class IdeaCreate(ApiModel):
    brand_id: str
    text: str = Field(min_length=3, max_length=2000)
    link: str | None = Field(default=None, max_length=2000)
    priority: IdeaPriority = "normal"
    pinned: bool = False
    pillar: str | None = Field(default=None, max_length=120)
    format: SuggestedFormat | None = None

    _link = field_validator("link")(web_link)


class IdeaUpdate(ApiModel):
    text: str | None = Field(default=None, min_length=3, max_length=2000)
    link: str | None = Field(default=None, max_length=2000)
    priority: IdeaPriority | None = None
    pinned: bool | None = None
    status: IdeaStatus | None = None
    pillar: str | None = Field(default=None, max_length=120)
    format: SuggestedFormat | None = None

    _link = field_validator("link")(web_link)


class IdeaDraft(Contract):
    """An idea the agent (gap spotting, repurposing, company activity) adds to the backlog
    (``calendar.ideas.create_ideas``). Ideas from the agent wait for the content head."""

    text: str = Field(min_length=3, max_length=2000)
    source: IdeaSource
    source_ref: str | None = None
    reason: str = ""
    link: str | None = None
    priority: IdeaPriority = "normal"
    pillar: str | None = None
    format: SuggestedFormat | None = None
