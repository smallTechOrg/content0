"""All ORM models (data.md). Phase 1 tables; later phases add theirs with their own migrations.

Every model except ``Tenant`` inherits ``TenantOwned``; ``tenant`` is the first column of every composite
index and unique constraint. JSON columns hold validated contract models (``contracts/``) and are not
mutation-tracked: assign a new value to save a change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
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
