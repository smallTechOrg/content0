"""Publishing (Phase 4): schedule, due today, mark as published, hand-off actions, channel accounts."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Envelope
from content0.contracts.base import Channel
from content0.contracts.publishing import (
    ApproveAndSchedule,
    ChannelAccount,
    ChannelAccountUpdate,
    DueToday,
    MarkPublished,
    PublishingState,
    ScheduleRequest,
)
from content0.publishing import service
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["publishing"])


@router.get("/posts/{post_id}/publishing", response_model=Envelope[PublishingState])
def get_publishing(post_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.publishing_state(ctx, post_id))


@router.put("/posts/{post_id}/schedule", response_model=Envelope[PublishingState])
def schedule(post_id: str, body: ScheduleRequest, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.schedule(ctx, post_id, body))


@router.post("/posts/{post_id}/approve-and-schedule", response_model=Envelope[PublishingState])
def approve_and_schedule(post_id: str, body: ApproveAndSchedule,
                         ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    """A235: a finished draft goes on the schedule in one step."""
    return ok(service.approve_and_schedule(ctx, post_id, body))


@router.delete("/posts/{post_id}/schedule", response_model=Envelope[PublishingState])
def unschedule(post_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.unschedule(ctx, post_id))


@router.post("/posts/{post_id}/publications/{channel}/published", response_model=Envelope[PublishingState])
def mark_published(post_id: str, channel: Channel, body: MarkPublished,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.mark_published(ctx, post_id, channel, body))


@router.delete("/posts/{post_id}/publications/{channel}/published", response_model=Envelope[PublishingState])
def unmark_published(post_id: str, channel: Channel, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.unmark_published(ctx, post_id, channel))


@router.post("/posts/{post_id}/publications/{channel}/deleted", response_model=Envelope[PublishingState])
def mark_deleted(post_id: str, channel: Channel, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """A236: the live post was deleted on the channel; it can be scheduled again."""
    return ok(service.mark_deleted(ctx, post_id, channel))


@router.post("/posts/{post_id}/publications/{channel}/removed", response_model=Envelope[PublishingState])
def confirm_removed(post_id: str, channel: Channel, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """A237: the person deleted the scheduled copy in Zernio, whose account content0 cannot reach any more."""
    return ok(service.confirm_removed(ctx, post_id, channel))


@router.post("/publications/{publication_id}/retry", response_model=Envelope[PublishingState])
def retry(publication_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.retry(ctx, publication_id))


@router.post("/publications/{publication_id}/by-hand", response_model=Envelope[PublishingState])
def by_hand(publication_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.by_hand(ctx, publication_id))


@router.get("/publishing/due", response_model=Envelope[DueToday])
def due_today(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.due_today(ctx))


@router.get("/brands/{brand_id}/channel-accounts", response_model=Envelope[list[ChannelAccount]])
def channel_accounts(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.channel_accounts(ctx, brand_id))


@router.put("/brands/{brand_id}/channel-accounts/{channel}", response_model=Envelope[list[ChannelAccount]])
def set_channel_account(brand_id: str, channel: Channel, body: ChannelAccountUpdate,
                        ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.set_channel_account(ctx, brand_id, channel, body))


@router.post("/posts/{post_id}/publications/{channel}/publish", response_model=Envelope[PublishingState])
def publish_now(post_id: str, channel: Channel, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """P4-L: post this channel now through the connected publisher (LinkedIn pages), after the person confirmed."""
    return ok(service.publish_now(ctx, post_id, channel))
