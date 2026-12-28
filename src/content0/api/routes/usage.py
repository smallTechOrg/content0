"""``GET /api/usage``: LLM usage totals of the tenant."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from content0.api.envelope import ok
from content0.clock import ensure_utc, utc_now
from content0.contracts.api import Envelope, UsageTotals
from content0.db.models import Job, LlmCall
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin

router = APIRouter(tags=["service"])


@router.get("/usage", response_model=Envelope[UsageTotals])
def get_usage(from_: datetime | None = Query(default=None, alias="from"),
              to: datetime | None = Query(default=None),
              ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    start = ensure_utc(from_) if from_ else None
    end = ensure_utc(to) if to else None
    with tenant_session(ctx) as session:
        calls = select(func.count(LlmCall.id), func.coalesce(func.sum(LlmCall.prompt_tokens), 0),
                       func.coalesce(func.sum(LlmCall.completion_tokens), 0), func.min(LlmCall.created_at))
        jobs = select(func.count(Job.id), func.min(Job.created_at))
        if start:
            calls, jobs = calls.where(LlmCall.created_at >= start), jobs.where(Job.created_at >= start)
        if end:
            calls, jobs = calls.where(LlmCall.created_at <= end), jobs.where(Job.created_at <= end)
        llm_calls, prompt_tokens, completion_tokens, first_call = session.execute(calls).one()
        job_count, first_job = session.execute(jobs).one()
    earliest = [ensure_utc(value) for value in (first_call, first_job) if value is not None]
    since = start or (min(earliest) if earliest else utc_now())
    return ok(UsageTotals(llm_calls=llm_calls, prompt_tokens=int(prompt_tokens),
                          completion_tokens=int(completion_tokens), jobs=job_count, since=since))
