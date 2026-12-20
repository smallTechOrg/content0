from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from content0.contracts.jobs import StepDef
from content0.errors import AppError
from content0.jobs import registry, runner
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext


async def two_steps(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
    report.declare([StepDef(key="gather", label="Gather", hint="Reading the sources"),
                    StepDef(key="validate", label="Validate", hint="Checking the result")])
    report.start("gather")
    report.done("gather", "2 sources")
    report.start("validate")
    report.done("validate")
    return {"proposal_id": "bp_1"}


def test_a_finished_job_is_polled_in_the_job_view_shape(monkeypatch: pytest.MonkeyPatch, client: TestClient,
                                                       ctx: TenantContext) -> None:
    monkeypatch.setitem(registry.HANDLERS, "brand_extract", two_steps)
    job_id = runner.submit(ctx, "brand_extract", {"brand_id": "br_1", "source_ids": None}, subject=("brand", "br_1"))
    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["id"], data["kind"], data["status"]) == (job_id, "brand_extract", "succeeded")
    assert data["result"] == {"proposal_id": "bp_1"}
    assert data["subject"] == {"type": "brand", "id": "br_1"}
    assert data["usage"] == {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    assert [(s["key"], s["label"], s["hint"], s["status"], s["detail"]) for s in data["steps"]] == [
        ("gather", "Gather", "Reading the sources", "done", "2 sources"),
        ("validate", "Validate", "Checking the result", "done", ""),
    ]
    assert all(isinstance(s["seconds"], float | int) for s in data["steps"])
    assert "error" not in data
    for key in ("created_at", "started_at", "finished_at"):
        assert data[key].endswith("Z")


def test_a_failed_job_carries_code_message_and_hint(monkeypatch: pytest.MonkeyPatch, client: TestClient,
                                                   ctx: TenantContext) -> None:
    async def failing(context: TenantContext, job_input: dict, report: StepReporter) -> dict:
        raise AppError("llm_not_configured", "The LLM gateway is not configured.",
                       "Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env")

    monkeypatch.setitem(registry.HANDLERS, "produce_post", failing)
    job_id = runner.submit(ctx, "produce_post", {"post_ids": ["po_1"]})
    data = client.get(f"/api/jobs/{job_id}").json()["data"]
    assert data["status"] == "failed"
    assert data["error"] == {
        "code": "llm_not_configured", "message": "The LLM gateway is not configured.",
        "hint": "Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env",
    }
    assert "result" not in data


def test_cancelling_a_queued_job_answers_the_cancelled_job(monkeypatch: pytest.MonkeyPatch, client: TestClient,
                                                          ctx: TenantContext) -> None:
    monkeypatch.setattr(runner, "dispatch", lambda job_id: None)
    job_id = runner.submit(ctx, "render_post", {"post_id": "po_1", "asset_id": None})
    assert client.get(f"/api/jobs/{job_id}").json()["data"]["status"] == "queued"
    response = client.post(f"/api/jobs/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "cancelled"
    assert client.post(f"/api/jobs/{job_id}/cancel").json()["data"]["status"] == "cancelled"   # idempotent


def test_an_unknown_job_is_404(client: TestClient) -> None:
    for response in (client.get("/api/jobs/job_nope"), client.post("/api/jobs/job_nope/cancel")):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_another_tenants_job_is_404_never_403_and_never_data(
        monkeypatch: pytest.MonkeyPatch, client_as: Callable[[TenantContext], TestClient], alpha: TenantContext,
        beta: TenantContext) -> None:
    monkeypatch.setattr(runner, "dispatch", lambda job_id: None)
    job_id = runner.submit(alpha, "render_post", {"post_id": "po_alpha"})
    assert client_as(alpha).get(f"/api/jobs/{job_id}").status_code == 200
    for response in (client_as(beta).get(f"/api/jobs/{job_id}"), client_as(beta).post(f"/api/jobs/{job_id}/cancel")):
        assert response.status_code == 404
        assert "po_alpha" not in response.text
    assert runner.get_job(alpha, job_id).status == "queued"            # beta's cancel changed nothing
