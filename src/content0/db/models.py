"""All ORM models (data.md). Phase 1 tables (migration 0001) and Phase 2 tables (migration 0002).

Every model except ``Tenant`` inherits ``TenantOwned``; ``tenant`` is the first column of every composite
index and unique constraint. JSON columns hold validated contract models (``contracts/``) and are not
mutation-tracked: assign a new value to save a change.
"""

from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from content0.clock import utc_now
from content0.db.base import Base, JSONType, TenantOwned, Timestamps, UTCDateTime
from content0.ids import new_id

ID = String(40)


def _pk(prefix: str) -> Mapped[str]:
    return mapped_column(ID, primary_key=True, default=lambda: new_id(prefix))


def _fk(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(ID, ForeignKey(target, ondelete="CASCADE"), nullable=nullable)


class Tenant(Base):
    __tablename__ = "tenant"

    slug: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class AppUser(TenantOwned, Timestamps, Base):
    __tablename__ = "app_user"
    __table_args__ = (UniqueConstraint("tenant", "sub"),)

    id: Mapped[str] = _pk("usr_")
    sub: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="viewer", nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Phase 3: the person's Zer0 delegation (identity.md C.1), encrypted with a key derived from
    # CONTENT0_SECRET_KEY; borrowed connections (Google, Figma) are exchanged from it. Never returned by the API.
    delegation_enc: Mapped[str | None] = mapped_column(Text)
    delegation_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Brand(TenantOwned, Timestamps, Base):
    __tablename__ = "brand"
    __table_args__ = (Index("ix_brand_tenant_name", "tenant", "name"),)

    id: Mapped[str] = _pk("br_")
    name: Mapped[str] = mapped_column(String(80), nullable=False)   # unique per tenant among unarchived
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)   # draft | active
    current_version_id: Mapped[str | None] = mapped_column(ID)      # -> brand_version.id
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    versions: Mapped[list[BrandVersion]] = relationship(
        back_populates="brand", cascade="all, delete-orphan", passive_deletes=True,
        order_by="BrandVersion.number",
    )
    sources: Mapped[list[BrandSource]] = relationship(
        back_populates="brand", cascade="all, delete-orphan", passive_deletes=True,
        order_by="BrandSource.created_at",
    )
    fonts: Mapped[list[BrandFont]] = relationship(
        back_populates="brand", cascade="all, delete-orphan", passive_deletes=True,
    )
    logos: Mapped[list[BrandLogo]] = relationship(
        back_populates="brand", cascade="all, delete-orphan", passive_deletes=True,
    )


class BrandVersion(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_version"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "number"),)

    id: Mapped[str] = _pk("bv_")
    brand_id: Mapped[str] = _fk("brand.id")
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    profile: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)          # BrandProfile
    design_system: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)    # DesignSystem
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    proposal_id: Mapped[str | None] = mapped_column(ID)
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)

    brand: Mapped[Brand] = relationship(back_populates="versions")


