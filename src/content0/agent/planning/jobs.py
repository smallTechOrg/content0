"""Job handler of ``weekly_batch`` (slice P2-B)."""

from __future__ import annotations

from content0.errors import NotBuilt
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def handle_weekly_batch(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"batch_id": str}`` -> ``{"batch_id": str, "proposed": int, "unfilled": int}``.
    Steps: collect, coverage, candidates, rank, assign (agent.md › Weekly planning)."""
    raise NotBuilt("The weekly batch")
