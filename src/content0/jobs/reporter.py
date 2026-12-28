"""``StepReporter``: what a handler uses to declare steps and report progress on the job row."""

from __future__ import annotations

import time

from content0.clock import utc_now
from content0.contracts.jobs import StepDef, StepState
from content0.db.models import Job
from content0.db.session import tenant_session
from content0.llm.client import Usage
from content0.logging import get_logger
from content0.tenancy.context import TenantContext

log = get_logger(__name__)


class JobCancelled(Exception):
    """Raised at a step boundary when cancellation was requested."""


class StepReporter:
    def __init__(self, ctx: TenantContext, job_id: str, kind: str = "") -> None:
        self.ctx = ctx
        self.job_id = job_id
        self.kind = kind
        self.usage = Usage()
        self._steps: list[StepState] = []
        self._started: dict[str, float] = {}

    # --- the handler's interface ---------------------------------------------------------------

    def declare(self, steps: list[StepDef]) -> None:
        """Set the list of steps (all pending). Call once, before the first ``start``."""
        self._steps = [StepState(key=s.key, label=s.label, hint=s.hint) for s in steps]
        self._save()

    def start(self, key: str) -> None:
        """Mark a step running. This is a step boundary: a requested cancel stops the job here."""
        if self.cancelled():
            raise JobCancelled()
        step = self._step(key)
        step.status = "running"
        self._started[key] = time.monotonic()
        self._save()
        log.info("job_step", kind=self.kind, step=key, status="running")

    def done(self, key: str, detail: str = "") -> None:
        self._finish(key, "done", detail)

    def skip(self, key: str, detail: str = "") -> None:
        self._finish(key, "skipped", detail)

    def note(self, key: str, detail: str) -> None:
        """Update the detail of a step while it is running."""
        self._step(key).detail = detail
        self._save()

    def cancelled(self) -> bool:
        with tenant_session(self.ctx) as session:
            job = session.get(Job, self.job_id)
            return bool(job is not None and job.cancel_requested)

    # --- used by the runner -----------------------------------------------------------------------

    def fail_running_steps(self) -> None:
        """Steps still running when the job ends in failure are marked ``error``."""
        changed = False
        for step in self._steps:
            if step.status == "running":
                step.status = "error"
                step.seconds = self._elapsed(step.key)
                changed = True
        if changed:
            self._save()

    def steps(self) -> list[StepState]:
        return list(self._steps)

    # --- internals ------------------------------------------------------------------------------------

    def _finish(self, key: str, status: str, detail: str) -> None:
        step = self._step(key)
        step.status = status  # type: ignore[assignment]
        if detail:
            step.detail = detail
        step.seconds = self._elapsed(key)
        self._save()
        log.info("job_step", kind=self.kind, step=key, status=status, seconds=step.seconds, detail=detail)

    def _elapsed(self, key: str) -> float | None:
        started = self._started.get(key)
        return round(time.monotonic() - started, 2) if started is not None else None

    def _step(self, key: str) -> StepState:
        for step in self._steps:
            if step.key == key:
                return step
        step = StepState(key=key, label=key.replace("_", " ").capitalize(), hint="")
        self._steps.append(step)   # an undeclared step is shown rather than lost
        return step

    def _save(self) -> None:
        """Write steps, usage and the heartbeat to the job row."""
        with tenant_session(self.ctx) as session:
            job = session.get(Job, self.job_id)
            if job is None:
                return
            job.steps = [step.model_dump(mode="json") for step in self._steps]
            job.usage = self.usage.as_dict()
            job.heartbeat_at = utc_now()
