"""The usage ledger: one ``llm_call`` row and one ``llm_call`` log line per attempt."""

from __future__ import annotations

from content0.db.models import LlmCall
from content0.db.session import tenant_session
from content0.llm.client import CallContext
from content0.logging import get_logger
from content0.tenancy.context import system_context

log = get_logger(__name__)


def summary(text: str, limit: int = 120) -> str:
    return " ".join(text.split())[:limit]


def record_call(ctx: CallContext, *, model: str, attempt: int, prompt_tokens: int = 0,
                completion_tokens: int = 0, latency_ms: int = 0, finish_reason: str = "",
                input_summary: str = "", output_summary: str = "", error_code: str | None = None) -> None:
    """Never raises: a ledger problem must not fail the call it describes."""
    log.info("llm_call", purpose=ctx.purpose, model=model, attempt=attempt, prompt_tokens=prompt_tokens,
             completion_tokens=completion_tokens, latency_ms=latency_ms, finish_reason=finish_reason,
             input_summary=input_summary, output_summary=output_summary, error=error_code,
             tenant=ctx.tenant, job_id=ctx.job_id)
    try:
        with tenant_session(system_context(ctx.tenant)) as session:
            session.add(LlmCall(job_id=ctx.job_id, purpose=ctx.purpose, model=model,
                                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                                latency_ms=latency_ms, ok=error_code is None, error_code=error_code))
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("llm_ledger_failed", error=type(exc).__name__)
