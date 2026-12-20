"""Job handler of ``brand_extract``."""

from __future__ import annotations

from content0.brands.extract import STEPS, extract_brand
from content0.contracts.jobs import StepDef
from content0.deps import get_deps
from content0.errors import ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def handle_brand_extract(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str, "source_ids": [str] | null}`` -> result ``{"proposal_id": str}``.
    Steps: gather, profile, tokens, rules, validate."""
    brand_id = input.get("brand_id")
    source_ids = input.get("source_ids")
    if not isinstance(brand_id, str) or not brand_id:
        raise ValidationFailed("The job has no brand to read.")
    if source_ids is not None and not (isinstance(source_ids, list) and all(isinstance(i, str) for i in source_ids)):
        raise ValidationFailed("The selected sources are not a list of ids.")
    report.declare([StepDef(key=key, label=label, hint=hint) for key, label, hint in STEPS])
    deps = get_deps()
    proposal_id = await extract_brand(ctx, brand_id, llm=deps.llm, providers=deps.providers, report=report,
                                      source_ids=source_ids)
    return {"proposal_id": proposal_id}
