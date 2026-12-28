"""Every HTTP request and response body of ``api.md``. ``frontend/src/api/types.ts`` mirrors this file.

Optional fields follow the ``ApiModel`` rule: ``x: T | None = None`` is ``x?: T`` (left out when None);
``x: T | None`` is ``x: T | null`` (always present).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from content0.contracts.base import ApiModel, AssetKind, Channel, ErrorInfo, Format, PostStatus, UtcDateTime
from content0.contracts.brand import BrandProfile, ProvenanceEntry
from content0.contracts.design_system import DesignIssue, DesignSystem, FontResolution
from content0.contracts.jobs import JobStatus, JobView, StepState, UsageView
from content0.contracts.preflight import PreflightReport, PreflightSummary, RuleResult, SpecViolation
from content0.contracts.production import CreateFormat, Direction, Plan, RefineRequest, RequestFormat
from content0.contracts.specs import AnimationSpec, CarouselSpec, SlideSpec, VideoSpec

Role = Literal["viewer", "editor", "admin"]
Step = StepState
RefineBody = RefineRequest
SpecUnion = SlideSpec | CarouselSpec | VideoSpec | AnimationSpec

__all__ = [
    "Archived", "Asset", "AssetSpecUpdate", "BrandCreate", "BrandDetail", "BrandFont", "BrandLogo",
    "BrandRename", "BrandSummary", "BrandVersionDetail", "BrandVersionSummary", "BundledFont",
    "BundledFontAttach", "BrandFontList", "Caption", "CaptionUpdate", "ChannelInfoView", "ChannelPack",
    "CheckResult", "ConnState", "Deleted", "DesignIssue", "Direction", "Envelope", "ErrorBody",
    "ErrorEnvelope", "ErrorInfo", "ExtractRequest", "FileRef", "FontResolution", "JobStarted", "JobView",
    "KnowledgeHitView", "PackFile", "Page", "Plan", "PostCreate", "PostCreated", "PostDetail",
    "PostFilters", "PostList", "PostOrigin", "PostPack", "PostPatch", "PostSummary", "PreflightReport",
    "PreflightSummary", "PreviewRequest", "PreviewResponse", "Proposal", "ProposalChange",
    "ProvenanceEntry", "Readiness", "Reference", "ReferenceCreate", "RefineBody", "RegenerateBody",
    "Rendition", "Revision", "RevisionDetail", "Role", "RuleResult", "SaveVersionRequest", "Session",
    "SkippedSource", "Slide", "Source", "SourceConnection", "SourceCreate", "SpecViolation",
    "StatusChange", "Step", "UsageTotals", "UsageView", "ValidateRequest", "ValidateResponse",
    "VideoInfo",
]


# --- envelope, lists, small answers ---------------------------------------------------------------

class Envelope[T](ApiModel):
    data: T


class ErrorBody(ApiModel):
    code: str
    message: str
    hint: str | None = None
    details: Any | None = None


class ErrorEnvelope(ApiModel):
    error: ErrorBody


class Page[T](ApiModel):
    items: list[T]
    total: int


class Deleted(ApiModel):
    deleted: bool = True


class Archived(ApiModel):
    archived: bool = True


class JobStarted(ApiModel):
    job_id: str


class FileRef(ApiModel):
    id: str
    url: str                              # "/api/files/<id>"; add "?download=1" for an attachment
    mime: str
    bytes: int
    width: int | None = None
    height: int | None = None


class ConnState(ApiModel):
    state: Literal["connected", "not_connected", "unavailable"]
    reason: str
    action_url: str | None = None


# --- service ---------------------------------------------------------------------------------------

class SessionUser(ApiModel):
    sub: str
    email: str
    name: str


class VideoCapability(ApiModel):
    available: bool
    reason: str | None = None


class Capabilities(ApiModel):
    video: VideoCapability
    linkedin_api: bool                     # A221: the dormant LinkedIn page publisher is switched on
    create: bool                           # A233: making posts with AI is switched on (off: its screens are hidden)


class Connections(ApiModel):
    google: ConnState
    figma: ConnState
    publisher: ConnState                   # Phase 4: "not connected" is the normal state (A52)
    performance: ConnState                 # Phase 4: the metrics source


class ChannelInfoView(ApiModel):
    key: Channel
    label: str
    caption_limit: int


class Session(ApiModel):
    tenant: str
    user: SessionUser
    role: Role
    mode: Literal["dev", "zer0"]
    llm_configured: bool
    capabilities: Capabilities
    connections: Connections
    channels: list[ChannelInfoView]


class UsageTotals(ApiModel):
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    jobs: int
    since: UtcDateTime


# --- brands ----------------------------------------------------------------------------------------

class LogoPresence(ApiModel):
    light: bool
    dark: bool


class Readiness(ApiModel):
    ready: bool                           # a post can be produced
    has_version: bool
    fonts_missing: list[str]              # families named by the design system with no file
    logos: LogoPresence
    logos_missing: list[Literal["light", "dark"]]
    issues: list[DesignIssue]


class BrandSummary(ApiModel):
    id: str
    name: str
    status: Literal["draft", "active"]
    version: int | None
    post_count: int
    source_count: int
    updated_at: UtcDateTime
    readiness: Readiness


class BrandFont(ApiModel):
    id: str
    family: str
    style: Literal["normal", "italic"]
    weight_min: int
    weight_max: int
    source: Literal["bundled", "upload"]
    file: FileRef | None = None


class BrandLogo(ApiModel):
    ground: Literal["light", "dark"]
    format: Literal["svg", "png"]
    width: int
    height: int
    file: FileRef


class BrandDetail(BrandSummary):
    version_id: str | None
    profile: BrandProfile | None
    design_system: DesignSystem | None
    provenance: dict[str, ProvenanceEntry]
    fonts: list[BrandFont]
    logos: list[BrandLogo]
    pending_proposal_id: str | None


class BrandVersionSummary(ApiModel):
    id: str
    number: int
    note: str
    created_by: str
    created_at: UtcDateTime
    current: bool


class BrandVersionDetail(ApiModel):
    profile: BrandProfile
    design_system: DesignSystem
    provenance: dict[str, ProvenanceEntry]
    number: int
    note: str


class BrandCreate(ApiModel):
    name: str = Field(min_length=1, max_length=80)


class BrandRename(ApiModel):
    name: str = Field(min_length=1, max_length=80)


class SaveVersionRequest(ApiModel):
    profile: BrandProfile
    design_system: DesignSystem
    provenance: dict[str, ProvenanceEntry] | None = None   # as shown; the server marks changed groups "manual"
    proposal_id: str | None = None                          # marks that proposal applied
    note: str | None = None


class ValidateRequest(ApiModel):
    brand_id: str
    design_system: DesignSystem


class ValidateResponse(ApiModel):
    issues: list[DesignIssue]
    readiness: Readiness


class StarterResponse(ApiModel):
    """The neutral starter a new brand begins with (A131): valid as it is, every group "default"."""

    design_system: DesignSystem


class PreviewRequest(ApiModel):
    design_system: DesignSystem | None = None               # the saved design system when omitted
    visual_type: str
    mode: str
    size_key: str


class PreviewResponse(ApiModel):
    image: FileRef
    preflight: PreflightReport


class KnowledgeHitView(ApiModel):
    source_id: str
    title: str
    text: str
    score: float


# --- sources ---------------------------------------------------------------------------------------

SourceKind = Literal["paste", "upload", "url", "website", "google_doc", "figma"]
SourceStatus = Literal["pending", "ready", "failed", "needs_connection"]


class SourceConnection(ApiModel):
    target: Literal["google", "figma"]
    state: ConnState
    alternatives: str


class Source(ApiModel):
    id: str
    kind: SourceKind
    title: str
    locator: str | None = None
    status: SourceStatus
    error: str | None = None
    chars: int
    preview: str                           # first 300 characters
    connection: SourceConnection | None = None
    fetched_at: UtcDateTime | None = None
    created_at: UtcDateTime


class PasteSourceCreate(ApiModel):
    kind: Literal["paste"]
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)


class LinkSourceCreate(ApiModel):
    kind: Literal["url", "website"]
    url: str = Field(min_length=4, max_length=2000)
    title: str | None = Field(default=None, max_length=200)


class GoogleDocSourceCreate(ApiModel):
    kind: Literal["google_doc"]
    url: str = Field(min_length=4, max_length=2000)
    title: str | None = Field(default=None, max_length=200)


class FigmaSourceCreate(ApiModel):
    kind: Literal["figma"]
    url: str = Field(min_length=4, max_length=2000)
    title: str | None = Field(default=None, max_length=200)


SourceCreate = Annotated[
    PasteSourceCreate | LinkSourceCreate | GoogleDocSourceCreate | FigmaSourceCreate,
    Field(discriminator="kind"),
]


# --- extraction and proposals ------------------------------------------------------------------------

class ExtractRequest(ApiModel):
    source_ids: list[str] | None = None    # all usable sources when omitted


class ProposalChange(ApiModel):
    path: str
    before: Any | None
    after: Any | None
    kept_manual: bool


class SkippedSource(ApiModel):
    source_id: str
    reason: str


class Proposal(ApiModel):
    id: str
    brand_id: str
    status: Literal["ready", "applied", "discarded"]
    profile: BrandProfile
    design_system: DesignSystem
    provenance: dict[str, ProvenanceEntry]
    issues: list[DesignIssue]
    font_resolution: list[FontResolution]
    unmapped: list[str]
    changes: list[ProposalChange]
    skipped_sources: list[SkippedSource]
    base_version_id: str | None = None
    created_at: UtcDateTime


# --- fonts and logos ---------------------------------------------------------------------------------

class BundledFont(ApiModel):
    key: str
    family: str
    styles: list[Literal["normal", "italic"]]
    weight_min: int
    weight_max: int
    licence: str


class BundledFontAttach(ApiModel):
    key: str


class BrandFontList(ApiModel):
    items: list[BrandFont]


# --- references ----------------------------------------------------------------------------------------

class Reference(ApiModel):
    id: str
    kind: Literal["text", "url", "file"]
    title: str
    locator: str | None = None
    file: FileRef | None = None
    chars: int
    readable: bool                         # False for images: stored and shown, not read by the agent


class TextReferenceCreate(ApiModel):
    brand_id: str
    kind: Literal["text"]
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)


class UrlReferenceCreate(ApiModel):
    brand_id: str
    kind: Literal["url"]
    url: str = Field(min_length=4, max_length=2000)


ReferenceCreate = Annotated[TextReferenceCreate | UrlReferenceCreate, Field(discriminator="kind")]


# --- posts -----------------------------------------------------------------------------------------------

class PostCreate(ApiModel):
    brand_id: str
    topic: str = Field(min_length=3, max_length=2000)
    channels: list[Channel] = Field(min_length=1, max_length=3)
    format: CreateFormat
    direction: Direction | None = None

    @model_validator(mode="after")
    def _no_duplicate_channels(self) -> PostCreate:
        if len(set(self.channels)) != len(self.channels):
            raise ValueError("channels must not repeat")
        return self


class PostCreated(ApiModel):
    post_id: str
    job_id: str


class Caption(ApiModel):
    channel: Channel
    text: str
    chars: int
    limit: int
    score: int | None
    draft_score: int | None
    review_notes: str
    flags: list[str]


class Slide(ApiModel):
    index: int
    image: FileRef
    preflight: PreflightReport


class VideoInfo(ApiModel):
    mp4: FileRef
    gif: FileRef
    poster: FileRef
    duration_ms: int
    fps: int
    motion_source: Literal["llm", "preset", "brand", "animation", "upload"]   # upload: P4-U
    notes: list[str]


class Rendition(ApiModel):
    size_key: str
    label: str
    width: int
    height: int
    channels: list[Channel]
    slides: list[Slide]                    # 1 for an image; n slides; n scene frames for a video
    video: VideoInfo | None = None
    pdf: FileRef | None = None             # carousel
    preflight: PreflightSummary


class Asset(ApiModel):
    id: str
    kind: AssetKind
    option_index: int
    selected: bool
    mode: str
    spec: SpecUnion
    design_note: str
    status: Literal["ready", "flagged", "failed"]
    error: ErrorInfo | None = None
    version: int
    renditions: list[Rendition]


class PostOrigin(ApiModel):
    """Where a post came from (Phase 2): its calendar slot, backlog idea or property item."""

    slot_id: str | None = None
    idea_id: str | None = None
    property_item_id: str | None = None


class PostSummary(ApiModel):
    id: str
    brand_id: str
    brand_name: str
    title: str
    topic: str
    format: Format
    channels: list[Channel]
    status: PostStatus
    thumbnail: FileRef | None = None
    preflight: PreflightSummary | None
    flags_count: int
    working: bool                          # a job is running on it
    origin: PostOrigin | None = None       # Phase 2; left out for a post made from the create form
    uploaded: bool | None = None           # Phase 4 (P4-U): true for content made elsewhere; else left out
    created_at: UtcDateTime
    updated_at: UtcDateTime


class PostJob(ApiModel):
    id: str
    kind: str
    status: JobStatus


class Approval(ApiModel):
    by: str
    at: UtcDateTime
    override_reason: str | None = None


class PostFigma(ApiModel):
    """A235: the Figma frames an added post was exported from."""

    file_name: str
    url: str                               # the file's link, as it was given
    frames: list[str]                      # their names, in order


class PostDetail(PostSummary):
    direction: Direction
    plan: Plan | None
    captions: list[Caption]
    assets: list[Asset]
    job: PostJob | None
    brand_version: int
    revision: int
    allowed_transitions: list[PostStatus]
    approval: Approval | None
    figma: PostFigma | None = None         # only for a post added from Figma
    publish_at: UtcDateTime | None = None  # the time an uploaded post is planned for (A205); left out when none


class PostPatch(ApiModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)


class CaptionUpdate(ApiModel):
    text: str


class Revision(ApiModel):
    number: int
    kind: str
    summary: str
    created_by: str
    created_at: UtcDateTime


class RevisionCaption(ApiModel):
    channel: Channel
    text: str


class RevisionAsset(ApiModel):
    id: str
    mode: str
    spec: SpecUnion


class RevisionDetail(ApiModel):
    number: int
    kind: str
    summary: str
    captions: list[RevisionCaption]
    assets: list[RevisionAsset]


class AssetSpecUpdate(ApiModel):
    spec: SpecUnion | None = None          # edited on-image text and data
    mode: str | None = None                # creative-direction override
    sizes: dict[Channel, str] | None = None


class CheckViolation(ApiModel):
    rule: str
    message: str


class CheckResult(ApiModel):
    violations: list[CheckViolation]


class RegenerateBody(ApiModel):
    direction: Direction
    format: RequestFormat | None = None
    channels: list[Channel] | None = Field(default=None, min_length=1, max_length=3)


class StatusChange(ApiModel):
    status: PostStatus
    override_reason: str | None = Field(default=None, min_length=10, max_length=500)


class PostFilters(ApiModel):
    """Query of ``GET /api/posts``."""

    brand_id: str | None = None
    status: PostStatus | None = None
    channel: Channel | None = None
    format: Format | None = None
    q: str | None = None                   # searches title, topic and captions
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0)


class PostList(ApiModel):
    items: list[PostSummary]
    total: int


# --- ready-to-post pack ------------------------------------------------------------------------------------

class PackFile(ApiModel):
    name: str                              # "image.png", "slide-01.png", "carousel.pdf", "video.mp4", "video.gif"
    role: Literal["image", "slide", "document", "video", "gif"]
    index: int                             # posting order within the channel, from 1
    file: FileRef


class ChannelPack(ApiModel):
    channel: Channel
    label: str
    caption: str                           # the approved caption, fitted to the channel's limits (A191)
    approved_caption: str | None = None    # only when the caption had to be shortened to fit
    hashtags: list[str]                    # read from the caption by code: in order, each once, with "#"
    chars: int
    limit: int
    size_key: str
    width: int
    height: int
    files: list[PackFile]
    notes: list[str]
    zip_url: str                           # "/api/posts/<id>/pack.zip?channel=<channel>"


class PostPack(ApiModel):
    post_id: str
    title: str
    format: Format
    status: PostStatus
    revision: int
    approved_at: UtcDateTime
    approved_by: str
    channels: list[ChannelPack]            # one per chosen channel, in the post's channel order
    zip_url: str                           # "/api/posts/<id>/pack.zip"
