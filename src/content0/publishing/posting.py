"""The connected posting service (A222, A223, A229): the key, which service serves a brand, its accounts, and which
account each brand posts each channel through.

- A tenant pastes its key once (``brand_id`` NULL); a brand may override it with its own key. The key is checked by
  listing the accounts, stored encrypted (Fernet purpose ``posting_key``) and never shown again (last 4 only).
- Without any pasted key, a deployment-wide ``CONTENT0_ZERNIO_API_KEY`` serves (single-tenant and local testing).
- Picking an account for a brand's channel sets that channel to "through the publisher"; a LinkedIn personal profile
  cannot be picked for the company-page channel.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy import select

from content0.auth.crypto import InvalidToken, fernet
from content0.channels import CHANNELS, channel_info
from content0.clock import utc_now
from content0.contracts.posting import (
    BrandPosting,
    ChannelConnection,
    PostingKeyUpdate,
    PostingServiceState,
    ServiceAccountView,
)
from content0.db.models import AuditEvent, Brand, ChannelAccount, PostingConnection
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.logging import get_logger
from content0.providers.posting import registry
from content0.providers.posting.base import PostingService, ServiceAccount, ServiceError
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

PURPOSE = "posting_key"
DEFAULT_SERVICE = "zernio"
SERVICE_CHANNELS: tuple[str, ...] = ("linkedin", "x", "instagram")
NOT_CONNECTED = ("No posting service is connected. Paste your Zernio API key to post to LinkedIn pages, X and "
                 "Instagram from content0; until then, post from the ready-to-post pack.")
PERSONAL_NOTE = "A personal profile: content0 posts to company pages only."


def _settings():  # noqa: ANN202
    from content0.deps import get_deps

    return get_deps().settings


def _encrypt(value: str) -> str:
    return fernet(_settings(), PURPOSE).encrypt(value.encode("utf-8")).decode("ascii")


def _decrypt(value: str) -> str:
    return fernet(_settings(), PURPOSE).decrypt(value.encode("ascii")).decode("utf-8")


@dataclass
class Resolved:
    """The posting service serving a brand: built from a key, and where the key came from."""

    service: PostingService
    name: str
    source: str                       # brand | tenant | deployment
    connection_id: str | None         # None for the deployment key


def _run(coro):  # noqa: ANN001, ANN202
    from content0.publishing.service import _run as run

    return run(coro)


def _connection(session, brand_id: str | None, service: str = DEFAULT_SERVICE) -> PostingConnection | None:  # noqa: ANN001
    return session.scalar(select(PostingConnection).where(
        PostingConnection.service == service,
        PostingConnection.brand_id.is_(None) if brand_id is None else PostingConnection.brand_id == brand_id))


def resolve(ctx: TenantContext, brand_id: str | None, service: str = DEFAULT_SERVICE) -> Resolved | None:
    """The brand's own key, else the tenant's, else the deployment's; None when there is none."""
    settings = _settings()
    if service not in registry.SERVICES:
        return None
    with tenant_session(ctx) as session:
        rows = [row for row in ((_connection(session, brand_id, service) if brand_id else None),
                                _connection(session, None, service)) if row is not None]
        found = [(row.id, row.key_enc, row.profile_id, "brand" if row.brand_id else "tenant") for row in rows]
    for connection_id, key_enc, profile_id, source in found:
        try:
            key = _decrypt(key_enc)
        except InvalidToken:
            log.warning("posting_key_unreadable", connection_id=connection_id)
            continue
        return Resolved(registry.build(settings, service, key, profile_id), service, source, connection_id)
    key = registry.deployment_key(settings, service)
    if key:
        return Resolved(registry.build(settings, service, key), service, "deployment", None)
    return None


def webhook_secret(ctx: TenantContext, connection_id: str) -> str | None:
    """The secret Zernio signs this connection's webhooks with (a deployment secret wins when set)."""
    settings = _settings()
    if settings.zernio_webhook_secret is not None and settings.zernio_webhook_secret.get_secret_value():
        return settings.zernio_webhook_secret.get_secret_value()
    with tenant_session(ctx) as session:
        row = session.get(PostingConnection, connection_id)
        enc = row.webhook_secret_enc if row is not None else None
    if not enc:
        return None
    try:
        return _decrypt(enc)
    except InvalidToken:
        return None