class BrandSource(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_source"
    __table_args__ = (Index("ix_brand_source_tenant_brand", "tenant", "brand_id"),)

    id: Mapped[str] = _pk("src_")
    brand_id: Mapped[str] = _fk("brand.id")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    locator: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[str | None] = mapped_column(ID)                 # -> asset_file.id
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    harvest: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    added_by_email: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    fetched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    brand: Mapped[Brand] = relationship(back_populates="sources")
    chunks: Mapped[list[KnowledgeChunk]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True,
        order_by="KnowledgeChunk.ordinal",
    )


class KnowledgeChunk(TenantOwned, Timestamps, Base):
    __tablename__ = "knowledge_chunk"
    __table_args__ = (
        Index("ix_knowledge_chunk_tenant_brand", "tenant", "brand_id"),
        Index("ix_knowledge_chunk_tenant_source", "tenant", "source_id", "ordinal"),
    )

    id: Mapped[str] = _pk("kc_")
    brand_id: Mapped[str] = _fk("brand.id")
    source_id: Mapped[str] = _fk("brand_source.id")
    ordinal: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    terms: Mapped[str] = mapped_column(Text, default="", nullable=False)

    source: Mapped[BrandSource] = relationship(back_populates="chunks")


class BrandProposal(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_proposal"
    __table_args__ = (Index("ix_brand_proposal_tenant_brand", "tenant", "brand_id", "status"),)

    id: Mapped[str] = _pk("bp_")
    brand_id: Mapped[str] = _fk("brand.id")
    job_id: Mapped[str | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(String(20), default="ready", nullable=False)
    base_version_id: Mapped[str | None] = mapped_column(ID)
    profile: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    design_system: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    issues: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    font_resolution: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    unmapped: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    changes: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    skipped_sources: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)


class AssetFile(TenantOwned, Timestamps, Base):
    __tablename__ = "asset_file"
    __table_args__ = (
        Index("ix_asset_file_tenant_kind", "tenant", "kind"),
        Index("ix_asset_file_tenant_brand", "tenant", "brand_id"),
    )

    id: Mapped[str] = _pk("f_")
    brand_id: Mapped[str | None] = mapped_column(ID)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False)   # never returned by the API
    mime: Mapped[str] = mapped_column(String(100), nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class BrandFont(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_font"
    __table_args__ = (
        UniqueConstraint("tenant", "brand_id", "family", "style", "weight_min", "weight_max"),
    )

    id: Mapped[str] = _pk("bf_")
    brand_id: Mapped[str] = _fk("brand.id")
    family: Mapped[str] = mapped_column(String(200), nullable=False)
    style: Mapped[str] = mapped_column(String(10), default="normal", nullable=False)
    weight_min: Mapped[int] = mapped_column(Integer, nullable=False)
    weight_max: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)        # bundled | upload
    bundled_key: Mapped[str | None] = mapped_column(String(80))
    file_id: Mapped[str | None] = mapped_column(ID)                        # -> asset_file.id

    brand: Mapped[Brand] = relationship(back_populates="fonts")


class BrandLogo(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_logo"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "ground"),)

    id: Mapped[str] = _pk("bl_")
    brand_id: Mapped[str] = _fk("brand.id")
    ground: Mapped[str] = mapped_column(String(10), nullable=False)        # light | dark
    file_id: Mapped[str] = mapped_column(ID, nullable=False)
    format: Mapped[str] = mapped_column(String(10), nullable=False)        # svg | png
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)

    brand: Mapped[Brand] = relationship(back_populates="logos")


class Post(TenantOwned, Timestamps, Base):
    __tablename__ = "post"
    __table_args__ = (
        Index("ix_post_tenant_brand", "tenant", "brand_id"),
        Index("ix_post_tenant_status", "tenant", "status"),
        Index("ix_post_tenant_created", "tenant", "created_at"),
        Index("ix_post_tenant_slot", "tenant", "slot_id"),
        Index("ix_post_tenant_idea", "tenant", "idea_id"),
        Index("ix_post_tenant_property_item", "tenant", "property_item_id"),
    )

    id: Mapped[str] = _pk("po_")
    brand_id: Mapped[str] = _fk("brand.id")
    brand_version_id: Mapped[str | None] = mapped_column(ID)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    topic: Mapped[str] = mapped_column(Text, default="", nullable=False)
    format: Mapped[str] = mapped_column(String(20), default="image", nullable=False)
    # What the person asked for ("auto" | image | carousel | video); `format` is the resolved one.
    requested_format: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)
    channels: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    direction: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    job_id: Mapped[str | None] = mapped_column(ID)
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    override_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(200))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Phase 2: where the post came from (set when the row is created, never changed) and its pillar.
    slot_id: Mapped[str | None] = mapped_column(ID)                 # -> calendar_slot.id
    idea_id: Mapped[str | None] = mapped_column(ID)                 # -> idea.id
    property_item_id: Mapped[str | None] = mapped_column(ID)        # -> property_item.id (the fact source)
    pillar: Mapped[str | None] = mapped_column(String(120))
    # Phase 4 (P4-U): content made elsewhere: {"files": [{file_id, name, mime}], "publish_at", "pdf_only"}
    upload: Mapped[dict[str, Any] | None] = mapped_column(JSONType)

    captions: Mapped[list[PostCaption]] = relationship(
        back_populates="post", cascade="all, delete-orphan", passive_deletes=True,
    )
    assets: Mapped[list[Asset]] = relationship(
        back_populates="post", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Asset.option_index",
    )
    revisions: Mapped[list[PostRevision]] = relationship(
        back_populates="post", cascade="all, delete-orphan", passive_deletes=True,
        order_by="PostRevision.number",
    )


