"""Borrowing a Google or Figma access token from Zer0 (identity.md C.1, C.6, E, E.4).

One RFC 8693 exchange per borrow, as content0's OIDC client. The subject is the signed-in person's delegation when
there is one; otherwise a mailbox subject with an email: the person's own, or (a scheduled job with no person) the
email of whoever added the source. Zer0 decides; content0 keeps no Google or Figma credentials.

A lent token is reused until a minute before its lease ends (Figma: a 3600 s lease, never kept longer), in memory
only. Tokens are never logged; only the target, the subject kind and the outcome are.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from content0.auth import zer0
from content0.auth.delegations import delegation_for
from content0.clock import utc_now
from content0.config import Settings
from content0.logging import get_logger
from content0.providers.base import BorrowedToken
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

SCOPES: dict[str, tuple[str, ...]] = {"google": ("google:drive.read",), "figma": ("figma:read",),
                                      "linkedin": ("linkedin:read",)}     # P4-L: posting asks linkedin:post
LABELS: dict[str, str] = {"google": "Google Drive", "figma": "Figma", "linkedin": "LinkedIn page"}
EARLY_S = 60                 # a lent token this close to the end of its lease is asked for again
_NO_PERSON = frozenset({"", "system", "dev"})


class NoSubject(Exception):
    """Nobody to borrow as: no delegation and no email."""


@dataclass(frozen=True)
class Subject:
    token: str = field(repr=False)
    kind: str                     # TYPE_DELEGATION | TYPE_MAILBOX
    key: str                      # what the caches are keyed by: "sub:<sub>" or "mail:<email>"

    @property
    def label(self) -> str:
        return "delegation" if self.kind == zer0.TYPE_DELEGATION else "mailbox"


def subject_for(ctx: TenantContext, settings: Settings, on_behalf_of: str | None = None) -> Subject:
    """The person's delegation, else a mailbox subject (the actor's email, else ``on_behalf_of``)."""
    if ctx.actor.sub not in _NO_PERSON:
        delegation = delegation_for(ctx, settings)
        if delegation:
            return Subject(token=delegation, kind=zer0.TYPE_DELEGATION, key=f"sub:{ctx.actor.sub}")
    for candidate in (ctx.actor.email if ctx.actor.sub not in _NO_PERSON else "", on_behalf_of or ""):
        email = candidate.strip().lower()
        if "@" in email and not email.endswith("@localhost"):
            return Subject(token=email, kind=zer0.TYPE_MAILBOX, key=f"mail:{email}")
    raise NoSubject


def person_key(ctx: TenantContext, on_behalf_of: str | None = None) -> str:
    """Who a state or a token is cached for, without reading the database."""
    if ctx.actor.sub not in _NO_PERSON:
        return f"sub:{ctx.actor.sub}"
    return f"mail:{(on_behalf_of or ctx.actor.email or '').strip().lower()}"


class Borrower:
    """Exchanges subjects for lent tokens and keeps each until shortly before its lease ends."""

    def __init__(self, settings: Settings, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self._clock = clock
        self._lock = threading.Lock()
        self._tokens: dict[tuple[str, str, str, str], tuple[BorrowedToken, float]] = {}

    def forget(self, tenant: str | None = None) -> None:
        with self._lock:
            for key in [key for key in self._tokens if tenant is None or key[0] == tenant]:
                del self._tokens[key]

    def borrow(self, ctx: TenantContext, target: str, scopes: list[str] | tuple[str, ...],
               on_behalf_of: str | None = None, *, fresh: bool = False) -> BorrowedToken:
        """A lent token for ``target`` (``fresh``: ask Zer0 even when a lease is held). Raises ``NoSubject`` or
        ``zer0.Zer0Error`` (reason = Zer0's error)."""
        subject = subject_for(ctx, self.settings, on_behalf_of)
        scope = " ".join(sorted(set(scopes) or set(SCOPES.get(target, ()))))
        key = (ctx.tenant, subject.key, target, scope)
        with self._lock:
            held = self._tokens.get(key)
            if held is not None and self._clock() < held[1] and not fresh:
                return held[0]
            self._tokens.pop(key, None)
        try:
            answer = zer0.token_exchange(self.settings, {
                "subject_token": subject.token,
                "subject_token_type": subject.kind,
                "requested_token_type": zer0.TYPE_ACCESS_TOKEN,
                "audience": target,
                "scope": scope,
            })
        except zer0.Zer0Error as exc:
            log.info("connection_borrow_refused", target=target, subject=subject.label, reason=exc.reason[:40])
            raise
        lease = max(0, int(answer.expires_in))
        body = answer.body
        account = {"figma": body.get("figma_account"), "linkedin": body.get("organization_name")}.get(
            target, body.get("google_email"))
        token = BorrowedToken(
            access_token=answer.access_token,
            token_type=str(body.get("token_type") or "Bearer"),
            expires_at=utc_now() + timedelta(seconds=lease),
            scope=answer.scope or scope,
            account=str(account) if isinstance(account, str) and account else None,
            header_name=str(body.get("figma_header") or "Authorization") if target == "figma" else "Authorization",
            organization_urn=str(body["organization_urn"]) if target == "linkedin" and isinstance(
                body.get("organization_urn"), str) and body["organization_urn"] else None,
        )
        with self._lock:
            self._tokens[key] = (token, self._clock() + max(0, lease - EARLY_S))
        log.info("connection_borrowed", target=target, subject=subject.label, lease_s=lease)
        return token