def webhook_url(tenant: str, connection_id: str) -> str:
    return f"{_settings().public_url.rstrip('/')}/hooks/zernio/{quote(tenant)}/{quote(connection_id)}"


def _public_https() -> bool:
    return _settings().public_url.lower().startswith("https://")


# --- the key ------------------------------------------------------------------------------------------------------

def save_key(ctx: TenantContext, body: PostingKeyUpdate) -> PostingServiceState:
    """Check the key by listing its accounts, then keep it encrypted; registers the webhook when content0 has a
    public https address (A226)."""
    require_role(ctx, "admin")
    settings = _settings()
    if body.brand_id:
        with tenant_session(ctx) as session:
            if session.get(Brand, body.brand_id) is None:
                raise NotFound("This brand does not exist.")
    key = body.api_key.strip()
    service = registry.build(settings, body.service, key)
    try:
        accounts = _run(service.list_accounts())
    except ServiceError as exc:
        raise ValidationFailed(exc.message if exc.code == "invalid_key" else
                               f"content0 could not check the key: {exc.message}") from exc
    secret = secrets.token_urlsafe(32)
    with tenant_session(ctx) as session:
        row = _connection(session, body.brand_id, body.service)
        if row is None:
            row = PostingConnection(service=body.service, brand_id=body.brand_id, key_enc="")
            session.add(row)
        row.key_enc, row.key_hint = _encrypt(key), key[-4:]
        row.webhook_secret_enc, row.webhook_id = _encrypt(secret), None
        row.state, row.reason, row.checked_at, row.created_by = "connected", None, utc_now(), ctx.actor.sub
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="posting_service.connect", subject_type="tenant",
                               subject_id=ctx.tenant, data={"service": body.service, "brand_id": body.brand_id,
                                                            "accounts": len(accounts)}))
        session.flush()
        connection_id = row.id
    if _public_https():
        try:
            from content0.providers.posting.zernio import WEBHOOK_EVENTS

            hook_secret = webhook_secret(ctx, connection_id) or secret
            hook_id = _run(service.register_webhook(webhook_url(ctx.tenant, connection_id), hook_secret,
                                                    WEBHOOK_EVENTS))
            with tenant_session(ctx) as session:
                saved = session.get(PostingConnection, connection_id)
                if saved is not None:
                    saved.webhook_id = hook_id or "registered"
        except ServiceError as exc:
            log.warning("posting_webhook_not_registered", error=exc.code)
    log.info("posting_service_connected", service=body.service, brand=bool(body.brand_id), accounts=len(accounts))
    return service_state(ctx, body.brand_id)


def remove_key(ctx: TenantContext, brand_id: str | None, service: str = DEFAULT_SERVICE) -> PostingServiceState:
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        row = _connection(session, brand_id, service)
        if row is None:
            raise NotFound("No key is saved here.")
        session.delete(row)
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="posting_service.disconnect", subject_type="tenant",
                               subject_id=ctx.tenant, data={"service": service, "brand_id": brand_id}))
    return service_state(ctx, brand_id)


def service_state(ctx: TenantContext, brand_id: str | None = None,
                  service: str = DEFAULT_SERVICE) -> PostingServiceState:
    settings = _settings()
    label = registry.SERVICE_LABELS.get(service, service)
    with tenant_session(ctx) as session:
        rows = session.scalars(select(PostingConnection).where(PostingConnection.service == service)).all()
        own = next((row for row in rows if brand_id and row.brand_id == brand_id), None)
        tenant_row = next((row for row in rows if row.brand_id is None), None)
        overrides = sorted(row.brand_id for row in rows if row.brand_id)
        chosen = own or tenant_row
        view = (chosen.id, chosen.key_hint, chosen.state, chosen.reason, chosen.webhook_id,
                "brand" if chosen.brand_id else "tenant") if chosen is not None else None
    if view is not None:
        connection_id, hint, state, reason, hook_id, source = view
        where = " for this brand." if source == "brand" else "."
        return PostingServiceState(
            service=service, label=label, state="error" if state == "error" else "connected", source=source,  # type: ignore[arg-type]
            key_hint=hint, reason=reason or f"{label} is connected{where}",
            webhook_url=webhook_url(ctx.tenant, connection_id), webhook_registered=bool(hook_id),
            brand_overrides=overrides)
    if registry.deployment_key(settings, service):
        return PostingServiceState(service=service, label=label, state="connected", source="deployment", key_hint="",
                                   reason=f"{label} is connected for this whole deployment (set by the operator).",
                                   webhook_url=None, webhook_registered=False, brand_overrides=overrides)
    return PostingServiceState(service=service, label=label, state="not_connected", source="none", key_hint="",
                               reason=NOT_CONNECTED, webhook_url=None, webhook_registered=False,
                               brand_overrides=overrides)


