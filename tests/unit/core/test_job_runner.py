from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest

from content0.clock import utc_now
from content0.contracts.jobs import StepDef
from content0.db.models import Job
from content0.db.session import tenant_session
from content0.errors import AppError, NotFound
from content0.jobs import registry, runner
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

STEPS = [StepDef(key="one", label="One", hint="first"), StepDef(key="two", label="Two", hint="second")]


def install(monkeypatch: pytest.MonkeyPatch, handler, kind: str = "render_post") -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setitem(registry.HANDLERS, kind, handler)


def test_the_registry_names_a_handler_for_every_phase_1_and_phase_2_job_kind() -> None:
    assert registry.HANDLERS == {
        "brand_extract": "content0.brands.jobs:handle_brand_extract",
        "produce_post": "content0.agent.jobs:handle_produce_post",
        "refine_post": "content0.agent.jobs:handle_refine_post",
        "render_post": "content0.agent.jobs:handle_render_post",
        "weekly_batch": "content0.agent.planning.jobs:handle_weekly_batch",
        "property_refresh": "content0.properties.jobs:handle_property_refresh",
        "repurpose_item": "content0.properties.jobs:handle_repurpose_item",
        "gap_ideas": "content0.properties.jobs:handle_gap_ideas",
        "learn_notes": "content0.agent.learning.jobs:handle_learn_notes",
        "produce_animation": "content0.agent.animation:handle_produce_animation",
    }
    for kind in registry.HANDLERS:
        assert callable(registry.resolve(kind))
    with pytest.raises(KeyError):
        registry.resolve("publish_post")


def test_a_job_runs_inline_with_steps_result_and_usage(monkeypatch: pytest.MonkeyPatch, alpha: TenantContext) -> None:
    seen: dict = {}

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        seen["ctx"], seen["input"] = ctx, job_input
        report.declare(STEPS)
        report.start("one")
        report.note("one", "halfway")
        report.done("one", "did one")
        report.skip("two", "not needed")
        report.usage.llm_calls += 2
        return {"answer": 42}

    install(monkeypatch, handler)
    job_id = runner.submit(alpha, "render_post", {"post_id": "po_x"}, subject=("post", "po_x"))
    view = runner.get_job(alpha, job_id)
    assert view.status == "succeeded"
    assert view.result == {"answer": 42}
    assert [(s.key, s.status, s.detail) for s in view.steps] == [("one", "done", "did one"),
                                                                 ("two", "skipped", "not needed")]
    assert view.steps[0].seconds is not None
    assert view.usage.llm_calls == 2
    assert view.subject is not None and (view.subject.type, view.subject.id) == ("post", "po_x")
    assert view.started_at is not None and view.finished_at is not None
    assert seen["input"] == {"post_id": "po_x"}
    assert seen["ctx"] == TenantContext(tenant="alpha", actor=alpha.actor, role="admin", source="job")


def test_an_app_error_fails_the_job_with_its_code_message_and_hint(monkeypatch: pytest.MonkeyPatch,
                                                                  alpha: TenantContext) -> None:
    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        report.declare(STEPS)
        report.start("one")
        raise AppError("no_sources", "This brand has no usable source.", "Add one first.")

    install(monkeypatch, handler)
    view = runner.get_job(alpha, runner.submit(alpha, "render_post", {}))
    assert view.status == "failed"
    assert view.error is not None
    assert (view.error.code, view.error.message, view.error.hint) == (
        "no_sources", "This brand has no usable source.", "Add one first.")
    assert [s.status for s in view.steps] == ["error", "pending"]     # the running step is marked error


def test_any_other_exception_is_an_internal_error_that_leaks_nothing(monkeypatch: pytest.MonkeyPatch,
                                                                    alpha: TenantContext) -> None:
    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        raise RuntimeError("secret detail /etc/passwd")

    install(monkeypatch, handler)
    view = runner.get_job(alpha, runner.submit(alpha, "render_post", {}))
    assert view.status == "failed" and view.error is not None
    assert view.error.code == "internal_error"
    assert "secret detail" not in view.error.message


def test_a_handler_that_is_not_built_yet_fails_the_job_cleanly(monkeypatch: pytest.MonkeyPatch,
                                                              alpha: TenantContext) -> None:
    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        raise NotImplementedError("a later slice")

    install(monkeypatch, handler)
    view = runner.get_job(alpha, runner.submit(alpha, "render_post", {}))
    assert view.status == "failed" and view.error is not None and view.error.code == "internal_error"


def test_a_job_is_claimed_only_once(monkeypatch: pytest.MonkeyPatch, alpha: TenantContext) -> None:
    runs = []

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        runs.append(1)
        return {}

    install(monkeypatch, handler)
    job_id = runner.submit(alpha, "render_post", {})
    runner.run_job(job_id)
    runner.run_job(job_id)
    assert len(runs) == 1


def test_a_queued_job_is_cancelled_at_once(monkeypatch: pytest.MonkeyPatch, alpha: TenantContext) -> None:
    monkeypatch.setattr(runner, "dispatch", lambda job_id: None)       # leave it queued
    job_id = runner.submit(alpha, "render_post", {})
    assert runner.get_job(alpha, job_id).status == "queued"
    runner.request_cancel(alpha, job_id)
    assert runner.get_job(alpha, job_id).status == "cancelled"
    runner.run_job(job_id)                                               # a cancelled job never runs
    assert runner.get_job(alpha, job_id).status == "cancelled"


