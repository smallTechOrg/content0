"""In-process stand-ins for the two Phase 4 hand-off points (architecture.md › Publishing and performance).

They speak no network protocol: they record what they were handed and answer from a script. Install them by
setting ``deps.providers.publisher`` / ``deps.providers.performance`` on the wiring a test installed with
``reset_deps``. Never importable from ``src/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from content0.clock import utc_now
from content0.contracts.base import ErrorInfo
from content0.providers.base import (
    ConnectionState,
    MetricReading,
    PublishedRef,
    PublishRequest,
    PublishResult,
)
from content0.tenancy.context import TenantContext


@dataclass
class FakePublisher:
    """``script``: one entry per call, each "ok", "retry" (temporary failure) or "fail" (permanent); the last
    entry repeats. A published answer carries ``https://social.example/<channel>/<publication id>``."""

    script: list[str] = field(default_factory=lambda: ["ok"])
    connected: bool = True
    key: str = "fake"
    requests: list[PublishRequest] = field(default_factory=list)

    def state(self, ctx: TenantContext) -> ConnectionState:
        if self.connected:
            return ConnectionState(state="connected", reason="The stand-in publisher is connected.")
        return ConnectionState(state="not_connected", reason="The stand-in publisher is off.")

    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult:
        self.requests.append(request)
        step = self.script[min(len(self.requests) - 1, len(self.script) - 1)]
        if step == "ok":
            return PublishResult(status="published", published_at=utc_now(), external_id=request.publication_id,
                                 url=f"https://social.example/{request.pack.channel}/{request.publication_id}")
        return PublishResult(status="failed", retryable=step == "retry",
                             error=ErrorInfo(code="stand_in_failure", message=f"Scripted {step}."))


@dataclass
class FakePerformanceSource:
    """Answers each ref with ``numbers`` (the same for every ref) and records the refs it was asked for."""

    numbers: dict[str, int] = field(default_factory=lambda: {"impressions": 1000, "reactions": 40})
    connected: bool = True
    key: str = "fake"
    asked: list[list[PublishedRef]] = field(default_factory=list)

    def state(self, ctx: TenantContext) -> ConnectionState:
        if self.connected:
            return ConnectionState(state="connected", reason="The stand-in metrics source is connected.")
        return ConnectionState(state="not_connected", reason="The stand-in metrics source is off.")

    async def fetch(self, ctx: TenantContext, refs: list[PublishedRef]) -> list[MetricReading]:
        self.asked.append(list(refs))
        return [MetricReading(publication_id=ref.publication_id, captured_at=utc_now(), **self.numbers)
                for ref in refs]
