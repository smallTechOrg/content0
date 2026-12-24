"""Weekly batch and coverage shapes (api.md › Weekly batches, Coverage; agent.md › Weekly planning).

The curation state lives per batch item (one per open slot of the week); a batch is produced through the
ordinary ``produce_post`` job, so every produced post is a normal draft linked to its slot.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field, field_validator, model_validator

from content0.contracts.base import ApiModel, Channel, ErrorInfo, Format, PostStatus, UtcDateTime
from content0.contracts.production import Direction, RequestFormat

BatchStatus = Literal["proposing", "proposed", "producing", "produced", "failed"]
ItemDecision = Literal["pending", "accepted", "skipped"]
ItemChoice = Literal["candidate", "alternative", "idea", "custom"]
ItemState = Literal["open", "curating", "producing", "produced", "failed", "skipped"]
OriginKind = Literal["idea", "property_item", "activity", "strategy", "knowledge"]
CurateActionKind = Literal["accept", "alternative", "idea", "rewrite", "direct", "skip", "reset"]

__all__ = [
    "BatchCreate", "BatchStarted", "BatchSummary", "BatchProduce", "BatchProduced", "CandidateOrigin",
    "CoverageCell", "CoverageGap", "CoverageMatrix", "CurateAction", "TopicCandidate", "WeeklyBatch",
    "WeeklyBatchItem", "WeeklyBatchSummary",
]


# --- coverage (counted by code, never by the model; A67) ------------------------------------------------------

class CoverageCell(ApiModel):
    pillar: str | None                                  # null: posts with no pillar
    channel: Channel
    format: Format
    count_30: int
    count_90: int
    target_30: float
    target_90: float


class CoverageGap(ApiModel):
    pillar: str
    channel: Channel
    format: Format
    window: Literal[30, 90]
    count: int
    target: float
    missing: float                                      # target - count, > 0


class CoverageMatrix(ApiModel):
    brand_id: str
    as_of: dt.date                                      # the last day counted (tenant time zone)
    pillars: list[str]
    cells: list[CoverageCell]                           # every pillar x channel x format with a count or a target
    gaps: list[CoverageGap]                             # largest first


# --- weekly batch ---------------------------------------------------------------------------------------------

class CandidateOrigin(ApiModel):
    """Where a proposed topic came from, so the content head can judge it."""

    kind: OriginKind
    id: str | None                                      # idea id, property item id, activity id, source id
    title: str                                          # shown to the person


class TopicCandidate(ApiModel):
    topic: str
    pillar: str | None
    why_now: str
    origin: CandidateOrigin
    format: Format                                      # suggested
    score: float                                        # rank score (code); higher is better


class WeeklyBatchItem(ApiModel):
    id: str
    slot_id: str
    starts_at: UtcDateTime
    channel: Channel
    slot_format: RequestFormat
    candidate: TopicCandidate | None                    # null: no candidate could be found; the slot stays open
    alternative: TopicCandidate | None
    decision: ItemDecision
    choice: ItemChoice | None                           # what the accepted topic is
    topic: str | None                                   # the topic that will be produced
    pillar: str | None
    format: RequestFormat
    idea_id: str | None
    direction: Direction                                # creative direction added by the content head
    state: ItemState
    post_id: str | None
    post_status: PostStatus | None
    error: ErrorInfo | None = None                      # production failed for this slot
    note: str | None = None                             # e.g. "No candidate: the backlog is empty"


class BatchSummary(ApiModel):
    open_slots: int
    proposed: int
    unfilled: int
    pinned_ideas: int
    sources_used: list[str]                             # "ideas", "property items", "company activity", ...
    not_connected: list[str]                            # e.g. "Company activity was not connected."
    notes: list[str]


class WeeklyBatchSummary(ApiModel):
    id: str
    brand_id: str
    week_start: dt.date                                 # Monday, tenant time zone
    week_end: dt.date                                   # Sunday
    status: BatchStatus
    job_id: str | None                                  # the proposal job
    produce_job_id: str | None
    counts: dict[str, int]                              # by ItemState
    created_at: UtcDateTime
    updated_at: UtcDateTime


class WeeklyBatch(WeeklyBatchSummary):
    summary: BatchSummary | None                        # null while proposing
    coverage: CoverageMatrix | None                     # the matrix the proposal was ranked with
    items: list[WeeklyBatchItem]


class BatchCreate(ApiModel):
    brand_id: str
    week_start: dt.date | None = None                   # a Monday; the coming week when omitted


class BatchStarted(ApiModel):
    batch_id: str
    job_id: str


class CurateAction(ApiModel):
    """One curation step on one item: accept, take the alternative, pick a backlog idea, rewrite the topic,
    add creative direction, skip, or reset to the proposal."""

    action: CurateActionKind
    idea_id: str | None = None                          # "idea"
    topic: str | None = Field(default=None, min_length=3, max_length=2000)   # "rewrite"
    direction: Direction | None = None                  # "direct" (also allowed with accept and rewrite)
    format: RequestFormat | None = None

    @field_validator("topic", mode="before")
    @classmethod
    def _topic_not_blank(cls, value: object) -> object:
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("the new topic is blank; write the topic in a few words")
            return value.strip()
        return value

    @model_validator(mode="after")
    def _complete(self) -> CurateAction:
        if self.action == "idea" and not self.idea_id:
            raise ValueError("idea_id is required for action 'idea'")
        if self.action == "rewrite" and not self.topic:
            raise ValueError("topic is required for action 'rewrite'")
        if self.action == "direct" and self.direction is None:
            raise ValueError("direction is required for action 'direct'")
        return self


class BatchProduce(ApiModel):
    item_ids: list[str] | None = None                   # all accepted items not yet produced when omitted


class BatchProduced(ApiModel):
    job_id: str
    post_ids: list[str]