class PostCaption(TenantOwned, Timestamps, Base):
    __tablename__ = "post_caption"
    __table_args__ = (UniqueConstraint("tenant", "post_id", "channel"),)

    id: Mapped[str] = _pk("pc_")
    post_id: Mapped[str] = _fk("post.id")
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    draft_score: Mapped[int | None] = mapped_column(Integer)
    review_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    flags: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)

    post: Mapped[Post] = relationship(back_populates="captions")


class Asset(TenantOwned, Timestamps, Base):
    __tablename__ = "asset"
    __table_args__ = (Index("ix_asset_tenant_post", "tenant", "post_id"),)

    id: Mapped[str] = _pk("as_")
    post_id: Mapped[str] = _fk("post.id")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)          # image | carousel | video
    option_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mode: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    design_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ready", nullable=False)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    post: Mapped[Post] = relationship(back_populates="assets")
    renditions: Mapped[list[AssetRendition]] = relationship(
        back_populates="asset", cascade="all, delete-orphan", passive_deletes=True,
        order_by="AssetRendition.slide_index",
    )
    exports: Mapped[list[AssetExport]] = relationship(
        back_populates="asset", cascade="all, delete-orphan", passive_deletes=True,
    )


class AssetRendition(TenantOwned, Timestamps, Base):
    __tablename__ = "asset_rendition"
    __table_args__ = (UniqueConstraint("tenant", "asset_id", "size_key", "slide_index"),)

    id: Mapped[str] = _pk("ar_")
    asset_id: Mapped[str] = _fk("asset.id")
    size_key: Mapped[str] = mapped_column(String(40), nullable=False)
    channels: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    slide_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    png_file_id: Mapped[str] = mapped_column(ID, nullable=False)
    preflight: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)        # PreflightReport
    dom: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)              # DomReport

    asset: Mapped[Asset] = relationship(back_populates="renditions")


class AssetExport(TenantOwned, Timestamps, Base):
    __tablename__ = "asset_export"
    __table_args__ = (UniqueConstraint("tenant", "asset_id", "size_key", "kind"),)

    id: Mapped[str] = _pk("ax_")
    asset_id: Mapped[str] = _fk("asset.id")
    size_key: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)          # mp4 | gif | poster | html | pdf
    file_id: Mapped[str] = mapped_column(ID, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    asset: Mapped[Asset] = relationship(back_populates="exports")


class PostRevision(TenantOwned, Timestamps, Base):
    __tablename__ = "post_revision"
    __table_args__ = (UniqueConstraint("tenant", "post_id", "number"),)

    id: Mapped[str] = _pk("pr_")
    post_id: Mapped[str] = _fk("post.id")
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)

    post: Mapped[Post] = relationship(back_populates="revisions")


class Reference(TenantOwned, Timestamps, Base):
    __tablename__ = "reference"
    __table_args__ = (Index("ix_reference_tenant_brand", "tenant", "brand_id"),)

    id: Mapped[str] = _pk("ref_")
    brand_id: Mapped[str] = _fk("brand.id")
    kind: Mapped[str] = mapped_column(String(10), nullable=False)          # text | url | file
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    locator: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[str | None] = mapped_column(ID)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)


