"""The job runner: ``thread`` (in-process pool, the local default), ``inline`` (tests), ``cloud_tasks``
(production: ``jobs/cloud_tasks.py`` and ``POST /internal/jobs/{id}/run``). Same shape as the other Zer0 Python
agents."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from content0.clock import utc_now
from content0.config import get_settings
from content0.contracts.jobs import JobKind, JobSubject, JobView, StepState, UsageView
from content0.db.models import AssetFile, Job
from content0.db.session import tenant_session
from content0.db.system import system_session
from content0.errors import AppError, NotFound
from content0.jobs import registry
from content0.jobs.reporter import JobCancelled, StepReporter
from content0.logging import get_logger, job_context
from content0.tenancy.context import Actor, TenantContext, system_context

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = get_logger(__name__)

STALE_AFTER = timedelta(minutes=10)
PREVIEW_MAX_AGE = timedelta(hours=24)
RESTART_MESSAGE = "The server restarted during this run. Start it again."
STALE_MESSAGE = "This run stopped responding and was ended. Start it again."

_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()


# --- submit and dispatch ------------------------------------------------------------------------------

def enqueue(session: Session, ctx: TenantContext, kind: JobKind, input: dict, *,
            subject: tuple[str, str] | None = None) -> str:
    """Add a queued job row to the caller's ``tenant_session`` (flushed, not dispatched) and return its id.

    For callers that must store the job id on their own row in the same transaction (``post.job_id``):
    ``enqueue`` inside the session, then ``dispatch(job_id)`` after it has committed.
    """
    job = Job(kind=kind, status="queued", input=input, steps=[], usage=UsageView().model_dump(),
              subject_type=subject[0] if subject else None, subject_id=subject[1] if subject else None,
              created_by_sub=ctx.actor.sub, created_by_email=ctx.actor.email,
              created_by_name=ctx.actor.name, created_by_role=ctx.role)
    session.add(job)
    session.flush()
    return job.id


def submit(ctx: TenantContext, kind: JobKind, input: dict, *,
           subject: tuple[str, str] | None = None) -> str:
    """Create the job row (queued) with the context it will run with, then dispatch it. Returns the id.

    Call it after the caller's own ``tenant_session`` has committed: in ``inline`` mode the job runs here.
    """
    with tenant_session(ctx) as session:
        job_id = enqueue(session, ctx, kind, input, subject=subject)
    dispatch(job_id)
    return job_id


def dispatch(job_id: str) -> None:
    mode = get_settings().job_mode
    if mode == "inline":
        _run_inline(job_id)
    elif mode == "thread":
        _get_pool().submit(_run_logged, job_id)
    else:
        _dispatch_cloud_task(job_id)


DISPATCH_FAILED_MESSAGE = "This run could not be queued. Start it again."
NEVER_STARTED_MESSAGE = "This run never started. Start it again."
REQUEUE_AFTER = timedelta(minutes=10)
GIVE_UP_AFTER = timedelta(hours=2)


def _dispatch_cloud_task(job_id: str) -> None:
    """``cloud_tasks`` mode: create the job's task. A job whose task cannot be created ends ``failed`` at once
    (the caller's request still succeeds and the person sees the run fail with a reason)."""
    from content0.jobs import cloud_tasks

    try:
        cloud_tasks.enqueue(job_id)
    except Exception as exc:  # noqa: BLE001 - never leave a job queued with no task behind it
        log.warning("job_dispatch_failed", job_id=job_id, error=type(exc).__name__)
        _fail_queued(Job.id == job_id, "job_dispatch_failed", DISPATCH_FAILED_MESSAGE)


def _fail_queued(where: Any, code: str, message: str) -> int:
    now = utc_now()
    with system_session() as session:
        jobs = session.scalars(select(Job).where(Job.status == "queued", where)).all()
        for job in jobs:
            job.status = "failed"
            job.error = {"code": code, "message": message}
            job.finished_at = now
        return len(jobs)


def requeue_stuck_jobs() -> tuple[int, int]:
    """``cloud_tasks`` mode, from the tick: jobs queued for 10 minutes are dispatched again (the task name is the
    job id, so a task that still exists is not duplicated; the claim in ``run_job`` makes a second run a no-op);
    jobs queued for two hours are failed. Returns (dispatched again, failed)."""
    now = utc_now()
    failed = _fail_queued(Job.created_at < now - GIVE_UP_AFTER, "job_interrupted", NEVER_STARTED_MESSAGE)
    with system_session() as session:
        stuck = list(session.scalars(select(Job.id).where(Job.status == "queued",
                                                          Job.created_at < now - REQUEUE_AFTER)))
    for job_id in stuck:
        dispatch(job_id)
    return len(stuck), failed


def _run_inline(job_id: str) -> None:
    """Run now. From inside a running event loop the job gets its own thread (asyncio.run needs one)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        run_job(job_id)
        return
    thread = threading.Thread(target=_run_logged, args=(job_id,), name=f"job-{job_id}")
    thread.start()
    thread.join()


def _run_logged(job_id: str) -> None:
    try:
        run_job(job_id)
    except Exception:  # pragma: no cover - run_job handles handler errors itself
        log.exception("job_runner_error", job_id=job_id)


def _get_pool() -> ThreadPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=max(1, get_settings().job_workers),
                                       thread_name_prefix="content0-job")
        return _pool


def reset_job_pool() -> None:
    """Stop the worker pool (tests; shutdown). Running jobs finish first."""
    global _pool
    with _pool_lock:
        pool, _pool = _pool, None
    if pool is not None:
        pool.shutdown(wait=True)


# --- run ------------------------------------------------------------------------------------------------

def run_job(job_id: str) -> None:
    """Claim the job atomically, build the context from its row, run the handler, record the outcome."""
    now = utc_now()
    with system_session() as session:
        claimed = session.execute(
            update(Job).where(Job.id == job_id, Job.status == "queued")
            .values(status="running", started_at=now, heartbeat_at=now, attempts=Job.attempts + 1)
        ).rowcount
        if not claimed:
            return   # someone else has it, or it was cancelled
        row = session.get(Job, job_id)
        assert row is not None
        ctx = TenantContext(
            tenant=row.tenant,
            actor=Actor(sub=row.created_by_sub, email=row.created_by_email, name=row.created_by_name),
            role=row.created_by_role,  # type: ignore[arg-type]
            source="job",
        )
        kind, job_input = row.kind, dict(row.input or {})

    reporter = StepReporter(ctx, job_id, kind)
    with job_context(job_id, ctx.tenant, ctx.actor.sub):
        log.info("job_start", kind=kind)
        try:
            handler = registry.resolve(kind)
            result = asyncio.run(handler(ctx, job_input, reporter))
        except JobCancelled:
            _finish(ctx, job_id, reporter, status="cancelled")
            log.info("job_end", kind=kind, status="cancelled")
        except AppError as exc:
            reporter.fail_running_steps()
            error = {"code": exc.code, "message": exc.message}
            if exc.hint:
                error["hint"] = exc.hint
            _finish(ctx, job_id, reporter, status="failed", error=error)
            log.info("job_end", kind=kind, status="failed", error=exc.code)
        except Exception as exc:
            reporter.fail_running_steps()
            log.exception("job_end", kind=kind, status="failed", error=type(exc).__name__)
            _finish(ctx, job_id, reporter, status="failed",
                    error={"code": "internal_error", "message": "Something went wrong during this run."})
        else:
            _finish(ctx, job_id, reporter, status="succeeded", result=result if isinstance(result, dict) else {})
            log.info("job_end", kind=kind, status="succeeded")


def _finish(ctx: TenantContext, job_id: str, reporter: StepReporter, *, status: str,
            result: dict | None = None, error: dict | None = None) -> None:
    with tenant_session(ctx) as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        job.status = status
        job.result = result
        job.error = error
        job.steps = [step.model_dump(mode="json") for step in reporter.steps()]
        job.usage = reporter.usage.as_dict()
        job.finished_at = utc_now()


# --- cancel, read ---------------------------------------------------------------------------------------

def request_cancel(ctx: TenantContext, job_id: str) -> None:
    """A queued job is cancelled at once; a running job stops at its next step boundary."""
    with tenant_session(ctx) as session:
        job = session.get(Job, job_id)
        if job is None:
            raise NotFound("This job does not exist.")
        if job.status == "queued":
            job.status = "cancelled"
            job.finished_at = utc_now()
        elif job.status == "running":
            job.cancel_requested = True


def get_job(ctx: TenantContext, job_id: str) -> JobView:
    with tenant_session(ctx) as session:
        job = session.get(Job, job_id)
        if job is None:
            raise NotFound("This job does not exist.")
        return job_view(job)


JOB_SUBJECT_TYPES = ("brand", "post", "weekly_batch", "property", "property_item")


def job_view(job: Job) -> JobView:
    subject = None
    if job.subject_type in JOB_SUBJECT_TYPES and job.subject_id:
        subject = JobSubject(type=job.subject_type, id=job.subject_id)  # type: ignore[arg-type]
    return JobView(
        id=job.id, kind=job.kind, status=job.status,  # type: ignore[arg-type]
        steps=[StepState.model_validate(step) for step in (job.steps or [])],
        error=job.error or None, result=job.result, usage=UsageView.model_validate(job.usage or {}),
        subject=subject, created_at=job.created_at, started_at=job.started_at, finished_at=job.finished_at,
    )


def active_job_id(ctx: TenantContext, subject_type: str, subject_id: str,
                  session: Session | None = None) -> str | None:
    """The id of a queued or running job on a subject, if any ("the agent is still working").
    Pass the caller's ``tenant_session`` to ask inside its transaction."""
    statement = (
        select(Job.id).where(Job.subject_type == subject_type, Job.subject_id == subject_id,
                             Job.status.in_(("queued", "running"))).order_by(Job.created_at.desc()).limit(1)
    )
    if session is not None:
        return session.scalar(statement)
    with tenant_session(ctx) as own:
        return own.scalar(statement)


# --- recovery -------------------------------------------------------------------------------------------

def _fail_jobs(where: Any, message: str) -> int:
    now = utc_now()
    with system_session() as session:
        jobs = session.scalars(select(Job).where(Job.status == "running", where)).all()
        for job in jobs:
            steps = []
            for step in job.steps or []:
                steps.append({**step, "status": "error"} if step.get("status") == "running" else step)
            job.steps = steps
            job.status = "failed"
            job.error = {"code": "job_interrupted", "message": message}
            job.finished_at = now
        return len(jobs)


def fail_stale_jobs() -> int:
    """Running without a heartbeat for 10 minutes -> failed. Also sweeps preview files older than a day."""
    cutoff = utc_now() - STALE_AFTER
    count = _fail_jobs((Job.heartbeat_at.is_(None)) | (Job.heartbeat_at < cutoff), STALE_MESSAGE)
    sweep_previews()
    return count


def recover_after_restart() -> int:
    """``thread`` mode at start: jobs left running by a previous process are failed; queued jobs are
    dispatched again."""
    count = _fail_jobs(Job.id.is_not(None), RESTART_MESSAGE)
    with system_session() as session:
        queued = list(session.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at)))
    for job_id in queued:
        dispatch(job_id)
    return count


def sweep_previews() -> int:
    """Delete ``preview`` files older than 24 hours (data.md)."""
    from content0.deps import get_deps

    cutoff = utc_now() - PREVIEW_MAX_AGE
    with system_session() as session:
        rows = session.execute(
            select(AssetFile.tenant, AssetFile.id).where(AssetFile.kind == "preview",
                                                         AssetFile.created_at < cutoff)
        ).all()
    files = get_deps().files
    removed = 0
    for tenant, file_id in rows:
        try:
            files.delete(system_context(tenant), file_id)
            removed += 1
        except AppError:
            continue
    return removed
