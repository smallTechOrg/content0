"""``run_production``: context, plan, draft, review, design, render, (motion), preflight, save.
(Slice P1-E fills this in.)"""

from __future__ import annotations

from content0.contracts.production import PostRequest, ProductionResult
from content0.deps import Deps
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def run_production(ctx: TenantContext, requests: list[PostRequest], *, deps: Deps,
                         report: StepReporter) -> ProductionResult:
    raise NotImplementedError("P1-E: agent/pipeline.py :: run_production")