class Job(TenantOwned, Timestamps, Base):
    __tablename__ = "job"
    __table_args__ = (
        Index("ix_job_tenant_status", "tenant", "status"),
        Index("ix_job_tenant_subject", "tenant", "subject_type", "subject_id"),
    )

    id: Mapped[str] = _pk("job_")
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    steps: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)   # [StepState]
    usage: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    subject_type: Mapped[str | None] = mapped_column(String(20))
    subject_id: Mapped[str | None] = mapped_column(ID)
    created_by_sub: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    created_by_email: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    created_by_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    created_by_role: Mapped[str] = mapped_column(String(20), default="viewer", nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class LlmCall(TenantOwned, Base):
    """The usage ledger: one row per attempt."""

    __tablename__ = "llm_call"
    __table_args__ = (
        Index("ix_llm_call_tenant_created", "tenant", "created_at"),
        Index("ix_llm_call_tenant_job", "tenant", "job_id"),
    )

    id: Mapped[str] = _pk("lc_")
    job_id: Mapped[str | None] = mapped_column(ID)
    purpose: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    model: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class AuditEvent(TenantOwned, Base):
    """Who did what: brand versions saved or restored, status changes, approval overrides, deletions."""

    __tablename__ = "audit_event"
    __table_args__ = (Index("ix_audit_event_tenant_subject", "tenant", "subject_type", "subject_id"),)

    id: Mapped[str] = _pk("au_")
    actor_sub: Mapped[str] = mapped_column(String(200), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_id: Mapped[str] = mapped_column(ID, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


# --- Phase 2 (migration 0002) ------------------------------------------------------------------------------------

class CalendarTheme(TenantOwned, Timestamps, Base):
    __tablename__ = "calendar_theme"
    __table_args__ = (Index("ix_calendar_theme_tenant_brand", "tenant", "brand_id", "starts_on"),)

    id: Mapped[str] = _pk("th_")
    brand_id: Mapped[str] = _fk("brand.id")
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    pillar: Mapped[str | None] = mapped_column(String(120))
    starts_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class CadenceRule(TenantOwned, Timestamps, Base):
    __tablename__ = "cadence_rule"
    __table_args__ = (Index("ix_cadence_rule_tenant_brand", "tenant", "brand_id"),)

    id: Mapped[str] = _pk("cr_")
    brand_id: Mapped[str] = _fk("brand.id")
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)              # Monday = 0
    time: Mapped[str] = mapped_column(String(5), nullable=False)               # "HH:MM", tenant time zone
    format: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)
    pillar: Mapped[str | None] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Idea(TenantOwned, Timestamps, Base):
    __tablename__ = "idea"
    __table_args__ = (Index("ix_idea_tenant_brand_status", "tenant", "brand_id", "status"),)

    id: Mapped[str] = _pk("idea_")
    brand_id: Mapped[str] = _fk("brand.id")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="person", nullable=False)
    source_ref: Mapped[str | None] = mapped_column(ID)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    priority: Mapped[str] = mapped_column(String(10), default="normal", nullable=False)   # high | normal | low
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="new", nullable=False)
    pillar: Mapped[str | None] = mapped_column(String(120))
    format: Mapped[str | None] = mapped_column(String(20))
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)


class WeeklyBatch(TenantOwned, Timestamps, Base):
    __tablename__ = "weekly_batch"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "week_start"),)

    id: Mapped[str] = _pk("wb_")
    brand_id: Mapped[str] = _fk("brand.id")
    week_start: Mapped[dt.date] = mapped_column(Date, nullable=False)          # Monday, tenant time zone
    status: Mapped[str] = mapped_column(String(20), default="proposing", nullable=False)
    job_id: Mapped[str | None] = mapped_column(ID)
    produce_job_id: Mapped[str | None] = mapped_column(ID)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType)          # BatchSummary
    coverage: Mapped[dict[str, Any] | None] = mapped_column(JSONType)         # CoverageMatrix at proposal time
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)

    items: Mapped[list[WeeklyBatchItem]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", passive_deletes=True,
    )