# --- accounts -----------------------------------------------------------------------------------------------------

def _account_view(account: ServiceAccount) -> ServiceAccountView:
    personal = account.channel == "linkedin" and account.kind == "personal"
    return ServiceAccountView(id=account.id, channel=account.channel, platform=account.platform,  # type: ignore[arg-type]
                              name=account.name, handle=account.handle, url=account.url, kind=account.kind,
                              state=account.state, reason=account.reason, followers=account.followers,
                              pickable=account.channel in SERVICE_CHANNELS and not personal,
                              note=PERSONAL_NOTE if personal else None)


def _require_brand(ctx: TenantContext, brand_id: str) -> None:
    with tenant_session(ctx) as session:
        if session.get(Brand, brand_id) is None:
            raise NotFound("This brand does not exist.")


def brand_posting(ctx: TenantContext, brand_id: str) -> BrandPosting:
    """The service state, every account its key can see, and what each of the brand's channels posts through.
    Reading the accounts also refreshes the picked accounts' states (needs reconnecting, error)."""
    _require_brand(ctx, brand_id)
    state = service_state(ctx, brand_id)
    resolved = resolve(ctx, brand_id)
    accounts: list[ServiceAccount] = []
    error = None
    if resolved is not None:
        try:
            accounts = _run(resolved.service.list_accounts())
        except ServiceError as exc:
            error = exc.message
            if exc.code == "invalid_key" and resolved.connection_id:
                _mark_connection(ctx, resolved.connection_id, "error", exc.message)
                state = service_state(ctx, brand_id)
    if accounts:
        _sync_states(ctx, brand_id, {account.id: account for account in accounts})
    return BrandPosting(brand_id=brand_id, service=state, accounts=[_account_view(item) for item in accounts],
                        channels=channel_connections(ctx, brand_id), accounts_error=error)


def _mark_connection(ctx: TenantContext, connection_id: str, state: str, reason: str | None) -> None:
    with tenant_session(ctx) as session:
        row = session.get(PostingConnection, connection_id)
        if row is not None:
            row.state, row.reason, row.checked_at = state, reason, utc_now()


def _sync_states(ctx: TenantContext, brand_id: str | None, by_id: dict[str, ServiceAccount]) -> None:
    with tenant_session(ctx) as session:
        query = select(ChannelAccount).where(ChannelAccount.external_account_id.is_not(None))
        if brand_id:
            query = query.where(ChannelAccount.brand_id == brand_id)
        for row in session.scalars(query):
            account = by_id.get(row.external_account_id or "")
            if account is None:
                row.account_state = "error"
                row.account_reason = "This account is no longer connected in Zernio. Connect it again, then pick it."
            else:
                row.account_state, row.account_reason = account.state, account.reason
                row.account_name = account.name or row.account_name


def channel_connections(ctx: TenantContext, brand_id: str) -> list[ChannelConnection]:
    with tenant_session(ctx) as session:
        rows = {row.channel: row for row in session.scalars(
            select(ChannelAccount).where(ChannelAccount.brand_id == brand_id))}
    out = []
    for channel in SERVICE_CHANNELS:
        row = rows.get(channel)
        if row is None or not row.external_account_id:
            out.append(ChannelConnection(channel=channel, state="not_connected", account_id=None,  # type: ignore[arg-type]
                                         account_name="", account_kind=None, reason=None))
            continue
        out.append(ChannelConnection(channel=channel, state=row.account_state or "connected",  # type: ignore[arg-type]
                                     account_id=row.external_account_id, account_name=row.account_name,
                                     account_kind=row.account_kind, reason=row.account_reason))
    return out


