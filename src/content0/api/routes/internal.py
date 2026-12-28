"""``/internal/*``: called by Cloud Tasks and Cloud Scheduler, never by a person (A183).

Every route needs ``Authorization: Bearer <CONTENT0_INTERNAL_TOKEN>`` (compared in constant time). The tick also takes
Google's token of ``CONTENT0_TICK_SERVICE_ACCOUNT``, which Cloud Scheduler sends by itself (A238). Without a configured
token the routes answer 404, as if they did not exist. No session, no tenant from the request: a job carries its own
tenant and actor, and the tick walks every tenant.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from content0.auth import google_caller
from content0.config import get_settings
from content0.errors import NotFound, Unauthenticated
from content0.jobs import runner, schedule

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


def require_internal(request: Request, *, scheduler: bool = False) -> None:
    settings = get_settings()
    configured = settings.internal_token
    expected = configured.get_secret_value() if configured else ""
    if not expected:
        raise NotFound("Not found.")
    header = request.headers.get("authorization", "")
    scheme, _, given = header.partition(" ")
    given = given.strip()
    if scheme.lower() == "bearer" and hmac.compare_digest(given.encode(), expected.encode()):
        return
    account = (settings.tick_service_account or "").strip()
    if scheduler and account and scheme.lower() == "bearer" and google_caller.is_from(
            given, account=account, audience=settings.public_url.rstrip("/")):
        return
    raise Unauthenticated("This internal route needs the internal token.")


@router.post("/jobs/{job_id}/run")
def run_job(job_id: str, request: Request) -> JSONResponse:
    """Run one job now, inside this request. A job that is not queued (already running, finished or cancelled)
    is not run again; the answer is 200 either way so Cloud Tasks does not retry."""
    require_internal(request)
    runner.run_job(job_id)
    return JSONResponse({"job_id": job_id, "status": "done"})


@router.post("/tick")
def tick(request: Request) -> JSONResponse:
    """The scheduler's minute: fail stale runs, sweep old previews, re-dispatch stuck jobs, then start what the
    schedule says is due (weekly batch, daily property read, weekly learning)."""
    require_internal(request, scheduler=True)
    stale = runner.fail_stale_jobs()
    requeued, never_started = (runner.requeue_stuck_jobs() if get_settings().job_mode == "cloud_tasks"
                               else (0, 0))
    result = schedule.tick()
    return JSONResponse({
        "stale_failed": stale, "requeued": requeued, "never_started": never_started,
        "weekly_batches": len(result.weekly_batches), "property_reads": len(result.property_reads),
        "learning": len(result.learning), "errors": result.errors,
    })
