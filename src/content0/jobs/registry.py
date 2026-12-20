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