def connect_link(ctx: TenantContext, brand_id: str, channel: str, *, reconnect: bool = False) -> str:
    """Zernio's own connect screen for this channel (a page admin signs in to LinkedIn there)."""
    require_role(ctx, "admin")
    if channel not in SERVICE_CHANNELS:
        raise ValidationFailed("Only LinkedIn, X and Instagram are connected through the posting service.")
    _require_brand(ctx, brand_id)
    resolved = resolve(ctx, brand_id)
    if resolved is None:
        raise Conflict("publisher_not_connected", NOT_CONNECTED)
    reconnect_id = None
    if reconnect:
        with tenant_session(ctx) as session:
            row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == brand_id,
                                                              ChannelAccount.channel == channel))
            reconnect_id = row.external_account_id if row is not None else None
    redirect = f"{_settings().public_url.rstrip('/')}/connections?connected={channel}"
    try:
        return _run(resolved.service.connect_url(channel, redirect, reconnect_id))
    except ServiceError as exc:
        raise Conflict("service_error", exc.message) from exc


def pick_account(ctx: TenantContext, brand_id: str, channel: str, account_id: str | None) -> None:
    """Post this brand's channel through this account (mode ``publisher``), or by hand again (``None``)."""
    require_role(ctx, "admin")
    if channel not in CHANNELS:
        raise NotFound("This channel does not exist.")
    _require_brand(ctx, brand_id)
    account: ServiceAccount | None = None
    service_name = None
    if account_id:
        resolved = resolve(ctx, brand_id)
        if resolved is None:
            raise Conflict("publisher_not_connected", NOT_CONNECTED)
        try:
            accounts = _run(resolved.service.list_accounts())
        except ServiceError as exc:
            raise Conflict("service_error", exc.message) from exc
        account = next((item for item in accounts if item.id == account_id), None)
        if account is None:
            raise ValidationFailed("Zernio does not list this account. Connect it first, then refresh.")
        if account.channel != channel:
            raise ValidationFailed(f"This is not a {channel_info(channel).label} account.")
        if channel == "linkedin" and account.kind == "personal":
            raise ValidationFailed("Pick the LinkedIn company page, not a personal profile.")
        service_name = resolved.name
    with tenant_session(ctx) as session:
        row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == brand_id,
                                                          ChannelAccount.channel == channel))
        if row is None:
            row = ChannelAccount(brand_id=brand_id, channel=channel)
            session.add(row)
        if account is None:
            row.service = row.external_account_id = row.account_kind = row.account_urn = None
            row.account_state = row.account_reason = None
            row.account_name, row.mode = "", "by_hand"
        else:
            row.service, row.external_account_id = service_name, account.id
            row.account_name, row.account_kind, row.account_urn = account.name, account.kind, account.urn
            row.account_state, row.account_reason, row.mode = account.state, account.reason, "publisher"
            row.handle = row.handle or account.handle
            row.page_url = row.page_url or account.url
            session.flush()
            from content0.properties.service import ensure_service_properties

            ensure_service_properties(session, brand_id)
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="channel_account.service", subject_type="brand",
                               subject_id=brand_id, data={"channel": channel, "account": account_id}))


def brand_channels(ctx: TenantContext, brand_id: str) -> set[str]:
    """The brand's channels posted through a connected posting service (an account picked and a key present)."""
    with tenant_session(ctx) as session:
        picked = {row.channel for row in session.scalars(select(ChannelAccount).where(
            ChannelAccount.brand_id == brand_id, ChannelAccount.external_account_id.is_not(None),
            ChannelAccount.mode == "publisher"))}
    if not picked or resolve(ctx, brand_id) is None:
        return set()
    return picked


def any_connected(ctx: TenantContext) -> bool:
    with tenant_session(ctx) as session:
        has_row = session.scalar(select(PostingConnection.id).limit(1)) is not None
    return has_row or bool(registry.deployment_key(_settings(), DEFAULT_SERVICE))
