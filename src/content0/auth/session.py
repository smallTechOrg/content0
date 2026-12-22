"""content0's own session after a sign-in through Zer0 (identity.md B.5, B.6).

The cookie ``content0_session`` is a Fernet token (purpose ``session``, so a pending or delegation value cannot be
replayed as one) of ``{tenant, sub, email, name, role, iat, exp}``. It is stateless (A160): logout clears it, and
a role changed in Zer0 takes effect at the next sign-in or when the session ends (``CONTENT0_SESSION_HOURS``).
HttpOnly, SameSite=Lax, Secure when ``CONTENT0_COOKIE_SECURE`` is true or the public URL is https.
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import Response
from sqlalchemy import select

from content0.auth.crypto import InvalidToken, fernet
from content0.clock import utc_now
from content0.config import Settings
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.tenancy.context import ROLES, Actor, TenantContext, is_tenant_slug

COOKIE = "content0_session"
PURPOSE = "session"


def cookie_secure(settings: Settings) -> bool:
    return bool(settings.cookie_secure or settings.public_url.lower().startswith("https://"))


def session_seconds(settings: Settings) -> int:
    return max(1, int(settings.session_hours)) * 3600


def serves(settings: Settings, tenant: str) -> bool:
    served = settings.served_tenants
    return "*" in served or tenant in served


def encode(settings: Settings, ctx: TenantContext, *, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    payload = {"tenant": ctx.tenant, "sub": ctx.actor.sub, "email": ctx.actor.email, "name": ctx.actor.name,
               "role": ctx.role, "iat": issued, "exp": issued + session_seconds(settings)}
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return fernet(settings, PURPOSE).encrypt(data).decode("ascii")


def decode(settings: Settings, raw: str | None, *, now: float | None = None) -> TenantContext | None:
    """The context in a session cookie, or None (missing, tampered, expired, or for a tenant no longer served)."""
    if not raw or len(raw) > 4096:
        return None
    try:
        data: Any = json.loads(fernet(settings, PURPOSE).decrypt(raw.encode("ascii"), ttl=session_seconds(settings)))
    except (InvalidToken, ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    stamp = now if now is not None else time.time()
    exp = data.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= stamp:
        return None
    tenant, sub, role = data.get("tenant"), data.get("sub"), data.get("role")
    if not isinstance(tenant, str) or not is_tenant_slug(tenant) or not serves(settings, tenant):
        return None
    if not isinstance(sub, str) or not sub or role not in ROLES:
        return None
    actor = Actor(sub=sub, email=str(data.get("email") or ""), name=str(data.get("name") or ""))
    return TenantContext(tenant=tenant, actor=actor, role=role, source="web")


def set_cookie(response: Response, settings: Settings, ctx: TenantContext) -> None:
    response.set_cookie(COOKIE, encode(settings, ctx), max_age=session_seconds(settings), path="/",
                        httponly=True, samesite="lax", secure=cookie_secure(settings))


def clear_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=cookie_secure(settings))


def remember_person(ctx: TenantContext) -> None:
    """``app_user`` keyed by (tenant, sub): name, email and role as Zer0 last said, and when they were seen."""
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is None:
            user = AppUser(sub=ctx.actor.sub)
            session.add(user)
        user.email, user.name, user.role, user.last_seen_at = ctx.actor.email, ctx.actor.name, ctx.role, utc_now()
