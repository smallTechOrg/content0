"""In-memory state of one production run: ``ProductionState`` and ``PostState`` (agent.md › State)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from content0.contracts.base import Channel, ErrorInfo
from content0.contracts.brand import BrandBundle, ExamplePost
from content0.contracts.preflight import PreflightReport, SpecViolation
from content0.contracts.production import CaptionDraft, PostRequest
from content0.contracts.properties import AlreadySaid
from content0.contracts.render import RenderedStill, RenderedVideo
from content0.contracts.specs import AnySpec
from content0.deps import Deps
from content0.errors import AppError
from content0.jobs.reporter import StepReporter
from content0.llm.client import Usage
from content0.tenancy.context import TenantContext


@dataclass
class Run:
    """What every step needs: who it runs for, the collaborators and the job's reporter."""

    ctx: TenantContext
    deps: Deps
    report: StepReporter

    @property
    def parallel(self) -> int:
        return max(1, int(self.deps.settings.llm_parallel))


@dataclass
class Fact:
    """One allowed fact: ``K…`` = a knowledge hit, ``R…`` = a reference the person attached."""

    ref: str
    title: str
    text: str


@dataclass
class PlanDraft:
    """The plan of one post as the model wrote it (checked by code before it is stored)."""

    title: str = ""
    key_message: str = ""
    angle: str = ""
    audience_insight: str = ""
    format: str = ""
    format_reason: str = ""
    facts_to_use: list[str] = field(default_factory=list)
    source: str | None = None
    basis: str | None = None
    series_label: str = ""
    assumptions: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    direction_conflicts: list[str] = field(default_factory=list)


@dataclass
class VideoFiles:
    """The exported files of one size of a video."""

    html: str
    mp4: bytes
    gif: bytes
    poster: bytes
    mp4_size: tuple[int, int]
    gif_size: tuple[int, int]
    meta: dict[str, Any]


@dataclass
class SizeOutput:
    """What one size of an asset rendered to."""

    size_key: str
    channels: list[str]
    width: int
    height: int
    stills: list[RenderedStill] = field(default_factory=list)
    reports: list[PreflightReport] = field(default_factory=list)
    pdf: bytes | None = None
    video: RenderedVideo | None = None
    video_files: VideoFiles | None = None
    frames_dir: Path | None = None


@dataclass
class AssetDraft:
    kind: str                                   # image | carousel | video
    option_index: int
    spec: AnySpec                               # always a valid spec, also for a failed asset
    note: str = ""
    mode: str = ""
    asset_id: str | None = None                 # the row this draft replaces (refine, rerender)
    status: str = "pending"                     # pending | ready | flagged | failed
    error: ErrorInfo | None = None
    violations: list[SpecViolation] = field(default_factory=list)
    outputs: dict[str, SizeOutput] = field(default_factory=dict)
    default_motion: bool = False
    motion_checked: bool = False                # the motion loop ran for the current spec
    notes: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.status == "failed"

    def fail(self, code: str, message: str, hint: str | None = None) -> None:
        self.status = "failed"
        self.error = ErrorInfo(code=code, message=message, hint=hint)
        self.outputs = {}


@dataclass
class PostState:
    """One per request, in memory for the run."""

    request: PostRequest
    post_id: str
    bundle: BrandBundle
    facts: list[Fact] = field(default_factory=list)       # [K1..] knowledge hits, [R1..] references
    examples: list[ExamplePost] = field(default_factory=list)
    used_hooks: list[str] = field(default_factory=list)
    # Phase 2 (empty until their slices land, and then prompts are exactly as in Phase 1):
    notes: list[str] = field(default_factory=list)                  # learned brand notes (agent.learning)
    approved: list[ExamplePost] = field(default_factory=list)       # approved posts as examples (agent.learning)
    already_said: list[AlreadySaid] = field(default_factory=list)   # facts [S..] (properties.context)
    warnings: list[str] = field(default_factory=list)
    plan: PlanDraft | None = None
    captions: dict[Channel, CaptionDraft] = field(default_factory=dict)
    format: str = "image"
    mode: str = ""
    size_keys: dict[str, list[Channel]] = field(default_factory=dict)   # size key -> channels sharing it
    assets: list[AssetDraft] = field(default_factory=list)
    failed: ErrorInfo | None = None
    extra_sources: list[str] = field(default_factory=list)   # more text numbers may come from (stored plan)
    first_generation: bool = True

    @property
    def alive(self) -> bool:
        return self.failed is None

    def fail(self, code: str, message: str, hint: str | None = None) -> None:
        if self.failed is None:
            self.failed = ErrorInfo(code=code, message=message, hint=hint)

    def source_texts(self) -> list[str]:
        """Where numbers on the visual may come from: topic, captions, direction text, the plan, the facts."""
        direction = self.request.direction
        texts = [self.request.topic, *(caption.text for caption in self.captions.values())]
        texts.extend(value for value in (direction.angle, direction.notes, direction.source, direction.basis,
                                         direction.series_label) if value)
        if self.plan is not None:
            texts.extend(value for value in (self.plan.key_message, self.plan.angle) if value)
        for fact in self.facts:
            texts.extend(value for value in (fact.title, fact.text) if value)
        texts.extend(self.extra_sources)
        return [text for text in texts if text]


@dataclass
class ProductionState:
    job_id: str
    posts: list[PostState]
    usage: Usage
    rejected: list[tuple[PostRequest, AppError]] = field(default_factory=list)   # the brand could not be loaded
