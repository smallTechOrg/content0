"""Job handlers of ``produce_post``, ``refine_post`` and ``render_post``. (Slice P1-E fills this in.)

A handler sets ``post.job_id`` to null when it ends, whatever the outcome.
"""

from __future__ import annotations

from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

_OWNER = "P1-E: agent/jobs.py"


async def handle_produce_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_ids": [str]}`` -> ``{"post_ids": [str], "failed": [{"post_id", "code", "message"}]}``."""
    raise NotImplementedError(_OWNER)


async def handle_refine_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_id": str, "request": RefineRequest}`` -> ``{"post_id": str, "revision": int}``."""
    raise NotImplementedError(_OWNER)


async def handle_render_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_id": str, "asset_id": str | null}`` (null = every asset, used by restore) ->
    ``{"post_id": str, "revision": int}``."""
    raise NotImplementedError(_OWNER)
