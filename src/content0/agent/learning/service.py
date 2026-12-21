"""Brand memory: list, edit, switch, delete, learn now (api.md › Brand memory). Slice P2-E."""

from __future__ import annotations

from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext


def start_learning(ctx: TenantContext, brand_id: str) -> str:
    """Submit ``learn_notes`` for the brand and return the job id (route "learn now" and the weekly tick)."""
    raise NotBuilt("Learning from approvals and edits")
