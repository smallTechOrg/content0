"""Job handlers of ``property_refresh``, ``repurpose_item`` and ``gap_ideas`` (slice P2-D)."""

from __future__ import annotations

from content0.errors import NotBuilt
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def handle_property_refresh(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"property_id": str, "urls": [str] | null}`` -> ``{"property_id", "added", "updated",
    "unchanged"}``."""
    raise NotBuilt("Reading properties")


async def handle_repurpose_item(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"item_id": str, "notes": str | null, "allow_video": bool}`` -> ``{"item_id", "candidate_ids"}``."""
    raise NotBuilt("Repurposing")


async def handle_gap_ideas(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str, "max_ideas": int}`` -> ``{"idea_ids": [str]}`` (ideas of source ``gap``)."""
    raise NotBuilt("Gap suggestions")
