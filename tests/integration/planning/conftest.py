"""Shared set-up of the planning tests: a fixed "now", the wiring with the fake LLM scripted for ``candidates``,
and a ``produce_post`` stand-in that records the requests production would get and saves revision 1 (or fails
the posts it is told to)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient

from content0.agent import jobs as agent_jobs
from content0.calendar import common
from content0.contracts.production import PostRequest
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.jobs import registry
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_planning import candidates_reply
from tests.fixtures.planning.brand import PlanningFixture, build_planning_brand
from tests.unit.posts.helpers import install_deps

# Wednesday 2027-03-17, 12:00 UTC: the coming week is Monday 22 to Sunday 28 March 2027.
NOW = dt.datetime(2027, 3, 17, 12, 0, tzinfo=dt.UTC)
TODAY = NOW.date()
WEEK = dt.date(2027, 3, 22)


@dataclass
class Production:
    """What the stand-in ``produce_post`` handler saw. Posts whose topic contains a text of ``fail`` fail."""

    requests: list[PostRequest] = field(default_factory=list)
    jobs: list[list[str]] = field(default_factory=list)
    fail: list[str] = field(default_factory=list)

    def request_for(self, post_id: str) -> PostRequest:
        return next(request for request in self.requests if request.post_id == post_id)


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> dt.datetime:
    monkeypatch.setattr(common, "utc_now", lambda: NOW)
    return NOW


@pytest.fixture
def wiring(now: dt.datetime) -> Deps:
    wiring = install_deps()
    wiring.llm.replies["candidates"] = candidates_reply()  # type: ignore[attr-defined]
    return wiring


@pytest.fixture
def fake(wiring: Deps) -> FakeLLM:
    return wiring.llm  # type: ignore[return-value]


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> Production:
    seen = Production()

    async def handler(ctx: TenantContext, job_input: dict, report: Any) -> dict:
        post_ids = [str(post_id) for post_id in job_input.get("post_ids", [])]
        requests = await anyio.to_thread.run_sync(agent_jobs._requests, ctx, post_ids)
        seen.requests.extend(requests)
        seen.jobs.append(post_ids)
        failed = []
        with tenant_session(ctx) as session:
            for request in requests:
                post = session.get(models.Post, request.post_id)
                if any(text in request.topic for text in seen.fail):
                    failed.append({"post_id": post.id, "code": "plan_failed",
                                   "message": "The post could not be planned."})
                else:
                    post.revision = 1
                post.job_id = None
        return {"post_ids": post_ids, "failed": failed}

    monkeypatch.setitem(registry.HANDLERS, "produce_post", handler)
    return seen


@pytest.fixture
def planner(alpha: TenantContext, wiring: Deps) -> PlanningFixture:
    """The 40/12/3 fixture brand in tenant ``alpha``."""
    return build_planning_brand(alpha, wiring, TODAY)


def data(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()["data"]


def error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    found = response.json()["error"]
    assert found["code"] == code, found
    return found


def propose(client: TestClient, brand_id: str, week: dt.date | None = None) -> dict[str, Any]:
    """Propose the week and return the batch as the API shows it."""
    body: dict[str, Any] = {"brand_id": brand_id}
    if week is not None:
        body["week_start"] = week.isoformat()
    started = data(client.post("/api/weekly-batches", json=body), 202)
    job = data(client.get(f"/api/jobs/{started['job_id']}"))
    assert job["status"] == "succeeded", job
    return data(client.get(f"/api/weekly-batches/{started['batch_id']}"))


def curate(client: TestClient, batch: dict[str, Any], item: dict[str, Any], **body: Any) -> dict[str, Any]:
    return data(client.post(f"/api/weekly-batches/{batch['id']}/items/{item['id']}/curate", json=body))


ClientAs = Callable[[TenantContext], TestClient]
