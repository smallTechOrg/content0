"""Which Figma token content0 uses (A232): the one pasted on Connections, else the connection Zer0 lends, else the
deployment's ``CONTENT0_FIGMA_TOKEN``.

A pasted token is checked once with ``GET /v1/me`` and kept encrypted (Fernet purpose ``tool_token``); it is never
shown again (last 4 characters only) and never logged. ``/v1/me`` needs a scope a file-reading token may lack, so
only a clear "invalid" or "expired" refuses the token; anything else is accepted without an account name.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import anyio
import httpx
from sqlalchemy import select

from content0.auth.crypto import InvalidToken, fernet
from content0.clock import utc_now
from content0.config import Settings
from content0.contracts.figma import FigmaConnection, FigmaTokenUpdate
from content0.db.models import AuditEvent, ToolConnection
from content0.db.session import tenant_session
from content0.errors import AppError, ValidationFailed
from content0.logging import get_logger
from content0.providers.base import BorrowedToken, ConnectionProvider, ConnectionState, SourceError
from content0.providers.zer0 import http
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

TOOL = "figma"
PURPOSE = "tool_token"
HEADER = "X-Figma-Token"
NOT_CONNECTED = "Figma is not connected. Paste a Figma access token to read your posts from Figma."
REFUSED = "Figma did not accept this token."
_FAR = dt.timedelta(days=3650)           # a personal access token carries no expiry content0 can see


def token_refused(status: int, body: str) -> bool:
    """Figma says the token itself is no good (wrong, revoked or expired), not that it lacks a scope."""
    text = body.lower()
    return status in (401, 403) and "token" in text and any(word in text for word in ("invalid", "expired", "revoked"))


class FigmaConnections:
    """``ConnectionProvider`` that puts the tenant's own Figma token in front of what Zer0 lends, and the
    deployment's behind it. Every other target goes to ``inner`` unchanged."""

    def __init__(self, settings: Settings, inner: ConnectionProvider) -> None:
        self.settings = settings
        self.inner = inner

    def __getattr__(self, name: str) -> Any:            # what else the inner provider offers (Zer0 only)
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    # --- the tokens ----------------------------------------------------------------------------------------------

    def _own(self, ctx: TenantContext) -> BorrowedToken | None:
        with tenant_session(ctx) as session:
            row = session.scalar(select(ToolConnection).where(ToolConnection.tool == TOOL))
            found = (row.token_enc, row.account) if row is not None else None
        if found is None:
            return None
        try:
            value = fernet(self.settings, PURPOSE).decrypt(found[0].encode("ascii")).decode("utf-8")
        except InvalidToken:
            log.warning("figma_token_unreadable")
            return None
        return self._token(value, found[1])

    def _deployment(self) -> BorrowedToken | None:
        secret = self.settings.figma_token
        value = secret.get_secret_value().strip() if secret is not None else ""
        return self._token(value, "") if value else None

    @staticmethod
    def _token(value: str, account: str) -> BorrowedToken:
        return BorrowedToken(access_token=value, expires_at=utc_now() + _FAR, account=account or None,
                             header_name=HEADER)

    # --- ConnectionProvider --------------------------------------------------------------------------------------

    def state(self, ctx: TenantContext, target: str) -> ConnectionState:
        if target != TOOL:
            return self.inner.state(ctx, target)
        return self._figma(ctx)[1]

    def _figma(self, ctx: TenantContext) -> tuple[str, ConnectionState]:
        """(source, state) of the token that would be used."""
        own = self._own(ctx)
        if own is not None:
            who = f" as {own.account}" if own.account else ""
            return "tenant", ConnectionState(state="connected", reason=f"Connected with your Figma token{who}.")
        lent = self.inner.state(ctx, TOOL)
        if lent.state == "connected":
            return "zer0", lent
        if self._deployment() is not None:
            return "deployment", ConnectionState(state="connected", reason="Connected with this server's Figma token.")
        if lent.state == "unavailable":
            return "none", lent
        return "none", ConnectionState(state="not_connected", reason=NOT_CONNECTED, action_url=lent.action_url)

    async def access_token(self, ctx: TenantContext, target: str, scopes: list[str],
                           on_behalf_of: str | None = None) -> BorrowedToken:
        kwargs = {"on_behalf_of": on_behalf_of} if on_behalf_of else {}
        if target != TOOL:
            return await self.inner.access_token(ctx, target, scopes, **kwargs)
        own = await anyio.to_thread.run_sync(self._own, ctx)
        if own is not None:
            return own
        try:
            return await self.inner.access_token(ctx, target, scopes, **kwargs)
        except SourceError as exc:
            spare = self._deployment()
            if spare is not None:
                return spare
            if exc.code == "needs_connection":
                raise SourceError("needs_connection", NOT_CONNECTED, hint=exc.hint, status=409) from exc
            raise

    # --- the pasted token ----------------------------------------------------------------------------------------

    def view(self, ctx: TenantContext) -> FigmaConnection:
        source, state = self._figma(ctx)
        account, hint = "", ""
        if source == "tenant":
            with tenant_session(ctx) as session:
                row = session.scalar(select(ToolConnection).where(ToolConnection.tool == TOOL))
                account, hint = (row.account, row.token_hint) if row is not None else ("", "")
        return FigmaConnection(state=state.state, source=source, account=account,  # type: ignore[arg-type]
                               token_hint=hint, reason=state.reason)

    def save(self, ctx: TenantContext, body: FigmaTokenUpdate) -> FigmaConnection:
        from content0.publishing.service import _run

        require_role(ctx, "admin")
        token = body.token.strip()
        if not token or not token.isascii() or any(ch.isspace() for ch in token):
            raise ValidationFailed("Paste the whole token from Figma, without spaces or \"…\".")
        account = _run(self._check(token))
        with tenant_session(ctx) as session:
            row = session.scalar(select(ToolConnection).where(ToolConnection.tool == TOOL))
            if row is None:
                row = ToolConnection(tool=TOOL)
                session.add(row)
            row.token_enc = fernet(self.settings, PURPOSE).encrypt(token.encode("utf-8")).decode("ascii")
            row.token_hint, row.account, row.created_by = token[-4:], account[:200], ctx.actor.sub
            session.flush()
            session.add(AuditEvent(actor_sub=ctx.actor.sub, action="figma.connected", subject_type="connection",
                                   subject_id=row.id, data={"account_known": bool(account)}))
        log.info("figma_connected", account_known=bool(account))
        return self.view(ctx)

    async def _check(self, token: str) -> str:
        """The account's name ("" when the token may not say); refuses a token Figma does not accept."""
        try:
            async with http.client() as client:
                base = self.settings.figma_api_base.rstrip("/")
                answer = await http.get(client, f"{base}/me", headers={HEADER: token})
        except (httpx.HTTPError, http.TooLarge) as exc:
            raise AppError("figma_unavailable", "Figma could not be reached. Try again shortly.", status=503) from exc
        if token_refused(answer.status_code, answer.text):
            raise ValidationFailed(REFUSED, hint="Make a new token in Figma (Settings › Security) and paste it whole.")
        if answer.status_code != 200:
            return ""
        try:
            data = answer.json()
        except ValueError:
            return ""
        return str(data.get("handle") or data.get("email") or "") if isinstance(data, dict) else ""

    def remove(self, ctx: TenantContext) -> FigmaConnection:
        require_role(ctx, "admin")
        with tenant_session(ctx) as session:
            row = session.scalar(select(ToolConnection).where(ToolConnection.tool == TOOL))
            if row is not None:
                session.add(AuditEvent(actor_sub=ctx.actor.sub, action="figma.disconnected",
                                       subject_type="connection", subject_id=row.id, data={}))
                session.delete(row)
        return self.view(ctx)