class CalendarSlot(TenantOwned, Timestamps, Base):
    __tablename__ = "calendar_slot"
    __table_args__ = (
        UniqueConstraint("tenant", "brand_id", "cadence_rule_id", "starts_at"),
        Index("ix_calendar_slot_tenant_brand_starts", "tenant", "brand_id", "starts_at"),
    )

    id: Mapped[str] = _pk("sl_")
    brand_id: Mapped[str] = _fk("brand.id")
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    format: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)
    pillar: Mapped[str | None] = mapped_column(String(120))
    origin: Mapped[str] = mapped_column(String(10), default="cadence", nullable=False)   # cadence | manual
    cadence_rule_id: Mapped[str | None] = mapped_column(ID)                  # null for a slot added by hand
    theme_id: Mapped[str | None] = mapped_column(ID)
    # open | proposed | accepted | produced | skipped; "removed" hides a cadence slot removed by hand (A65)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    topic: Mapped[str | None] = mapped_column(Text)
    direction: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)   # Direction
    idea_id: Mapped[str | None] = mapped_column(ID)
    post_id: Mapped[str | None] = mapped_column(ID)
    batch_id: Mapped[str | None] = mapped_column(ID)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType)           # ErrorInfo
    published_url: Mapped[str | None] = mapped_column(Text)                  # Phase 4: the live link


class WeeklyBatchItem(TenantOwned, Timestamps, Base):
    __tablename__ = "weekly_batch_item"
    __table_args__ = (UniqueConstraint("tenant", "batch_id", "slot_id"),)

    id: Mapped[str] = _pk("bi_")
    batch_id: Mapped[str] = _fk("weekly_batch.id")
    slot_id: Mapped[str] = _fk("calendar_slot.id")
    candidate: Mapped[dict[str, Any] | None] = mapped_column(JSONType)        # TopicCandidate
    alternative: Mapped[dict[str, Any] | None] = mapped_column(JSONType)      # TopicCandidate
    decision: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    choice: Mapped[str | None] = mapped_column(String(20))
    topic: Mapped[str | None] = mapped_column(Text)
    pillar: Mapped[str | None] = mapped_column(String(120))
    format: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)
    idea_id: Mapped[str | None] = mapped_column(ID)
    direction: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)   # Direction
    state: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    post_id: Mapped[str | None] = mapped_column(ID)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    note: Mapped[str | None] = mapped_column(Text)

    batch: Mapped[WeeklyBatch] = relationship(back_populates="items")


class ReviewComment(TenantOwned, Timestamps, Base):
    __tablename__ = "review_comment"
    __table_args__ = (Index("ix_review_comment_tenant_post", "tenant", "post_id", "created_at"),)

    id: Mapped[str] = _pk("cm_")
    post_id: Mapped[str] = _fk("post.id")
    parent_id: Mapped[str | None] = mapped_column(ID)
    kind: Mapped[str] = mapped_column(String(20), default="comment", nullable=False)   # comment | change_request
    anchor: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)   # CommentAnchor
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author_sub: Mapped[str] = mapped_column(String(200), nullable=False)
    author_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[str | None] = mapped_column(String(200))


class Notification(TenantOwned, Base):
    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_tenant_recipient", "tenant", "recipient_sub", "read_at"),)

    id: Mapped[str] = _pk("nt_")
    recipient_sub: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_id: Mapped[str] = mapped_column(ID, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    actor_sub: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    actor_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class Property(TenantOwned, Timestamps, Base):
    __tablename__ = "property"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "url"),)

    id: Mapped[str] = _pk("pp_")
    brand_id: Mapped[str] = _fk("brand.id")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)       # website | blog | linkedin | x | instagram
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    feed_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    last_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_good_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    items: Mapped[list[PropertyItem]] = relationship(
        back_populates="property", cascade="all, delete-orphan", passive_deletes=True,
    )


