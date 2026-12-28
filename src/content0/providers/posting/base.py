"""The posting-service interface (A222): one protocol, one implementation per service (Zernio now; Ayrshare is the
documented fallback). The core never imports a service module: ``registry.service_for`` builds one from a key.

Channels are content0's (``linkedin``, ``x``, ``instagram``); each service maps them to its own platform names.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

AccountState = Literal["connected", "needs_reconnect", "error"]
MediaType = Literal["image", "video", "gif", "document"]


class ServiceError(Exception):
    """A posting-service answer that is not a success, in plain words.

    ``retryable``: trying again later can help (429, 5xx, timeouts). ``unclear``: the request may have been applied
    even though no answer came back (a timeout or a 5xx on a write); the caller must reconcile before retrying.
    """

    def __init__(self, code: str, message: str, *, retryable: bool = False, unclear: bool = False,
                 status: int | None = None, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable, self.unclear = code, message, retryable, unclear
        self.status, self.retry_after = status, retry_after


@dataclass
class ServiceAccount:
    id: str
    channel: str | None              # linkedin | x | instagram, None for a platform content0 does not post to
    platform: str                    # the service's own name (``twitter``)
    name: str
    handle: str
    url: str
    kind: str                        # organization | personal | profile
    urn: str | None
    state: AccountState
    reason: str | None = None
    followers: int | None = None


@dataclass
class MediaRef:
    type: MediaType
    url: str                         # a public HTTPS URL the service can fetch (an upload's public URL)
    title: str | None = None


@dataclass
class ServicePostRequest:
    channel: str
    account_id: str
    caption: str
    media: list[MediaRef]
    key: str                         # the publication's idempotency key: Idempotency-Key and externalId
    publish_now: bool = False
    scheduled_for: datetime | None = None
    account_urn: str | None = None   # LinkedIn: the organisation the post goes out as
    title: str = ""
    document_title: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class ServicePost:
    id: str
    status: str                      # draft | scheduled | publishing | published | partial | failed | cancelled
    key: str | None = None
    scheduled_for: datetime | None = None
    url: str | None = None           # the live link once published
    platform_post_id: str | None = None
    published_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
    account_id: str | None = None
    text: str = ""                   # the post's text (``content``)


@dataclass
class Numbers:
    impressions: int | None = None
    reactions: int | None = None
    comments: int | None = None
    shares: int | None = None
    clicks: int | None = None
    saves: int | None = None
    follows: int | None = None

    def as_dict(self) -> dict[str, int | None]:
        return dict(self.__dict__)


@dataclass
class PagePost:
    """One post on a connected account as the platform shows it, made through the service or not."""

    id: str
    url: str
    text: str
    published_at: datetime | None
    media_type: str | None           # text | image | carousel | video
    service_post_id: str | None      # set when the post was made through the service
    numbers: Numbers
    captured_at: datetime | None = None


@dataclass
class LivePosts:
    """What the platform itself lists on the page right now, newest first (no numbers)."""

    posts: list[tuple[str, str, datetime | None]]     # (link or platform id, text, created)
    complete: bool                                    # False: the page has older posts than these


class PostingService(Protocol):
    name: str                        # "zernio"

    async def list_accounts(self) -> list[ServiceAccount]: ...

    async def connect_url(self, channel: str, redirect_url: str | None,
                          reconnect_account_id: str | None = None) -> str: ...

    async def upload(self, filename: str, mime: str, data: bytes) -> str: ...      # -> public URL

    async def create_post(self, request: ServicePostRequest) -> ServicePost: ...

    async def get_post(self, post_id: str) -> ServicePost | None: ...

    async def find_by_key(self, key: str) -> ServicePost | None: ...

    async def reschedule(self, post_id: str, at: datetime) -> ServicePost: ...

    async def delete_post(self, post_id: str) -> bool: ...      # False: the service knows no such post

    async def page_posts(self, account_id: str, since: datetime) -> list[PagePost]: ...

    async def live_posts(self, account_id: str) -> LivePosts: ...

    async def scheduled_posts(self, account_id: str) -> list[ServicePost]: ...     # still to go out, any origin

    async def register_webhook(self, url: str, secret: str, events: list[str]) -> str: ...
