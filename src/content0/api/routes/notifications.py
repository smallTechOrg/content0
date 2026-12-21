"""In-app notifications of the caller (api.md › Notifications). Slice P2-0 declares the routes; slice P2-C
replaces the bodies."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.contracts.api import Envelope, Page
from content0.contracts.review import MarkedRead, MarkRead, Notification, UnreadCount
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_viewer

router = APIRouter(tags=["review"])

NOT_BUILT = "Notifications"


@router.get("/notifications", response_model=Envelope[Page[Notification]])
def list_notifications(unread: bool = False, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
                       ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/notifications/unread-count", response_model=Envelope[UnreadCount])
def unread_count(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/notifications/read", response_model=Envelope[MarkedRead])
def mark_read(body: MarkRead, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