class PropertyItem(TenantOwned, Timestamps, Base):
    __tablename__ = "property_item"
    __table_args__ = (
        Index("ix_property_item_tenant_property", "tenant", "property_id", "published_at"),
        Index("ix_property_item_tenant_brand", "tenant", "brand_id"),
        Index("ix_property_item_tenant_hash", "tenant", "property_id", "content_hash"),
    )

    id: Mapped[str] = _pk("pi_")
    property_id: Mapped[str] = _fk("property.id")
    brand_id: Mapped[str] = _fk("brand.id")
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # A231: the LinkedIn activity link, whose id says when the post went live
    live_url: Mapped[str | None] = mapped_column(Text)
    # sitemap | feed | link | paste | csv | publication
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)   # sha256 of url + text: duplicates
    topics: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    pillar: Mapped[str | None] = mapped_column(String(120))
    format: Mapped[str | None] = mapped_column(String(20))
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONType)     # P4-X: numbers from a page export

    property: Mapped[Property] = relationship(back_populates="items")
    chunks: Mapped[list[PropertyItemChunk]] = relationship(
        back_populates="item", cascade="all, delete-orphan", passive_deletes=True,
        order_by="PropertyItemChunk.ordinal",
    )


class PropertyItemChunk(TenantOwned, Timestamps, Base):
    """The search index of property items ("already said"): chunked and termed like ``knowledge_chunk``."""

    __tablename__ = "property_item_chunk"
    __table_args__ = (
        Index("ix_property_item_chunk_tenant_brand", "tenant", "brand_id"),
        Index("ix_property_item_chunk_tenant_item", "tenant", "item_id", "ordinal"),
    )

    id: Mapped[str] = _pk("pic_")
    item_id: Mapped[str] = _fk("property_item.id")
    brand_id: Mapped[str] = _fk("brand.id")
    ordinal: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    terms: Mapped[str] = mapped_column(Text, default="", nullable=False)

    item: Mapped[PropertyItem] = relationship(back_populates="chunks")


class RepurposeCandidate(TenantOwned, Timestamps, Base):
    __tablename__ = "repurpose_candidate"
    __table_args__ = (Index("ix_repurpose_candidate_tenant_item", "tenant", "item_id", "status"),)

    id: Mapped[str] = _pk("rc_")
    item_id: Mapped[str] = _fk("property_item.id")
    job_id: Mapped[str | None] = mapped_column(ID)
    point: Mapped[str] = mapped_column(Text, nullable=False)
    passage: Mapped[str] = mapped_column(Text, nullable=False)          # verbatim from the item
    format: Mapped[str] = mapped_column(String(20), nullable=False)
    slide_points: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="new", nullable=False)   # new | picked | dismissed
    idea_id: Mapped[str | None] = mapped_column(ID)
    post_id: Mapped[str | None] = mapped_column(ID)


class BrandMemory(TenantOwned, Timestamps, Base):
    __tablename__ = "brand_memory"
    __table_args__ = (Index("ix_brand_memory_tenant_brand", "tenant", "brand_id", "enabled"),)

    id: Mapped[str] = _pk("bm_")
    brand_id: Mapped[str] = _fk("brand.id")
    kind: Mapped[str] = mapped_column(String(20), default="preference", nullable=False)   # preference | what_works
    text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)   # MemoryEvidence
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(20), default="learned", nullable=False)        # learned | edited
    job_id: Mapped[str | None] = mapped_column(ID)
    edited_by: Mapped[str | None] = mapped_column(String(200))


# --- Phase 4 (migration 0004): publishing and performance -----------------------------------------------------

