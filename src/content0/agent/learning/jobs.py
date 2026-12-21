"""Job handler of ``learn_notes`` (slice P2-E)."""

from __future__ import annotations

from content0.errors import NotBuilt
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def handle_learn_notes(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str}`` -> ``{"note_ids": [str], "pairs": int}``."""
    raise NotBuilt("Learning from approvals and edits")
