"""The clean "not connected" implementations. Not connected is a state, never an error."""

from __future__ import annotations

from datetime import datetime

from content0.contracts.base import ErrorInfo
from content0.providers.base import (
    ActivityItem,
    BorrowedToken,
    ConnectionState,
    MetricReading,
    PublishedRef,
    PublishRequest,
    PublishResult,
    SourceContent,
    SourceError,
    SourceRef,
)
from content0.tenancy.context import TenantContext

ZER0_REASON = "Connections come through Zer0 (phase 3)"
NO_PUBLISHER_REASON = ("No publisher is connected. Post from the ready-to-post pack and mark the post as "
                       "published.")
NO_PERFORMANCE_REASON = "No performance source is connected. Type the numbers in or import a CSV."

# What a person can do instead, per source kind that needs a connection.
ALTERNATIVES: dict[str, str] = {
    "google_doc": "Download the document as PDF and upload it, or paste its text.",
    "figma": "Export the guidelines as PDF and upload them, or enter the values by hand.",
}
TARGET_OF_KIND: dict[str, str] = {"google_doc": "google", "figma": "figma"}


def _not_connected(reason: str = ZER0_REASON) -> ConnectionState:
    return ConnectionState(state="not_connected", reason=reason)


class NotConnectedSources:
    """Serves the ``google_doc`` and ``figma`` source kinds until Zer0 lends the connections."""

    kinds: frozenset[str] = frozenset({"google_doc", "figma"})

    def state(self, ctx: TenantContext) -> ConnectionState:
        return _not_connected()

    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent:
        raise SourceError("needs_connection", "This source needs a Zer0 connection.",
                          hint=ALTERNATIVES.get(source.kind), status=409)


class NotConnectedGoogle(NotConnectedSources):
    """Only Google: Figma has its own token (A232)."""

    kinds: frozenset[str] = frozenset({"google_doc"})


class NoConnections:
    """``ConnectionProvider`` with nothing to lend."""

    def state(self, ctx: TenantContext, target: str) -> ConnectionState:
        return _not_connected()

    async def access_token(self, ctx: TenantContext, target: str, scopes: list[str]) -> BorrowedToken:
        raise SourceError("needs_connection", f"{target} is not connected.", status=409)


class NoActivity:
    """``ActivityProvider`` that contributes nothing."""

    def state(self, ctx: TenantContext) -> ConnectionState:
        return _not_connected()

    async def recent(self, ctx: TenantContext, since: datetime, limit: int) -> list[ActivityItem]:
        return []


class NoPublisher:
    """``CONTENT0_PUBLISHER=none``: people post from the ready-to-post pack."""

    key = "none"

    def state(self, ctx: TenantContext) -> ConnectionState:
        return _not_connected(NO_PUBLISHER_REASON)

    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult:
        # The core never calls this while the state is not "connected".
        return PublishResult(
            status="failed", retryable=False,
            error=ErrorInfo(code="publisher_not_connected", message=NO_PUBLISHER_REASON),
        )


class NoPerformanceSource:
    """``CONTENT0_PERFORMANCE_SOURCE=none``: numbers are typed in or imported."""

    key = "none"

    def state(self, ctx: TenantContext) -> ConnectionState:
        return _not_connected(NO_PERFORMANCE_REASON)

    async def fetch(self, ctx: TenantContext, refs: list[PublishedRef]) -> list[MetricReading]:
        return []
