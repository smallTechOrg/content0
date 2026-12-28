"""Properties, items and repurposing shapes (api.md › Properties; capabilities/properties.md)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field, model_validator

from content0.contracts.base import ApiModel, Channel, Contract, Format, UtcDateTime
from content0.contracts.production import Direction

PropertyKind = Literal["website", "blog", "linkedin", "x", "instagram"]
PropertyStatus = Literal["pending", "reading", "ready", "failed"]
ItemOrigin = Literal["sitemap", "feed", "link", "paste", "csv", "publication", "export", "service"]  # A227
CandidateStatus = Literal["new", "picked", "dismissed"]
SOCIAL_KINDS: tuple[str, ...] = ("linkedin", "x", "instagram")

__all__ = [
    "AlreadySaid", "CandidatePick", "CandidatePicked", "GapIdeasRequest", "HistoryImport", "ImportLineError",
    "ImportResult", "ItemFact",
    "LinkedInExportResult", "Property", "PropertyCreate", "PropertyItem", "PropertyItemDetail", "PropertyLinks",
    "PropertyUpdate", "RepurposeCandidate", "RepurposeRequest",
]


class Property(ApiModel):
    id: str
    brand_id: str
    kind: PropertyKind
    name: str
    url: str
    feed_url: str | None
    status: PropertyStatus
    error: str | None                                   # why the last read failed
    last_read_at: UtcDateTime | None                    # last attempt
    last_good_read_at: UtcDateTime | None
    item_count: int
    job_id: str | None = None                           # a read in progress
    created_at: UtcDateTime
    service_account: str | None = None                  # A227: the picked posting-service account it is read from


class PropertyCreate(ApiModel):
    brand_id: str
    kind: PropertyKind
    url: str = Field(min_length=4, max_length=2000)     # site, blog, or the account's page address
    name: str | None = Field(default=None, max_length=200)
    feed_url: str | None = Field(default=None, max_length=2000)


class PropertyUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    url: str | None = Field(default=None, min_length=4, max_length=2000)
    feed_url: str | None = Field(default=None, max_length=2000)


class PropertyLinks(ApiModel):
    """Pages given by hand (website and blog)."""

    urls: list[str] = Field(min_length=1, max_length=50)


class PropertyItem(ApiModel):
    id: str
    property_id: str
    url: str | None
    title: str
    published_at: UtcDateTime | None
    origin: ItemOrigin
    chars: int
    preview: str                                        # first 300 characters
    topics: list[str]
    pillar: str | None
    format: Format | None                               # social history: what the post was
    post_ids: list[str]                                 # posts made from it (post.property_item_id)
    candidate_count: int
    metrics: dict[str, float] | None = None             # P4-X: numbers from a LinkedIn page export


class PropertyItemDetail(PropertyItem):
    text: str


class ItemDate(ApiModel):
    """A239: the day a post really went out, set by a person because LinkedIn has not told it yet."""

    published_at: UtcDateTime


class HistoryImport(ApiModel):
    """Social post history (A68). ``paste``: posts separated by a line that holds only ``---``; a post whose
    first line is a date (``YYYY-MM-DD``) takes it as its date, and a line that is only a URL is its link.
    ``csv``: a header row with ``date``, ``text`` and optionally ``link``, ``format``."""

    format: Literal["paste", "csv"]
    text: str = Field(min_length=1, max_length=2_000_000)


class ImportLineError(ApiModel):
    line: int                                           # 1-based line of the pasted text or CSV file
    message: str


class ImportResult(ApiModel):
    imported: int
    skipped_duplicates: int
    errors: list[ImportLineError]


class LinkedInExportResult(ApiModel):
    """P4-X: a LinkedIn page analytics export imported into a LinkedIn property."""

    property_id: str
    imported: int                                       # new posts
    updated: int                                        # posts already there (same link), updated in place
    dates_fixed: int = 0                                # A231: of those, posts moved to when they really went live
    errors: list[ImportLineError]
    columns_found: list[str]
    columns_ignored: list[str]


class RepurposeRequest(ApiModel):
    notes: str | None = Field(default=None, max_length=2000)   # creative direction for the candidates
    allow_video: bool = False                                 # video only on request


class RepurposeCandidate(ApiModel):
    id: str
    item_id: str
    point: str
    passage: str                                        # quoted verbatim from the item
    format: Format                                      # suggested: carousel for a sequence, image for a figure
    slide_points: list[str]                             # for a carousel: the sequence, in order
    status: CandidateStatus
    idea_id: str | None
    post_id: str | None
    created_at: UtcDateTime


class CandidatePick(ApiModel):
    to: Literal["idea", "post"]
    format: Format | None = None                        # the candidate's suggestion when omitted
    channels: list[Channel] | None = Field(default=None, min_length=1, max_length=3)   # required for "post"
    direction: Direction | None = None

    @model_validator(mode="after")
    def _complete(self) -> CandidatePick:
        if self.to == "post" and not self.channels:
            raise ValueError("channels are required to make a post")
        return self


class CandidatePicked(ApiModel):
    candidate: RepurposeCandidate
    idea_id: str | None = None
    post_id: str | None = None
    job_id: str | None = None                           # produce_post, when picked to a post


class GapIdeasRequest(ApiModel):
    """Turn the largest coverage gaps of a brand into suggested backlog ideas (job ``gap_ideas``)."""

    brand_id: str
    max_ideas: int = Field(default=5, ge=1, le=5)


# --- internal: what production reads ---------------------------------------------------------------------------

class AlreadySaid(Contract):
    """One passage of the brand's own published content on the same subject (``properties.context``)."""

    item_id: str
    property_name: str
    title: str
    url: str | None
    published_at: dt.datetime | None
    passage: str
    score: float


class ItemFact(Contract):
    """One passage of the property item a post is made from: its only fact source (``properties.context``)."""

    item_id: str
    title: str
    url: str | None
    text: str
