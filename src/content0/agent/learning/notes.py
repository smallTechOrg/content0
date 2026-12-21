"""What production reads from learning (architecture.md › Internal interfaces › Phase 2).

Slice P2-0 lands these as placeholders that return nothing, so production behaves exactly as in Phase 1;
slice P2-E fills in the bodies and keeps the signatures. They are called from ``agent/steps/context.py`` in a
worker thread (sync, ``tenant_session`` inside).
"""

from __future__ import annotations

from content0.contracts.base import Channel
from content0.contracts.brand import ExamplePost
from content0.tenancy.context import TenantContext

MAX_NOTES = 8
MAX_EXAMPLES = 4
OPENINGS_DAYS = 30


def enabled_notes(ctx: TenantContext, brand_id: str) -> list[str]:
    """The texts of the brand's enabled ``brand_memory`` notes, kind ``preference`` first, at most
    ``MAX_NOTES``. They reach prompts under "WHAT THIS TEAM PREFERS" (agent.md › Direction block)."""
    return []


def approved_examples(ctx: TenantContext, brand_id: str, channels: list[Channel],
                      limit: int = MAX_EXAMPLES) -> list[ExamplePost]:
    """Captions of the brand's approved (later also published) posts on these channels, newest first."""
    return []


def used_openings(ctx: TenantContext, brand_id: str, days: int = OPENINGS_DAYS) -> list[str]:
    """The opening lines of the brand's approved posts of the last ``days`` days: "already used"."""
    return []
