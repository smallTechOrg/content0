"""``run_refine`` and ``rerender``. (Slice P1-E fills this in.)"""

from __future__ import annotations

from content0.contracts.production import RefineRequest, RefineResult
from content0.deps import Deps
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

_OWNER = "P1-E: agent/refine.py"


async def run_refine(ctx: TenantContext, post_id: str, request: RefineRequest, *, deps: Deps,
                     report: StepReporter) -> RefineResult:
    """A refine that fails leaves the post exactly as it was."""
    raise NotImplementedError(_OWNER)


async def rerender(ctx: TenantContext, post_id: str, asset_id: str | None, *, deps: Deps,
                   report: StepReporter) -> RefineResult:
    """Render and preflight again, no LLM. ``asset_id`` None = every asset (used by restore)."""
    raise NotImplementedError(_OWNER)
