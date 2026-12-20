"""``GET /api/jobs/{id}`` (polled once a second, A34) and ``POST /api/jobs/{id}/cancel``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Envelope
from content0.contracts.jobs import JobView
from content0.jobs import runner
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["service"])


@router.get("/jobs/{job_id}", response_model=Envelope[JobView])
def get_job(job_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(runner.get_job(ctx, job_id))


@router.post("/jobs/{job_id}/cancel", response_model=Envelope[JobView])
def cancel_job(job_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """A queued job is cancelled at once; a running job stops at the next step boundary."""
    runner.request_cancel(ctx, job_id)
    return ok(runner.get_job(ctx, job_id))
