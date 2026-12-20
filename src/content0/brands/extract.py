"""The brand import pipeline: gather, (digest), profile, tokens, rules, validate (agent.md › Brand import).
(Slice P1-B fills this in.)"""

from __future__ import annotations

from content0.jobs.reporter import StepReporter
from content0.llm.client import LLMClient
from content0.providers.registry import Providers
from content0.tenancy.context import TenantContext


async def extract_brand(ctx: TenantContext, brand_id: str, *, llm: LLMClient, providers: Providers,
                        report: StepReporter, source_ids: list[str] | None = None) -> str:
    """Run the extraction and store a ``ready`` proposal. Returns the proposal id."""
    raise NotImplementedError("P1-B: brands/extract.py :: extract_brand")
