"""The posting service behind content0's two hand-off points (A222): ``Publisher`` and ``PerformanceSource``.

The real work is in ``publishing.handoff`` (posting, scheduling, never twice) and ``publishing.posting`` (keys and
accounts); these adapters let the registry install the service like any other implementation
(``CONTENT0_PUBLISHER=zernio``, ``CONTENT0_PERFORMANCE_SOURCE=zernio``).
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from content0.clock import ensure_utc, utc_now
from content0.contracts.base import ErrorInfo
from content0.providers.base import (
    ConnectionState,
    MetricReading,
    PublishedRef,
    PublishRequest,
    PublishResult,
)
from content0.tenancy.context import TenantContext

PERFORMANCE_REASON = "Numbers come from Zernio once a day for posts on connected accounts."


class ServicePublisher:
    key = "zernio"
    channels = ("linkedin", "x", "instagram")

    def state(self, ctx: TenantContext) -> ConnectionState:
        from content0.publishing import posting

        if posting.any_connected(ctx):
            return ConnectionState(state="connected", reason="Zernio is connected. Pick each brand's accounts on "
                                                             "Connections.")
        return ConnectionState(state="not_connected", reason=posting.NOT_CONNECTED)

    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult:
        """Only reached for a channel set to "through the publisher" with no account picked: the pack is the
        fallback. Picked channels are handed over by ``publishing.handoff``, never here."""
        return PublishResult(status="failed", retryable=False, error=ErrorInfo(
            code="publisher_not_connected", message="No Zernio account is picked for this channel. Pick it on "
                                                    "Connections, or post from the pack."))


class ServicePerformanceSource:
    key = "zernio"

    def state(self, ctx: TenantContext) -> ConnectionState:
        from content0.publishing import posting

        if posting.any_connected(ctx):
            return ConnectionState(state="connected", reason=PERFORMANCE_REASON)
        return ConnectionState(state="not_connected", reason="No performance source is connected. Connect Zernio, "
                                                             "or type the numbers in or import a CSV.")

    async def fetch(self, ctx: TenantContext, refs: list[PublishedRef]) -> list[MetricReading]:
        """Numbers of content0's published posts, matched to the account's page posts by live link or the
        service's post id."""
        from sqlalchemy import select

        from content0.db.models import ChannelAccount, Post, Publication
        from content0.db.session import tenant_session
        from content0.providers.posting.base import ServiceError
        from content0.publishing import posting

        wanted = {ref.publication_id: ref for ref in refs}
        groups: dict[tuple[str, str], list[tuple[str, str, str | None, dt.datetime]]] = defaultdict(list)
        with tenant_session(ctx) as session:
            for row in session.scalars(select(Publication).where(Publication.id.in_(list(wanted)))):
                post = session.get(Post, row.post_id)
                account = session.scalar(select(ChannelAccount).where(
                    ChannelAccount.brand_id == post.brand_id, ChannelAccount.channel == row.channel)) if post else None
                if post is None or account is None or not account.external_account_id:
                    continue
                groups[(post.brand_id, account.external_account_id)].append(
                    (row.id, wanted[row.id].url, row.service_post_id, ensure_utc(wanted[row.id].published_at)))
        readings: list[MetricReading] = []
        for (brand_id, account_id), items in groups.items():
            resolved = posting.resolve(ctx, brand_id)
            if resolved is None:
                continue
            since = min(item[3] for item in items) - dt.timedelta(days=1)
            try:
                page = await resolved.service.page_posts(account_id, max(since, utc_now() - dt.timedelta(days=365)))
            except ServiceError:
                continue
            by_url = {_norm(post.url): post for post in page}
            by_id = {post.service_post_id: post for post in page if post.service_post_id}
            for publication_id, url, service_post_id, _ in items:
                found = (by_id.get(service_post_id) if service_post_id else None) or by_url.get(_norm(url))
                if found is None:
                    continue
                readings.append(MetricReading(publication_id=publication_id,
                                              captured_at=found.captured_at or utc_now(), **found.numbers.as_dict()))
        return readings


def _norm(url: str) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()
