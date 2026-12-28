"""The posting service (A222-A229): the key, a brand's accounts and channels, connect links, upcoming posts, and
reading a social property from the service."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Envelope
from content0.contracts.base import Channel
from content0.contracts.posting import (
    BrandPosting,
    ConnectLink,
    ConnectLinkRequest,
    PickAccount,
    PostingKeyUpdate,
    PostingServiceState,
    ServiceReadResult,
    UpcomingItem,
)
from content0.contracts.publishing import ChannelAccount
from content0.properties import service_reader
from content0.publishing import posting, service
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["posting"])


@router.get("/posting-service", response_model=Envelope[PostingServiceState])
def get_state(brand_id: str | None = Query(default=None, max_length=40),
              ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(posting.service_state(ctx, brand_id))


@router.put("/posting-service", response_model=Envelope[PostingServiceState])
def save_key(body: PostingKeyUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    """Paste the service's API key (checked by listing its accounts; kept encrypted; shown again only as its last
    4 characters). With ``brand_id`` the key is that brand's own."""
    return ok(posting.save_key(ctx, body))


@router.delete("/posting-service", response_model=Envelope[PostingServiceState])
def remove_key(brand_id: str | None = Query(default=None, max_length=40),
               ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(posting.remove_key(ctx, brand_id))


@router.get("/brands/{brand_id}/posting", response_model=Envelope[BrandPosting])
def brand_posting(brand_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    """The accounts the key sees and what each of the brand's channels posts through, with their states."""
    return ok(posting.brand_posting(ctx, brand_id))


@router.post("/posting-service/connect-link", response_model=Envelope[ConnectLink])
def connect_link(body: ConnectLinkRequest, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(ConnectLink(url=posting.connect_link(ctx, body.brand_id, body.channel, reconnect=body.reconnect)))


@router.put("/brands/{brand_id}/channel-accounts/{channel}/service-account",
            response_model=Envelope[list[ChannelAccount]])
def pick_account(brand_id: str, channel: Channel, body: PickAccount,
                 ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    posting.pick_account(ctx, brand_id, channel, body.account_id)
    return ok(service.channel_accounts(ctx, brand_id))


@router.get("/publishing/upcoming", response_model=Envelope[list[UpcomingItem]])
def upcoming(start: dt.date | None = Query(default=None, alias="from"), end: dt.date | None = Query(default=None,
             alias="to"), ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    """Scheduled publications between two dates (default: the next 6 weeks), for the Calendar."""
    return ok(service.upcoming(ctx, start, end))


@router.post("/properties/{property_id}/read-service", response_model=Envelope[ServiceReadResult])
def read_service(property_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """A227: the page's posts (made through content0 or not) and their numbers, from the posting service."""
    return ok(service_reader.read_from_service(ctx, property_id))
