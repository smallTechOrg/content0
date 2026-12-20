"""Job handler of ``brand_extract``. (Slice P1-B fills this in.)"""

from __future__ import annotations

from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def handle_brand_extract(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str, "source_ids": [str] | null}`` -> result ``{"proposal_id": str}``.
    Steps: gather, profile, tokens, rules, validate."""
    raise NotImplementedError("P1-B: brands/jobs.py :: handle_brand_extract")
