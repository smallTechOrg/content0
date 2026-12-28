"""Posting-service shapes (A222-A229; api.md › Posting service). ``frontend/src/api/types.ts`` mirrors them."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from content0.contracts.base import ApiModel, Channel, UtcDateTime
from content0.contracts.publishing import PublicationStatus

ServiceName = Literal["zernio"]
ServiceSource = Literal["brand", "tenant", "deployment", "none"]
ChannelState = Literal["not_connected", "connected", "needs_reconnect", "error"]

__all__ = [
    "BrandPosting", "ChannelConnection", "ConnectLink", "ConnectLinkRequest", "PickAccount", "PostingKeyUpdate",
    "PostingServiceState", "ServiceAccountView", "ServiceReadResult", "UpcomingItem",
]


class PostingKeyUpdate(ApiModel):
    service: ServiceName = "zernio"
    api_key: str = Field(min_length=8, max_length=400)
    brand_id: str | None = Field(default=None, max_length=40)    # a brand's own key (override); default: the tenant


class PostingServiceState(ApiModel):
    service: ServiceName
    label: str                                    # "Zernio"
    state: Literal["connected", "not_connected", "error"]
    source: ServiceSource                         # where the key in use comes from
    key_hint: str                                 # the key's last 4 characters, or ""
    reason: str                                   # what it means / what to do
    webhook_url: str | None                       # where Zernio calls content0 (shown to paste into Zernio by hand)
    webhook_registered: bool
    brand_overrides: list[str]                    # brands with their own key


class ServiceAccountView(ApiModel):
    id: str
    channel: Channel | None                       # None: a platform content0 does not post to
    platform: str
    name: str
    handle: str
    url: str
    kind: str                                     # organization | personal | profile
    state: Literal["connected", "needs_reconnect", "error"]
    reason: str | None
    followers: int | None
    pickable: bool                                # a LinkedIn personal profile cannot be the company page
    note: str | None


class ChannelConnection(ApiModel):
    channel: Channel
    state: ChannelState
    account_id: str | None
    account_name: str
    account_kind: str | None
    reason: str | None


class BrandPosting(ApiModel):
    brand_id: str
    service: PostingServiceState
    accounts: list[ServiceAccountView]            # every account the key can see (empty when not connected)
    channels: list[ChannelConnection]             # linkedin, x, instagram: what this brand posts through
    accounts_error: str | None = None             # Zernio could not be read (shown; the picks stay)


class ConnectLinkRequest(ApiModel):
    brand_id: str = Field(max_length=40)
    channel: Channel
    reconnect: bool = False


class ConnectLink(ApiModel):
    url: str


class PickAccount(ApiModel):
    account_id: str | None = Field(default=None, max_length=100)   # None: post this channel by hand again


class ServiceReadResult(ApiModel):
    property_id: str
    imported: int                                 # page posts new to the property
    updated: int                                  # already there: numbers (and text) updated
    numbers: int                                  # readings stored for content0's own publications
    account_name: str
    scheduled: int = 0                            # A230: posts scheduled on the page outside content0, now
    missing: int = 0                              # A236: posts content0 published that the page no longer lists


class UpcomingItem(ApiModel):
    publication_id: str
    post_id: str
    title: str
    brand_id: str
    channel: Channel
    status: PublicationStatus
    scheduled_at: UtcDateTime
    service: str | None                           # "zernio" when handed over (it goes out even if content0 is down)
    handed_over: bool
