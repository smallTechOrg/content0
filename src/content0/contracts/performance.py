"""Performance shapes (Phase 4; api.md › Performance). ``frontend/src/api/types.ts`` mirrors them.

Numbers are typed in, pasted as CSV, or supplied by a connected ``MetricsSource``; every origin is stored as the
same snapshot row (A53, A196). A number nobody supplied stays empty and is never counted as zero.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from content0.contracts.api import ConnState
from content0.contracts.base import ApiModel, Channel, Format, UtcDateTime

MetricOrigin = Literal["typed", "csv", "source"]
InsightDimension = Literal["format", "theme", "visual", "motion", "channel"]
METRIC_FIELDS: tuple[str, ...] = ("impressions", "reactions", "comments", "shares", "clicks", "saves", "follows")

__all__ = [
    "ChannelMetrics", "ChannelTotals", "CsvImport", "CsvImportResult", "CsvRowError", "Insight", "MetricEntry",
    "MetricSnapshot", "PerformanceSummary", "PostMetrics", "TopPost", "WeekPoint",
]

Count = Field(default=None, ge=0, le=10_000_000_000)


class MetricEntry(ApiModel):
    channel: Channel
    impressions: int | None = Count
    reactions: int | None = Count
    comments: int | None = Count
    shares: int | None = Count
    clicks: int | None = Count
    saves: int | None = Count
    follows: int | None = Count


class MetricSnapshot(ApiModel):
    id: str
    publication_id: str
    post_id: str
    channel: Channel
    captured_at: UtcDateTime
    origin: MetricOrigin
    impressions: int | None
    reactions: int | None
    comments: int | None
    shares: int | None
    clicks: int | None
    saves: int | None
    follows: int | None = None
    entered_by: str | None


class ChannelMetrics(ApiModel):
    channel: Channel
    publication_id: str
    url: str | None
    latest: MetricSnapshot | None
    history: list[MetricSnapshot]          # newest first


class PostMetrics(ApiModel):
    post_id: str
    channels: list[ChannelMetrics]         # one per published channel


class CsvImport(ApiModel):
    text: str = Field(min_length=1, max_length=1_000_000)


class CsvRowError(ApiModel):
    line: int
    message: str


class CsvImportResult(ApiModel):
    imported: int
    errors: list[CsvRowError]


class ChannelTotals(ApiModel):
    channel: Channel
    posts: int                             # published posts with numbers
    impressions: int
    engagements: int                       # reactions + comments + shares + saves
    clicks: int
    engagement_rate: float | None          # engagements / impressions, when impressions were given


class WeekPoint(ApiModel):
    week_start: str                        # Monday, YYYY-MM-DD (tenant zone)
    posts: int
    impressions: int
    engagements: int


class TopPost(ApiModel):
    post_id: str
    title: str
    channel: Channel
    format: Format
    url: str | None
    impressions: int
    engagements: int
    engagement_rate: float | None


class Insight(ApiModel):
    dimension: InsightDimension
    text: str                              # plain words: "Carousels get 2.1× the engagement of single images."
    evidence: str                          # "4 carousels vs 6 images, engagement rate 5.2% vs 2.5%"
    post_ids: list[str]


class PerformanceSummary(ApiModel):
    brand_id: str | None
    days: int
    published: int                         # published channel posts in the window
    with_numbers: int                      # of those, how many have numbers
    totals: list[ChannelTotals]
    weeks: list[WeekPoint]
    top_posts: list[TopPost]
    insights: list[Insight]
    source: ConnState
