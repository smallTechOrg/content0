"""FastAPI dependencies: resolve the TenantContext, check the minimum role."""

from __future__ import annotations

from fastapi import Depends, Request

from content0.auth import session as web_session
from content0.config import get_settings
from content0.errors import Unauthenticated
from content0.logging import bind_tenant, get_logger
from content0.tenancy.context import DEV_ACTOR, TenantContext, require_role

log = get_logger(__name__)


def get_ctx(request: Request) -> TenantContext:
    """Developer mode: the one default tenant, actor ``dev``, role ``admin``. Nothing in the request can
    change it. Zer0 mode: the ``content0_session`` cookie set at sign-in (``auth/session.py``); missing,
    tampered, expired or for a tenant no longer served answers 401 with the sign-in address."""
    settings = get_settings()
    if settings.developer_mode:
        ctx = TenantContext(tenant=settings.default_tenant, actor=DEV_ACTOR, role="admin", source="dev")
        bind_tenant(ctx.tenant, ctx.actor.sub)
        return ctx
    raw = request.cookies.get(web_session.COOKIE)
    found = web_session.read(settings, raw)
    if found is not None:
        if found.due(settings):
            request.state.session_recheck = True     # the answer asks the web app to reload (re-check with Zer0)
        bind_tenant(found.ctx.tenant, found.ctx.actor.sub)
        return found.ctx
    log.info("tenant_denied", reason="invalid_session" if raw else "no_session")
    raise Unauthenticated("Sign in through Zer0 to use content0.", details={"login_url": "/auth/zer0/start"})


def _bound(ctx: TenantContext) -> TenantContext:
    bind_tenant(ctx.tenant, ctx.actor.sub)
    return ctx


def require_viewer(ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
    require_role(ctx, "viewer")
    return _bound(ctx)


def require_editor(ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
    require_role(ctx, "editor")
    return _bound(ctx)


def require_admin(ctx: TenantContext = Depends(get_ctx)) -> TenantContext:
    require_role(ctx, "admin")
    return _bound(ctx)
