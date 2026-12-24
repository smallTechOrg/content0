"""Provider interfaces. ``registry.py`` picks the implementation per deployment.

No client for any network's API lives here or anywhere else (A52): ``Publisher`` and
``PerformanceSource`` are the only hand-off points, and both start as "none connected".
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from content0.contracts.api import ChannelPack, ConnState
from content0.contracts.base import Channel, ErrorInfo, UtcDateTime
from content0.errors import AppError
from content0.tenancy.context import TenantContext

ConnectionState = ConnState     # {state: connected | not_connected | unavailable, reason, action_url?}


class SourceError(AppError):
    """A source could not be fetched. ``code`` e.g. ``source_blocked``, ``needs_connection``, ``fetch_failed``."""

    def __init__(self, code: str, message: str, *, hint: str | None = None, status: int = 422) -> None:
        super().__init__(code, message, hint, status)


class SourceRef(BaseModel):
    """What a provider needs to fetch one source (a brand source, a reference, a property)."""

    kind: str                        # "paste" | "upload" | "url" | "website" | "google_doc" | "figma"
    title: str = ""
    locator: str | None = None       # URL or document link
    file_id: str | None = None       # the uploaded original
    text: str | None = None          # pasted text
    source_id: str | None = None
    max_pages: int | None = None     # website crawl bound
    brand_id: str | None = None      # the brand the source belongs to (Figma logos and frames are stored for it)
    on_behalf_of: str | None = None  # email of whoever added the source: a job with no person borrows as them


class SourceContent(BaseModel):
    title: str
    text: str
    content_hash: str
    harvest: dict[str, Any] = {}     # optional structured finds: {"colors": [...], "font_families": [...]}
    fetched_at: UtcDateTime


class BorrowedToken(BaseModel):
    access_token: str = Field(repr=False)            # never logged
    token_type: str = "Bearer"
    expires_at: UtcDateTime
    scope: str = ""
    account: str | None = None
    header_name: str = "Authorization"   # Figma lends a personal access token sent as ``X-Figma-Token``
    organization_urn: str | None = None  # LinkedIn (P4-L): the page the lent token posts as

    def headers(self) -> dict[str, str]:
        """The request header that carries the token."""
        if self.header_name.lower() == "authorization":
            return {"Authorization": f"{self.token_type or 'Bearer'} {self.access_token}"}
        return {self.header_name: self.access_token}


class ActivityItem(BaseModel):
    id: str
    agent: str
    title: str
    text: str
    url: str | None = None
    occurred_at: UtcDateTime


class ContextSourceProvider(Protocol):        # brand sources, references, properties
    kinds: frozenset[str]                     # e.g. {"paste", "upload", "url", "website"}

    def state(self, ctx: TenantContext) -> ConnectionState: ...

    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent: ...   # raises SourceError


class ConnectionProvider(Protocol):           # short-lived tokens borrowed for an external system
    def state(self, ctx: TenantContext, target: str) -> ConnectionState: ...

    async def access_token(self, ctx: TenantContext, target: str, scopes: list[str]) -> BorrowedToken: ...


class ActivityProvider(Protocol):             # Phase 3: company activity through Zer0's agents
    def state(self, ctx: TenantContext) -> ConnectionState: ...

    async def recent(self, ctx: TenantContext, since: datetime, limit: int) -> list[ActivityItem]: ...


# --- the two hand-off points for publishing and performance (used from Phase 4) ---------------------

class PublishRequest(BaseModel):
    publication_id: str
    post_id: str
    account: str | None              # the channel account's handle or page address, as the admin entered it
    pack: ChannelPack                # channel, caption, hashtags, files in posting order (file ids)
    idempotency_key: str             # stable per publication; the same key must never produce a second post
    title: str = ""                  # the post's title (a document's or video's title on the network)
    on_behalf_of: str | None = None  # email of the person the hand-off acts for (a borrowed connection's subject)


class PublishResult(BaseModel):
    status: Literal["published", "failed"]
    url: str | None = None           # the live link, required when published
    external_id: str | None = None
    published_at: UtcDateTime | None = None
    error: ErrorInfo | None = None   # required when failed
    retryable: bool = False


class PublishedRef(BaseModel):
    publication_id: str
    channel: Channel
    url: str
    published_at: UtcDateTime


class MetricReading(BaseModel):      # any number may be absent
    publication_id: str
    captured_at: UtcDateTime
    impressions: int | None = None
    reactions: int | None = None
    comments: int | None = None
    shares: int | None = None
    clicks: int | None = None
    saves: int | None = None
    follows: int | None = None


class Publisher(Protocol):                    # ONE interface for every channel
    key: str                                  # the value of CONTENT0_PUBLISHER

    def state(self, ctx: TenantContext) -> ConnectionState: ...

    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult: ...


class PerformanceSource(Protocol):            # ONE interface for every channel
    key: str                                  # the value of CONTENT0_PERFORMANCE_SOURCE

    def state(self, ctx: TenantContext) -> ConnectionState: ...

    async def fetch(self, ctx: TenantContext, refs: list[PublishedRef]) -> list[MetricReading]: ...


MetricsSource = PerformanceSource             # the owner's name for it (A197); one protocol, two names
