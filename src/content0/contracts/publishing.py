"""Publishing shapes (Phase 4; api.md › Publishing). ``frontend/src/api/types.ts`` mirrors them.

content0 calls no network API (A52): a person posts from the ready-to-post pack and marks the post as published
with its live link, or a connected ``Publisher`` posts the same pack. "No publisher connected" is the normal state.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from content0.contracts.api import ConnState, FileRef
from content0.contracts.base import ApiModel, Channel, ErrorInfo, PostStatus, UtcDateTime

PublicationStatus = Literal["scheduled", "ready_to_post", "publishing", "published", "failed", "cancelled"]
PostingMode = Literal["by_hand", "publisher"]

__all__ = [
    "ApproveAndSchedule", "ChannelAccount", "ChannelAccountUpdate", "DueItem", "DueToday", "MarkPublished",
    "Publication", "PublishingState", "ScheduleRequest", "http_url",
]


def http_url(value: str) -> str:
    """A live link: an http or https address with a host, at most 2000 characters."""
    from urllib.parse import urlsplit

    text = (value or "").strip()
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or len(text) > 2000:
        raise ValueError("Paste the post's live link: an address starting with http:// or https://.")
    return text


class Publication(ApiModel):
    id: str
    post_id: str
    channel: Channel
    status: PublicationStatus
    mode: PostingMode
    scheduled_at: UtcDateTime | None
    url: str | None
    published_at: UtcDateTime | None
    published_by: str | None
    attempts: int
    error: ErrorInfo | None
    slot_id: str | None
    service: str | None = None              # A224: the posting service this channel goes through ("zernio")
    handed_over: bool = False               # the service holds it (scheduled there; goes out even if content0 is down)
    missing_since: UtcDateTime | None = None   # A236: not on the page when it was last read (deleted there?)


class PublicationNotice(ApiModel):
    """Something the post itself does not show (A237): an earlier version still on the service's schedule, or one
    that went out while the post was being changed."""

    channel: Channel
    message: str
    url: str | None                         # of the version that is out
    removable: bool                         # content0 cannot look there: a person may say they deleted it in Zernio


class PublishingState(ApiModel):
    """Everything the pack panel needs to schedule and mark a post as published."""

    post_id: str
    post_status: PostStatus
    publisher: ConnState
    publisher_channels: list[Channel]       # where "Publish now" can post (P4-L: LinkedIn pages); empty when none
    publications: list[Publication]         # one per chosen channel once scheduled or marked; else empty
    suggested_at: UtcDateTime | None        # the calendar slot's time, when the post came from a slot
    warnings: list[str]                     # channel limits to know before posting (A191)
    notices: list[PublicationNotice] = []


class ScheduleRequest(ApiModel):
    at: UtcDateTime
    channels: list[Channel] | None = None   # default: every channel of the post


class ApproveAndSchedule(ApiModel):
    at: UtcDateTime                         # when every channel of the post goes out


class MarkPublished(ApiModel):
    url: str = Field(min_length=8, max_length=2000)
    published_at: UtcDateTime | None = None   # default: now

    @field_validator("url")
    @classmethod
    def _http(cls, value: str) -> str:
        return http_url(value)


class DueItem(ApiModel):
    publication_id: str
    post_id: str
    title: str
    brand_id: str
    brand_name: str
    channel: Channel
    status: PublicationStatus
    scheduled_at: UtcDateTime | None
    thumbnail: FileRef | None = None


class DueToday(ApiModel):
    date: str                               # the tenant's local date, YYYY-MM-DD
    items: list[DueItem]                    # due today or overdue, not yet published, earliest first
    unscheduled: int                        # approved posts with no time yet


class ChannelAccount(ApiModel):
    brand_id: str
    channel: Channel
    handle: str
    page_url: str
    mode: PostingMode
    service: str | None = None              # A229: the posting service account picked for this channel
    account_id: str | None = None
    account_name: str = ""
    account_kind: str | None = None
    account_state: str | None = None        # connected | needs_reconnect | error
    account_reason: str | None = None


class ChannelAccountUpdate(ApiModel):
    handle: str | None = Field(default=None, max_length=200)
    page_url: str | None = Field(default=None, max_length=2000)
    mode: PostingMode | None = None
