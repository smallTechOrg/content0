"""``GET /api/session``: who is signed in, what works, the state of every connection."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select

from content0.api.envelope import ok
from content0.channels import CHANNEL_ORDER, CHANNELS
from content0.clock import utc_now
from content0.contracts.api import (
    Capabilities,
    ChannelInfoView,
    Connections,
    Envelope,
    Session,
    SessionUser,
    VideoCapability,
)
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.render.export import FFMPEG_MISSING_REASON, ffmpeg_path
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_viewer

router = APIRouter(tags=["service"])


def _remember_user(ctx: TenantContext) -> None:
    """``app_user``: people seen in this tenant, keyed by ``sub``."""
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is None:
            user = AppUser(sub=ctx.actor.sub)
            session.add(user)
        user.email, user.name, user.role, user.last_seen_at = ctx.actor.email, ctx.actor.name, ctx.role, utc_now()


@router.get("/session", response_model=Envelope[Session])
def get_session(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    deps = get_deps()
    settings = deps.settings
    _remember_user(ctx)
    video = (VideoCapability(available=True) if ffmpeg_path(settings) is not None
             else VideoCapability(available=False, reason=FFMPEG_MISSING_REASON))
    connections = deps.providers.connections
    return ok(Session(
        tenant=ctx.tenant,
        user=SessionUser(sub=ctx.actor.sub, email=ctx.actor.email, name=ctx.actor.name),
        role=ctx.role,
        mode="dev" if ctx.source == "dev" else "zer0",
        llm_configured=settings.llm_configured,
        capabilities=Capabilities(video=video, linkedin_api=settings.publisher == "linkedin",
                                  create=settings.create_enabled),
        connections=Connections(google=connections.state(ctx, "google"), figma=connections.state(ctx, "figma"),
                                publisher=deps.providers.publisher.state(ctx),
                                performance=deps.providers.performance.state(ctx)),
        channels=[ChannelInfoView(key=key, label=CHANNELS[key].label, caption_limit=CHANNELS[key].caption_limit)
                  for key in CHANNEL_ORDER],
    ))
