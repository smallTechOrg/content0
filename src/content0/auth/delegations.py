"""The person's Zer0 delegation (identity.md C.1), kept encrypted on ``app_user``.

At sign-in the ID token is exchanged for a 12-hour delegation; borrowed connections (Google, Figma) are later
exchanged from it for that person. A job with no person (a scheduled refresh) uses a mailbox subject instead
(E.4). The token is never logged and never returned by the API.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from content0.auth.crypto import InvalidToken, fernet
from content0.clock import utc_now
from content0.config import Settings
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext

EARLY_S = 60          # a delegation this close to its expiry is treated as gone


def save_delegation(ctx: TenantContext, settings: Settings, token: str, expires_in: int) -> None:
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is None:
            user = AppUser(sub=ctx.actor.sub, email=ctx.actor.email, name=ctx.actor.name, role=ctx.role)
            session.add(user)
        user.delegation_enc = fernet(settings, "delegation").encrypt(token.encode("utf-8")).decode("ascii")
        user.delegation_expires_at = utc_now() + timedelta(seconds=max(0, int(expires_in)))


def delegation_for(ctx: TenantContext, settings: Settings, *, now: datetime | None = None) -> str | None:
    """The actor's delegation, or None (never had one, expired, or unreadable)."""
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is None or not user.delegation_enc or user.delegation_expires_at is None:
            return None
        if user.delegation_expires_at <= (now or utc_now()) + timedelta(seconds=EARLY_S):
            return None
        try:
            return fernet(settings, "delegation").decrypt(user.delegation_enc.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return None


def forget_delegation(ctx: TenantContext) -> None:
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is not None:
            user.delegation_enc = None
            user.delegation_expires_at = None
