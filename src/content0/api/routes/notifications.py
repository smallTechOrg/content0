"""In-app notifications of the caller (api.md › Notifications; slice P2-C)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.contracts.api import Envelope, Page
from content0.contracts.review import MarkedRead, MarkRead, Notification, UnreadCount
from content0.review import notifications
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_viewer

router = APIRouter(tags=["review"])


@router.get("/notifications", response_model=Envelope[Page[Notification]])
def list_notifications(unread: bool = False, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
                       ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = notifications.list_notifications(ctx, unread=unread, limit=limit, offset=offset)
    return page(items, total)


@router.get("/notifications/unread-count", response_model=Envelope[UnreadCount])
def unread_count(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(UnreadCount(unread=notifications.unread_count(ctx)))


@router.post("/notifications/read", response_model=Envelope[MarkedRead])
def mark_read(body: MarkRead, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(MarkedRead(marked=notifications.mark_read(ctx, body)))
