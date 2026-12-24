"""Job handler of ``learn_notes`` (slice P2-E): collect, learn, save (api.md › Phase 2 jobs).

Nothing is written before the model has answered: a run whose every call failed leaves the notes exactly as they
were and fails with the model's reason.
"""

from __future__ import annotations

import anyio

from content0.agent.learning import service
from content0.agent.learning.distil import distil
from content0.agent.learning.pairs import collect
from content0.contracts.jobs import StepDef
from content0.deps import get_deps
from content0.errors import AppError, ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

STEPS = [
    StepDef(key="collect", label="Reading approved posts", hint="What the agent wrote and what the team approved."),
    StepDef(key="learn", label="Finding what the team changes", hint="At most 30 posts per call."),
    StepDef(key="save", label="Saving notes", hint="Notes you edited or switched off stay as you left them."),
]
UNCHANGED = "The existing notes were not changed."


async def handle_learn_notes(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str}`` -> ``{"note_ids": [str], "pairs": int}``."""
    brand_id = str(input.get("brand_id") or "")
    if not brand_id:
        raise ValidationFailed("brand_id: required.")
    report.declare(STEPS)

    report.start("collect")
    collected = await anyio.to_thread.run_sync(lambda: collect(ctx, brand_id, job_id=report.job_id or None))
    pairs = len(collected.pairs)
    report.done("collect", f"{pairs} edited of {collected.total} approved post(s) since the last run")
    if not pairs:
        report.skip("learn", "No approved post was edited or refined since the last run.")
        report.skip("save")
        return {"note_ids": [], "pairs": 0}

    report.start("learn")
    existing = await anyio.to_thread.run_sync(service.existing_notes, ctx, brand_id)
    deps = get_deps()
    learned = await distil(deps.llm, tenant=ctx.tenant, job_id=report.job_id or None, usage=report.usage,
                           brand=collected.brand_name, pairs=collected.pairs, existing=existing,
                           parallel=max(1, int(deps.settings.llm_parallel)))
    if not learned.succeeded:
        first = learned.errors[0] if learned.errors else None
        message = first.message if first else "The model gave no usable answer."
        raise AppError(first.code if first else "llm_error", f"{message} {UNCHANGED}",
                       first.hint if first else None)
    detail = f"{len(learned.notes)} note(s) in {learned.calls} call(s)"
    if learned.dropped:
        detail += f"; {learned.dropped} post(s) left out after the model failed on them"
    report.done("learn", detail)

    report.start("save")
    note_ids, kept = await anyio.to_thread.run_sync(
        lambda: service.save_learned(ctx, brand_id, learned.notes, total=collected.total,
                                     job_id=report.job_id or None))
    saved = f"{len(note_ids)} note(s) saved"
    if kept:
        saved += f"; {kept} left as you set them"
    report.done("save", saved)
    return {"note_ids": note_ids, "pairs": pairs}
