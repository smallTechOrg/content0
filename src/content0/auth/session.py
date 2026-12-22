"""content0's own session after a sign-in through Zer0 (identity.md B.5, B.6).

The cookie ``content0_session`` is a Fernet token (purpose ``session``, so a pending or delegation value cannot be
replayed as one) of ``{tenant, sub, email, name, role, iat, exp, chk}``. It is stateless (A160): logout clears it.
``chk`` is when Zer0 last confirmed the role. Once it is older than ``CONTENT0_SESSION_RECHECK_MINUTES`` (10) the
session is *due*: the next page load goes through a silent sign-in (``prompt=none``) that brings the role Zer0 has
now, or ends the session when the person lost access; API answers carry ``X-Content0-Recheck: 1`` so the web app
reloads at its next navigation. When Zer0 cannot be reached the session stays as it is (``chk`` moves on) until its
hard expiry (``CONTENT0_SESSION_HOURS``).
HttpOnly, SameSite=Lax, Secure when ``CONTENT0_COOKIE_SECURE`` is true or the public URL is https.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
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
RECHECK_HEADER = "X-Content0-Recheck"


@dataclass(frozen=True)
class WebSession:
    ctx: TenantContext
    issued: int
    expires: int
    checked: int

    def due(self, settings: Settings, now: float | None = None) -> bool:
        """Zer0 last confirmed the role longer ago than the re-check window."""
        stamp = now if now is not None else time.time()
        return stamp - self.checked >= recheck_seconds(settings)


def cookie_secure(settings: Settings) -> bool:
    return bool(settings.cookie_secure or settings.public_url.lower().startswith("https://"))


def session_seconds(settings: Settings) -> int:
    return max(1, int(settings.session_hours)) * 3600


def recheck_seconds(settings: Settings) -> int:
    return max(1, int(settings.session_recheck_minutes)) * 60


def serves(settings: Settings, tenant: str) -> bool:
    served = settings.served_tenants
    return "*" in served or tenant in served


def encode(settings: Settings, ctx: TenantContext, *, now: float | None = None, issued: int | None = None,
           expires: int | None = None) -> str:
    """A new session (``issued``/``expires`` kept when given: a re-check that changed nothing)."""
    stamp = int(now if now is not None else time.time())
    start = issued if issued is not None else stamp
    payload = {"tenant": ctx.tenant, "sub": ctx.actor.sub, "email": ctx.actor.email, "name": ctx.actor.name,
               "role": ctx.role, "iat": start, "chk": stamp,
               "exp": expires if expires is not None else start + session_seconds(settings)}
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return fernet(settings, PURPOSE).encrypt(data).decode("ascii")


def read(settings: Settings, raw: str | None, *, now: float | None = None) -> WebSession | None:
    """The session in a cookie, or None (missing, tampered, expired, or for a tenant no longer served)."""
    if not raw or len(raw) > 4096:
        return None
    try:
        data: Any = json.loads(fernet(settings, PURPOSE).decrypt(raw.encode("ascii"), ttl=session_seconds(settings)))
    except (InvalidToken, ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    stamp = now if now is not None else time.time()
    exp, iat = data.get("exp"), data.get("iat")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= stamp:
        return None
    issued = iat if isinstance(iat, int) and not isinstance(iat, bool) else exp - session_seconds(settings)
    chk = data.get("chk")
    checked = chk if isinstance(chk, int) and not isinstance(chk, bool) else issued
    tenant, sub, role = data.get("tenant"), data.get("sub"), data.get("role")
    if not isinstance(tenant, str) or not is_tenant_slug(tenant) or not serves(settings, tenant):
        return None
    if not isinstance(sub, str) or not sub or role not in ROLES:
        return None
    actor = Actor(sub=sub, email=str(data.get("email") or ""), name=str(data.get("name") or ""))
    return WebSession(ctx=TenantContext(tenant=tenant, actor=actor, role=role, source="web"),
                      issued=issued, expires=exp, checked=checked)


def decode(settings: Settings, raw: str | None, *, now: float | None = None) -> TenantContext | None:
    """The context in a session cookie, or None (see ``read``)."""
    found = read(settings, raw, now=now)
    return found.ctx if found is not None else None


def set_cookie(response: Response, settings: Settings, ctx: TenantContext) -> None:
    response.set_cookie(COOKIE, encode(settings, ctx), max_age=session_seconds(settings), path="/",
                        httponly=True, samesite="lax", secure=cookie_secure(settings))


def keep_cookie(response: Response, settings: Settings, found: WebSession, *, now: float | None = None) -> None:
    """The same session, re-check postponed (Zer0 could not be asked): role and hard expiry unchanged."""
    stamp = int(now if now is not None else time.time())
    value = encode(settings, found.ctx, now=stamp, issued=found.issued, expires=found.expires)
    response.set_cookie(COOKIE, value, max_age=max(1, found.expires - stamp), path="/", httponly=True,
                        samesite="lax", secure=cookie_secure(settings))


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
