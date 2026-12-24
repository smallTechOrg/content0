"""The production pipeline's inputs and outputs (agent.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from content0.contracts.base import ApiModel, Channel, Contract, ErrorInfo

RequestFormat = Literal["auto", "image", "carousel", "video"]
# The create screen also offers a custom animation from a prompt (P3-B): a video post made by its own pipeline.
CreateFormat = Literal["auto", "image", "carousel", "video", "animation"]
RefineTarget = Literal["captions", "caption", "asset"]
QuickInstruction = Literal["shorter", "punchier", "proof", "cta", "less_salesy", "story"]


class Direction(ApiModel):
    """Creative direction: a first-class input. Never overrides a brand rule."""

    angle: str | None = None
    notes: str | None = None
    visual_type: str | None = None
    mode: str | None = None
    sizes: dict[Channel, str] | None = None        # size key per channel
    slide_count: int | None = Field(default=None, ge=3, le=10)
    duration_s: int | None = Field(default=None, ge=6, le=20)
    series_label: str | None = None
    source: str | None = None
    basis: str | None = None
    reference_ids: list[str] | None = None
    export_sizes: list[str] | None = None          # video: more platform sizes to export (P3-B)


class PlanFact(ApiModel):
    ref: str                                       # "K1", "R2"
    title: str
    text: str


class Attribution(ApiModel):
    source: str | None
    basis: str | None


class AlreadySaidRef(ApiModel):
    """Earlier published content of the brand on the same subject (Phase 2, ``properties.context``)."""

    item_id: str
    title: str
    url: str | None = None


class Plan(ApiModel):
    key_message: str
    angle: str
    audience_insight: str = ""
    format_reason: str = ""
    assumptions: list[str] = []
    gaps: list[str] = []
    facts: list[PlanFact] = []
    attribution: Attribution = Attribution(source=None, basis=None)
    direction_conflicts: list[str] = []
    source_warnings: list[str] = []
    already_said: list[AlreadySaidRef] | None = None   # Phase 2; left out when nothing was said before


class CaptionDraft(Contract):
    channel: Channel
    text: str
    why: str = ""
    score: int | None = None
    draft_score: int | None = None
    review_notes: str = ""
    flags: list[str] = []


class PostRequest(Contract):
    """One post to produce; the post row already exists."""

    post_id: str
    brand_id: str
    topic: str
    channels: list[Channel]
    format: RequestFormat
    direction: Direction
    # Phase 2: a post made from a property item uses that item as its only fact source (properties.md).
    property_item_id: str | None = None


class FailedPost(Contract):
    post_id: str
    error: ErrorInfo


class ProductionResult(Contract):
    post_ids: list[str]
    failed: list[FailedPost] = []


class RefineRequest(ApiModel):
    """= api.md ``RefineBody``."""

    target: RefineTarget
    channel: Channel | None = None                 # required for "caption"
    asset_id: str | None = None                    # required for "asset"
    instruction: str = Field(default="", max_length=1000)
    quick: QuickInstruction | None = None

    @model_validator(mode="after")
    def _complete(self) -> RefineRequest:
        if self.target == "caption" and not self.channel:
            raise ValueError("channel is required when target is 'caption'")
        if self.target == "asset" and not self.asset_id:
            raise ValueError("asset_id is required when target is 'asset'")
        if not self.quick and len(self.instruction.strip()) < 2:
            raise ValueError("give an instruction of 2 to 1000 characters, or a quick key")
        return self


class RefineResult(Contract):
    post_id: str
    revision: int
