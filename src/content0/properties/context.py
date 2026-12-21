"""What production reads from properties (architecture.md › Internal interfaces › Phase 2).

Slice P2-0 lands these as placeholders that return nothing, so production behaves exactly as in Phase 1;
slice P2-D fills in the bodies (a search over ``property_item_chunk``) and keeps the signatures. Called from
``agent/steps/context.py`` in a worker thread (sync, ``tenant_session`` inside).
"""

from __future__ import annotations

from content0.contracts.properties import AlreadySaid, ItemFact
from content0.tenancy.context import TenantContext

ALREADY_SAID_HITS = 3


def already_said(ctx: TenantContext, brand_id: str, query: str, k: int = ALREADY_SAID_HITS) -> list[AlreadySaid]:
    """Passages of the brand's own published content (property items) on the subject of ``query``, best
    first. Production adds them as facts ``[S1..]`` and lists them on the plan as ``already_said`` (A69)."""
    return []


def item_facts(ctx: TenantContext, item_id: str) -> list[ItemFact]:
    """The passages of one property item, in order: the only fact source of a post made from it (A69)."""
    return []