def test_a_running_job_stops_at_the_next_step_boundary(monkeypatch: pytest.MonkeyPatch, alpha: TenantContext) -> None:
    reached = []

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        report.declare(STEPS)
        report.start("one")
        runner.request_cancel(ctx, report.job_id)                       # someone presses Cancel mid-step
        assert report.cancelled() is True
        report.done("one")
        report.start("two")                                              # the boundary: raises JobCancelled
        reached.append("two")
        return {}

    install(monkeypatch, handler)
    view = runner.get_job(alpha, runner.submit(alpha, "render_post", {}))
    assert view.status == "cancelled"
    assert reached == []
    assert [s.status for s in view.steps] == ["done", "pending"]        # steps after it stay pending


def test_cancelling_an_unknown_job_is_not_found(alpha: TenantContext) -> None:
    with pytest.raises(NotFound):
        runner.request_cancel(alpha, "job_missing")
    with pytest.raises(NotFound):
        runner.get_job(alpha, "job_missing")


def test_thread_mode_runs_the_job_in_the_worker_pool(monkeypatch: pytest.MonkeyPatch, alpha: TenantContext,
                                                     settings) -> None:  # type: ignore[no-untyped-def]
    names = []

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        names.append(threading.current_thread().name)
        return {"ok": True}

    install(monkeypatch, handler)
    monkeypatch.setattr(settings, "job_mode", "thread")
    job_id = runner.submit(alpha, "render_post", {})
    deadline = time.time() + 10
    while runner.get_job(alpha, job_id).status not in ("succeeded", "failed") and time.time() < deadline:
        time.sleep(0.02)
    assert runner.get_job(alpha, job_id).status == "succeeded"
    assert names and names[0].startswith("content0-job")
    assert threading.current_thread().name not in names


def test_inline_mode_works_from_inside_a_running_event_loop(monkeypatch: pytest.MonkeyPatch,
                                                            alpha: TenantContext) -> None:
    import asyncio

    async def handler(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
        return {"ok": True}

    install(monkeypatch, handler)

    async def submit_from_async_code() -> str:
        return runner.submit(alpha, "render_post", {})

    assert runner.get_job(alpha, asyncio.run(submit_from_async_code())).status == "succeeded"


def _make_running(ctx: TenantContext, heartbeat_age: timedelta | None) -> str:
    with tenant_session(ctx) as session:
        job = Job(kind="produce_post", status="running", input={}, usage={},
                  steps=[{"key": "plan", "label": "Plan", "hint": "", "status": "running", "detail": ""}],
                  created_by_sub="dev", created_by_role="admin",
                  heartbeat_at=None if heartbeat_age is None else utc_now() - heartbeat_age)
        session.add(job)
        session.flush()
        return job.id


def test_jobs_without_a_heartbeat_for_ten_minutes_are_failed(alpha: TenantContext, beta: TenantContext, deps) -> None:  # type: ignore[no-untyped-def]
    stale = _make_running(alpha, timedelta(minutes=11))
    never = _make_running(beta, None)
    fresh = _make_running(alpha, timedelta(minutes=2))
    assert runner.fail_stale_jobs() == 2
    assert runner.get_job(alpha, stale).status == "failed"
    assert runner.get_job(alpha, stale).steps[0].status == "error"
    assert runner.get_job(beta, never).status == "failed"
    assert runner.get_job(alpha, fresh).status == "running"


def test_jobs_left_running_by_a_previous_process_are_failed_at_start(monkeypatch: pytest.MonkeyPatch,
                                                                     alpha: TenantContext) -> None:
    dispatched = []
    monkeypatch.setattr(runner, "dispatch", dispatched.append)
    queued = runner.submit(alpha, "render_post", {})
    dispatched.clear()
    running = _make_running(alpha, timedelta(seconds=5))
    assert runner.recover_after_restart() == 1
    view = runner.get_job(alpha, running)
    assert view.status == "failed" and view.error is not None
    assert view.error.message == "The server restarted during this run. Start it again."
    assert dispatched == [queued]                                         # queued jobs are dispatched again


def test_preview_files_older_than_a_day_are_swept(alpha: TenantContext, deps) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import update

    from content0.db.models import AssetFile
    from content0.storage.files import FileNotFound

    old = deps.files.put(alpha, kind="preview", data=b"old", ext="png", mime="image/png")
    new = deps.files.put(alpha, kind="preview", data=b"new", ext="png", mime="image/png")
    keep = deps.files.put(alpha, kind="render_png", data=b"keep", ext="png", mime="image/png")
    with tenant_session(alpha) as session:
        session.execute(update(AssetFile).where(AssetFile.id.in_([old.id, keep.id]))
                        .values(created_at=utc_now() - timedelta(hours=25)))
    assert runner.sweep_previews() == 1
    with pytest.raises(FileNotFound):
        deps.files.read(alpha, old.id)
    assert deps.files.read(alpha, new.id) == b"new"
    assert deps.files.read(alpha, keep.id) == b"keep"
