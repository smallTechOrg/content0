"""FastAPI dependencies: resolve the TenantContext, check the minimum role."""

from __future__ import annotations

from fastapi import Depends

from content0.config import get_settings
from content0.errors import Unauthenticated
from content0.logging import bind_tenant, get_logger
from content0.tenancy.context import DEV_ACTOR, TenantContext, require_role

log = get_logger(__name__)


def get_ctx() -> TenantContext:
    """Developer mode: the one default tenant, actor ``dev``, role ``admin``. Nothing in the request can
    change it. Zer0 mode (Phase 3) resolves the session cookie here; until then it answers 401."""
    settings = get_settings()
    if settings.developer_mode:
        ctx = TenantContext(tenant=settings.default_tenant, actor=DEV_ACTOR, role="admin", source="dev")
        bind_tenant(ctx.tenant, ctx.actor.sub)
        return ctx
    log.info("tenant_denied", reason="no_session")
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