class ChannelAccount(TenantOwned, Timestamps, Base):
    """Per brand and channel: the account's handle and page address, and how it is posted (A61)."""

    __tablename__ = "channel_account"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "channel"),)

    id: Mapped[str] = _pk("ca_")
    brand_id: Mapped[str] = _fk("brand.id")
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    handle: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    page_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="by_hand", nullable=False)     # by_hand | publisher
    # A229: the posting-service account picked for this brand and channel (Zernio account id, name, kind, URN)
    service: Mapped[str | None] = mapped_column(String(20))
    external_account_id: Mapped[str | None] = mapped_column(String(100))
    account_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    account_kind: Mapped[str | None] = mapped_column(String(20))              # organization | personal | profile
    account_urn: Mapped[str | None] = mapped_column(String(200))
    account_state: Mapped[str | None] = mapped_column(String(20))             # connected | needs_reconnect | error
    account_reason: Mapped[str | None] = mapped_column(Text)


class Publication(TenantOwned, Timestamps, Base):
    """One post on one channel: when it goes out, how, and its live link once published."""

    __tablename__ = "publication"
    __table_args__ = (
        UniqueConstraint("tenant", "post_id", "channel"),
        Index("ix_publication_tenant_status_at", "tenant", "status", "scheduled_at"),
    )

    id: Mapped[str] = _pk("pub_")
    post_id: Mapped[str] = _fk("post.id")
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    slot_id: Mapped[str | None] = mapped_column(ID)
    # scheduled | ready_to_post | publishing | published | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="scheduled", nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="by_hand", nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    url: Mapped[str | None] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    published_by: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONType)           # ErrorInfo
    # A224/A225: the hand-off to a posting service. service_state: none | submitting | accepted | unknown |
    # cancel_pending (a remote delete still to send)
    service: Mapped[str | None] = mapped_column(String(20))
    service_post_id: Mapped[str | None] = mapped_column(String(100))
    service_state: Mapped[str] = mapped_column(String(20), default="none", nullable=False)
    service_account_id: Mapped[str | None] = mapped_column(String(100))
    service_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # A236: the last reading of the page did not list this published post (deleted there?); NULL once it is seen
    missing_since: Mapped[datetime | None] = mapped_column(UTCDateTime)


class MetricSnapshot(TenantOwned, Timestamps, Base):
    """Numbers of one publication at one time, with their origin; a number nobody gave stays NULL."""

    __tablename__ = "metric_snapshot"
    __table_args__ = (
        Index("ix_metric_snapshot_tenant_publication", "tenant", "publication_id", "captured_at"),
        Index("ix_metric_snapshot_tenant_post", "tenant", "post_id"),
    )

    id: Mapped[str] = _pk("ms_")
    publication_id: Mapped[str] = _fk("publication.id")
    post_id: Mapped[str] = mapped_column(ID, nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    origin: Mapped[str] = mapped_column(String(10), default="typed", nullable=False)    # typed | csv | source
    impressions: Mapped[int | None] = mapped_column(Integer)
    reactions: Mapped[int | None] = mapped_column(Integer)
    comments: Mapped[int | None] = mapped_column(Integer)
    shares: Mapped[int | None] = mapped_column(Integer)
    clicks: Mapped[int | None] = mapped_column(Integer)
    saves: Mapped[int | None] = mapped_column(Integer)
    follows: Mapped[int | None] = mapped_column(Integer)
    entered_by: Mapped[str | None] = mapped_column(String(200))


class PostingConnection(TenantOwned, Timestamps, Base):
    """A223: a posting service connected by pasting its API key, for the tenant (``brand_id`` NULL) or one brand.
    The key and the webhook secret are encrypted at rest (Fernet, purpose ``posting_key``)."""

    __tablename__ = "posting_connection"
    __table_args__ = (UniqueConstraint("tenant", "service", "brand_id"),)

    id: Mapped[str] = _pk("pc_")
    service: Mapped[str] = mapped_column(String(20), nullable=False)            # zernio (ayrshare later)
    brand_id: Mapped[str | None] = _fk("brand.id", nullable=True)
    key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    key_hint: Mapped[str] = mapped_column(String(8), default="", nullable=False)  # the last 4 characters
    profile_id: Mapped[str | None] = mapped_column(String(100))
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text)
    webhook_id: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(20), default="connected", nullable=False)   # connected | error
    reason: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)


