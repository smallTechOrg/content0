"""Properties, items, history import, repurposing (api.md › Properties). Slice P2-D."""

from __future__ import annotations

from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext


def start_refresh(ctx: TenantContext, property_id: str, urls: list[str] | None = None) -> str:
    """Submit ``property_refresh`` for a website or blog property (``urls``: pages given by hand) and return the
    job id. Route "read now" and the daily tick."""
    raise NotBuilt("Reading properties")
