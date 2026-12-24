"""``ConnectionProvider`` backed by Zer0: Google Drive and Figma are borrowed, never stored.

``state`` is asked on every ``GET /api/session``, so its outcome is kept per (tenant, person, target) for
``STATE_TTL_S`` and Zer0 is probed with at most one exchange that often (a refusal "unavailable" is kept for
``UNAVAILABLE_TTL_S`` only, so it clears soon). A real borrow refreshes the kept state either way.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import anyio

from content0.auth import zer0
from content0.config import Settings
from content0.providers.base import BorrowedToken, ConnectionState, SourceError
from content0.providers.zer0.exchange import LABELS, SCOPES, Borrower, NoSubject, person_key
from content0.tenancy.context import TenantContext

STATE_TTL_S = 600
UNAVAILABLE_TTL_S = 60
NOT_CONNECTED_REASONS = frozenset({"invalid_target", "invalid_scope", "invalid_grant"})
NO_SUBJECT_REASON = "Sign in to content0 through Zer0 again to use connections."


class Zer0Connections:
    """Lends Google (``google:drive.read``) and Figma (``figma:read``) tokens through Zer0's token exchange."""

    def __init__(self, settings: Settings, *, borrower: Borrower | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.issuer = (settings.zer0_issuer or "").rstrip("/")
        self.borrower = borrower or Borrower(settings, clock=clock)
        self._clock = clock
        self._lock = threading.Lock()
        self._states: dict[tuple[str, str, str], tuple[ConnectionState, float]] = {}

    def action_url(self, tenant: str) -> str:
        return f"{self.issuer}/admin/t/{tenant}/connections"

    def forget(self) -> None:
        with self._lock:
            self._states.clear()
        self.borrower.forget()

    # ------------------------------------------------------------------ outcomes
    def _connected(self, target: str, token: BorrowedToken) -> ConnectionState:
        who = f" as {token.account}" if token.account else ""
        label = LABELS.get(target, target)
        return ConnectionState(state="connected", reason=f"{label} is connected through Zer0{who}.")

    def _refused(self, ctx: TenantContext, exc: zer0.Zer0Error) -> ConnectionState:
        if exc.reason in NOT_CONNECTED_REASONS:
            action = None if exc.reason == "invalid_grant" else self.action_url(ctx.tenant)
            return ConnectionState(state="not_connected", reason=exc.message, action_url=action)
        if exc.reason == "invalid_client":
            return ConnectionState(state="unavailable",
                                   reason="Zer0 did not accept content0's client credentials. Ask whoever runs "
                                          "content0 to check CONTENT0_ZER0_CLIENT_ID and CONTENT0_ZER0_CLIENT_SECRET.")
        message = exc.message if exc.reason == "unavailable" else f"Zer0 refused the request: {exc.message}"
        if "try again" not in message.lower():
            message = f"{message.rstrip('.')}. Try again shortly."
        return ConnectionState(state="unavailable", reason=message)

    def _keep(self, key: tuple[str, str, str], state: ConnectionState) -> ConnectionState:
        ttl = UNAVAILABLE_TTL_S if state.state == "unavailable" else STATE_TTL_S
        with self._lock:
            self._states[key] = (state, self._clock() + ttl)
        return state

    def _borrow(self, ctx: TenantContext, target: str, scopes: list[str] | tuple[str, ...],
                on_behalf_of: str | None, fresh: bool = False) -> tuple[BorrowedToken | None, ConnectionState]:
        key = (ctx.tenant, person_key(ctx, on_behalf_of), target)
        try:
            token = self.borrower.borrow(ctx, target, scopes, on_behalf_of, fresh=fresh)
        except NoSubject:
            return None, self._keep(key, ConnectionState(state="not_connected", reason=NO_SUBJECT_REASON))
        except zer0.Zer0Error as exc:
            return None, self._keep(key, self._refused(ctx, exc))
        return token, self._keep(key, self._connected(target, token))

    # ------------------------------------------------------------------ ConnectionProvider
    def state(self, ctx: TenantContext, target: str) -> ConnectionState:
        if target not in SCOPES:
            return ConnectionState(state="not_connected", reason=f"content0 does not borrow {target}.")
        key = (ctx.tenant, person_key(ctx), target)
        with self._lock:
            held = self._states.get(key)
            if held is not None and self._clock() < held[1]:
                return held[0]
        return self._borrow(ctx, target, SCOPES[target], None, fresh=True)[1]   # the probe asks Zer0

    def state_for(self, ctx: TenantContext, target: str, on_behalf_of: str | None) -> ConnectionState:
        """The state for a job acting for a person (the tick has no person of its own)."""
        if target not in SCOPES:
            return ConnectionState(state="not_connected", reason=f"content0 does not borrow {target}.")
        return self._borrow(ctx, target, SCOPES[target], on_behalf_of)[1]

    async def access_token(self, ctx: TenantContext, target: str, scopes: list[str],
                           on_behalf_of: str | None = None) -> BorrowedToken:
        """A lent token. Raises ``SourceError``: ``needs_connection`` (409, Zer0's plain reason) or
        ``connection_unavailable`` (503, try again)."""
        if target not in SCOPES:
            raise SourceError("needs_connection", f"content0 does not borrow {target}.", status=409)
        token, state = await anyio.to_thread.run_sync(self._borrow, ctx, target, scopes or list(SCOPES[target]),
                                                      on_behalf_of)
        if token is not None:
            return token
        if state.state == "unavailable":
            raise SourceError("connection_unavailable", state.reason, status=503)
        raise SourceError("needs_connection", state.reason, hint=state.action_url, status=409)