class ItemMetric(TenantOwned, Base):
    """A227: the numbers of one property item (a page post) at one capture time, with their origin."""

    __tablename__ = "item_metric"
    __table_args__ = (Index("ix_item_metric_tenant_item", "tenant", "property_item_id", "captured_at"),)

    id: Mapped[str] = _pk("im_")
    property_item_id: Mapped[str] = _fk("property_item.id")
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    origin: Mapped[str] = mapped_column(String(10), default="service", nullable=False)   # service | export
    impressions: Mapped[int | None] = mapped_column(Integer)
    reactions: Mapped[int | None] = mapped_column(Integer)
    comments: Mapped[int | None] = mapped_column(Integer)
    shares: Mapped[int | None] = mapped_column(Integer)
    clicks: Mapped[int | None] = mapped_column(Integer)
    saves: Mapped[int | None] = mapped_column(Integer)
    follows: Mapped[int | None] = mapped_column(Integer)


class ExternalPost(TenantOwned, Timestamps, Base):
    """A230: a post scheduled on a brand's page in the posting service that content0 did not make (scheduled in
    Zernio's own screens), shown read-only on the Calendar. Replaced on every read of the page's property."""

    __tablename__ = "external_post"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "service", "service_post_id"),)

    id: Mapped[str] = _pk("xp_")
    brand_id: Mapped[str] = _fk("brand.id")
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    service: Mapped[str] = mapped_column(String(20), nullable=False)
    service_post_id: Mapped[str] = mapped_column(String(100), nullable=False)
    account_id: Mapped[str | None] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    read_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class ToolConnection(TenantOwned, Timestamps, Base):
    """A232: a design tool connected by pasting its access token (``figma``). The token is encrypted at rest
    (Fernet, purpose ``tool_token``) and never returned; ``token_hint`` is its last 4 characters."""

    __tablename__ = "tool_connection"
    __table_args__ = (UniqueConstraint("tenant", "tool"),)

    id: Mapped[str] = _pk("tc_")
    tool: Mapped[str] = mapped_column(String(20), nullable=False)
    token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    token_hint: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    account: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(200), default="", nullable=False)


class FigmaFile(TenantOwned, Timestamps, Base):
    """A234: a Figma file a brand's premade posts live in, as last read (Figma is asked again only on "Refresh").
    ``pages``: ``[{id, name}]``; ``frames`` of the chosen page: ``[{id, name, section, width, height, post_like,
    thumb}]`` with ``thumb`` a stored file id or null."""

    __tablename__ = "figma_file"
    __table_args__ = (UniqueConstraint("tenant", "brand_id", "file_key"),)

    id: Mapped[str] = _pk("ff_")
    brand_id: Mapped[str] = _fk("brand.id")
    file_key: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    version: Mapped[str] = mapped_column(String(100), default="", nullable=False)     # Figma's version when read
    page_id: Mapped[str | None] = mapped_column(String(64))
    pages: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    frames: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    read_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class WebhookEvent(TenantOwned, Base):
    """A226: a posting-service webhook event already applied (its id), so a redelivery is ignored."""

    __tablename__ = "webhook_event"
    __table_args__ = (UniqueConstraint("tenant", "event_id"),)

    id: Mapped[str] = _pk("we_")
    event_id: Mapped[str] = mapped_column(String(100), nullable=False)
    connection_id: Mapped[str] = mapped_column(ID, nullable=False)
    event: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

