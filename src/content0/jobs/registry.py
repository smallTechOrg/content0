"""Job kind -> handler, imported lazily so the runner never pulls in a pipeline it does not run."""

from __future__ import annotations

import importlib
from collections.abc import Awaitable, Callable
from typing import cast

from content0.contracts.jobs import JobKind
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

JobHandler = Callable[[TenantContext, dict, StepReporter], Awaitable[dict]]   # (ctx, input, report) -> result

HANDLERS: dict[JobKind, str] = {
    "brand_extract": "content0.brands.jobs:handle_brand_extract",
    "produce_post": "content0.agent.jobs:handle_produce_post",
    "refine_post": "content0.agent.jobs:handle_refine_post",
    "render_post": "content0.agent.jobs:handle_render_post",
    # Phase 2: each handler lives in the slice that owns the work (placeholders raise NotBuilt until it lands).
    "weekly_batch": "content0.agent.planning.jobs:handle_weekly_batch",           # P2-B
    "property_refresh": "content0.properties.jobs:handle_property_refresh",       # P2-D
    "repurpose_item": "content0.properties.jobs:handle_repurpose_item",           # P2-D
    "gap_ideas": "content0.properties.jobs:handle_gap_ideas",                     # P2-D (A67)
    "learn_notes": "content0.agent.learning.jobs:handle_learn_notes",             # P2-E
    "produce_animation": "content0.agent.animation:handle_produce_animation",     # P3-B
}


def resolve(kind: str) -> JobHandler:
    """The handler of a job kind. Tests may put a callable in ``HANDLERS`` instead of a path."""
    target = HANDLERS.get(cast(JobKind, kind))
    if target is None:
        raise KeyError(f"No handler is registered for job kind {kind!r}")
    if callable(target):
        return cast(JobHandler, target)
    module_name, _, function_name = target.partition(":")
    return cast(JobHandler, getattr(importlib.import_module(module_name), function_name))
