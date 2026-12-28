"""Who is acting, for which tenant, with which role. Passed first to every service function."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, get_args

from content0.errors import Forbidden

Role = Literal["viewer", "editor", "admin"]
ROLE_ORDER: dict[str, int] = {"viewer": 1, "editor": 2, "admin": 3}
ROLES: tuple[str, ...] = get_args(Role)
ContextSource = Literal["dev", "web", "mcp", "job"]

TENANT_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")


def is_tenant_slug(value: str) -> bool:
    return bool(TENANT_SLUG.match(value or ""))


@dataclass(frozen=True)
class Actor:
    sub: str  # Zer0 user id; "dev" in developer mode; "system" for scheduled jobs
    email: str
    name: str


@dataclass(frozen=True)
class TenantContext:
    tenant: str
    actor: Actor
    role: Role
    source: ContextSource


DEV_ACTOR = Actor(sub="dev", email="dev@localhost", name="Developer")
SYSTEM_ACTOR = Actor(sub="system", email="", name="System")


def has_role(ctx: TenantContext, minimum: Role) -> bool:
    return ROLE_ORDER.get(ctx.role, 0) >= ROLE_ORDER[minimum]


def require_role(ctx: TenantContext, minimum: Role) -> None:
    """Raise ``Forbidden(code="forbidden")`` when the context's role is below ``minimum``."""
    if not has_role(ctx, minimum):
        raise Forbidden(f"This needs the {minimum} role.")


def system_context(tenant: str, role: Role = "editor") -> TenantContext:
    """The context of scheduled work and of bookkeeping done on a tenant's behalf."""
    return TenantContext(tenant=tenant, actor=SYSTEM_ACTOR, role=role, source="job")
