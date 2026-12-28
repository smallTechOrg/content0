"""``CONTENT0_JOB_MODE=cloud_tasks``: a job becomes one named HTTP task to ``/internal/jobs/<id>/run``; that route
and ``/internal/tick`` need the internal token and run the work inside the request (fake queue, no network)."""

from __future__ import annotations

import base64
import datetime as dt
import time
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from content0.auth import google_caller
from content0.auth.zer0 import Zer0Client
from content0.clock import utc_now
from content0.config import Settings, check_startup, get_settings, reset_settings
from content0.contracts.jobs import StepDef
from content0.db.models import Job
from content0.db.session import tenant_session
from content0.errors import ConfigError
from content0.jobs import cloud_tasks, registry, runner, schedule
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext
from tests.fakes.fake_zer0 import jwk, rsa_key, sign_jwt
from tests.integration.runtime.fakes import FakeTasks

QUEUE = "projects/ai-agent-boilerplate0/locations/us-central1/queues/content0-staging-jobs"
TOKEN = "internal-token-for-tests"
PUBLIC = "https://content0-staging.example.test"
RUNS: list[str] = []


async def one_step(ctx: TenantContext, job_input: dict, report: StepReporter) -> dict:
    report.declare([StepDef(key="work", label="Work", hint="Working")])
    report.start("work")
    RUNS.append(ctx.tenant)
    report.done("work")
    return {"ok": True}


@pytest.fixture
def tasks(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeTasks]:
    for key, value in {"CONTENT0_JOB_MODE": "cloud_tasks", "CONTENT0_CLOUD_TASKS_QUEUE": QUEUE,
                       "CONTENT0_INTERNAL_TOKEN": TOKEN, "CONTENT0_PUBLIC_URL": PUBLIC}.items():
        monkeypatch.setenv(key, value)
    reset_settings()
    monkeypatch.setitem(registry.HANDLERS, "brand_extract", one_step)
    RUNS.clear()
    fake = FakeTasks()
    cloud_tasks.set_client(fake)
    try:
        yield fake
    finally:
        cloud_tasks.set_client(None)


def status(ctx: TenantContext, job_id: str) -> tuple[str, dict | None]:
    with tenant_session(ctx) as session:
        job = session.get(Job, job_id)
        assert job is not None
        return job.status, job.error


def auth(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_submit_creates_one_named_task_that_posts_to_the_run_route(tasks: FakeTasks, alpha: TenantContext) -> None:
    job_id = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
    assert status(alpha, job_id) == ("queued", None)
    assert RUNS == []
    [(queue, task)] = tasks.tasks
    assert queue == QUEUE
    assert task["name"] == f"{QUEUE}/tasks/{job_id}"
    assert task["dispatchDeadline"] == "1800s"
    request = task["httpRequest"]
    assert (request["httpMethod"], request["url"]) == ("POST", f"{PUBLIC}/internal/jobs/{job_id}/run")
    assert request["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert base64.b64decode(request["body"]) == b"{}"
    runner.dispatch(job_id)                     # dispatching again: the task exists, nothing new
    assert len(tasks.tasks) == 1


def test_the_run_route_runs_the_job_once(tasks: FakeTasks, client: TestClient, alpha: TenantContext) -> None:
    job_id = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
    first = client.post(f"/internal/jobs/{job_id}/run", headers=auth())
    assert first.status_code == 200
    assert status(alpha, job_id) == ("succeeded", None)
    again = client.post(f"/internal/jobs/{job_id}/run", headers=auth())   # a Cloud Tasks retry
    assert again.status_code == 200
    assert RUNS == ["alpha"]


def test_internal_routes_refuse_a_missing_or_wrong_token(tasks: FakeTasks, client: TestClient,
                                                         alpha: TenantContext) -> None:
    job_id = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
    for headers in ({}, auth("wrong"), {"Authorization": TOKEN}, {"Authorization": f"Basic {TOKEN}"}):
        for path in (f"/internal/jobs/{job_id}/run", "/internal/tick"):
            response = client.post(path, headers=headers)
            assert response.status_code == 401, (path, headers)
            assert response.json()["error"]["code"] == "unauthenticated"
    assert status(alpha, job_id)[0] == "queued" and RUNS == []


def test_without_a_configured_token_the_internal_routes_do_not_exist(client: TestClient) -> None:
    assert get_settings().internal_token is None
    for path in ("/internal/jobs/j_1/run", "/internal/tick"):
        assert client.post(path, headers=auth()).status_code == 404
    assert client.get("/internal/tick").status_code in (404, 405)   # never the web app
    assert "text/html" not in client.get("/internal/tick").headers.get("content-type", "")


SCHEDULER = "content0-tasks@example.iam.gserviceaccount.com"


def google_token(key: object, **change: object) -> str:
    now = int(time.time())
    return sign_jwt({"iss": google_caller.GOOGLE, "aud": PUBLIC, "email": SCHEDULER, "email_verified": True, "sub": "1",
                     "iat": now, "exp": now + 3600, **change}, key, kid="g1")   # type: ignore[arg-type]


def test_the_tick_takes_googles_token_of_the_scheduler_account_only(
        tasks: FakeTasks, client: TestClient, alpha: TenantContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """A238: Cloud Scheduler signs in with a Google-signed token; nothing else about /internal opens with it."""
    monkeypatch.setattr(schedule, "tick", lambda: schedule.TickResult())
    fetched: list[str] = []

    def google(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={"issuer": google_caller.GOOGLE,
                                             "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs"})
        return httpx.Response(200, json={"keys": [jwk("g1", key)]})

    key, other = rsa_key(1), rsa_key(2)
    google_caller.set_client(Zer0Client(google_caller.GOOGLE,
                                        http_factory=lambda: httpx.Client(transport=httpx.MockTransport(google))))
    try:
        good = auth(google_token(key))
        assert client.post("/internal/tick", headers=good).status_code == 401      # no account is configured
        monkeypatch.setenv("CONTENT0_TICK_SERVICE_ACCOUNT", SCHEDULER)
        reset_settings()
        for change in ({"aud": "https://other.example"}, {"email": "someone@example.com"}, {"email_verified": False},
                       {"iss": "https://zer0.example"}, {"iat": 1, "exp": 2}):
            assert client.post("/internal/tick", headers=auth(google_token(key, **change))).status_code == 401, change
        assert fetched == []                                                       # refused before any key is fetched
        assert client.post("/internal/tick", headers=auth(google_token(other))).status_code == 401   # not Google's key
        assert client.post("/internal/tick", headers=good).status_code == 200
        job_id = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
        assert client.post(f"/internal/jobs/{job_id}/run", headers=good).status_code == 401
        assert RUNS == []
    finally:
        google_caller.set_client(None)


def test_the_tick_fails_stale_runs_requeues_stuck_jobs_and_runs_the_schedule(
        tasks: FakeTasks, client: TestClient, alpha: TenantContext, monkeypatch: pytest.MonkeyPatch) -> None:
    ticks: list[int] = []
    monkeypatch.setattr(schedule, "tick", lambda: ticks.append(1) or schedule.TickResult())
    old = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
    ancient = runner.submit(alpha, "brand_extract", {"brand_id": "br_2"})
    stale = runner.submit(alpha, "brand_extract", {"brand_id": "br_3"})
    now = utc_now()
    with tenant_session(alpha) as session:
        session.get(Job, old).created_at = now - dt.timedelta(minutes=15)            # type: ignore[union-attr]
        session.get(Job, ancient).created_at = now - dt.timedelta(hours=3)           # type: ignore[union-attr]
        running = session.get(Job, stale)
        assert running is not None
        running.status, running.heartbeat_at = "running", now - dt.timedelta(minutes=30)
    tasks.tasks.clear()                         # as if the first task had been lost
    response = client.post("/internal/tick", headers=auth())
    assert response.status_code == 200
    body = response.json()
    assert (body["stale_failed"], body["requeued"], body["never_started"]) == (1, 1, 1)
    assert ticks == [1]
    assert [task["name"].rsplit("/", 1)[1] for _, task in tasks.tasks] == [old]
    assert status(alpha, ancient) == ("failed", {"code": "job_interrupted",
                                                 "message": runner.NEVER_STARTED_MESSAGE})
    assert status(alpha, stale)[0] == "failed"


def test_a_job_whose_task_cannot_be_created_fails_at_once(tasks: FakeTasks, alpha: TenantContext) -> None:
    tasks.fail = httpx.ConnectError("no route")
    job_id = runner.submit(alpha, "brand_extract", {"brand_id": "br_1"})
    assert status(alpha, job_id) == ("failed", {"code": "job_dispatch_failed",
                                                "message": runner.DISPATCH_FAILED_MESSAGE})


def test_the_rest_client_posts_the_task_and_reads_409_as_exists() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(409 if len(seen) > 1 else 200, json={})

    client = cloud_tasks.CloudTasksRest(token=lambda: "tok",
                                        client=httpx.Client(transport=httpx.MockTransport(handler)))
    task = {"name": f"{QUEUE}/tasks/j_1"}
    client.create_task(QUEUE, task)
    with pytest.raises(cloud_tasks.TaskExists):
        client.create_task(QUEUE, task)
    assert str(seen[0].url) == f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks"
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert seen[0].read() == b'{"task":{"name":"' + QUEUE.encode() + b'/tasks/j_1"}}'


# --- start-up rules ---------------------------------------------------------------------------------------------

def make(**values: object) -> Settings:
    return Settings(**values)  # type: ignore[arg-type]


PRODUCTION = dict(env="production", zer0_issuer="https://zer0.example.test", zer0_client_secret="s", secret_key="k",
                  database_url="postgresql+psycopg://u:p@127.0.0.1:5432/content0_production",
                  public_url="https://content0.example.test", cookie_secure=True, job_mode="cloud_tasks",
                  cloud_tasks_queue=QUEUE, internal_token=TOKEN, files_backend="gcs",
                  files_bucket="content0-production-files")


def test_a_complete_production_runtime_passes_the_start_up_rules() -> None:
    check_startup(make(**PRODUCTION))


@pytest.mark.parametrize(("change", "named"), [
    ({"files_bucket": None}, "CONTENT0_FILES_BUCKET"),
    ({"cloud_tasks_queue": None}, "CONTENT0_CLOUD_TASKS_QUEUE"),
    ({"internal_token": None}, "CONTENT0_INTERNAL_TOKEN"),
    ({"public_url": "http://content0.example.test"}, "CONTENT0_PUBLIC_URL"),
    ({"database_url": "sqlite:////tmp/x.sqlite3"}, "CONTENT0_DATABASE_URL"),
    ({"job_mode": "inline"}, "CONTENT0_JOB_MODE"),
    ({"cookie_secure": False}, "CONTENT0_COOKIE_SECURE"),
])
def test_production_refuses_an_incomplete_runtime(change: dict, named: str) -> None:
    with pytest.raises(ConfigError, match=named) as error:
        check_startup(make(**{**PRODUCTION, **change}))
    assert TOKEN not in str(error.value) and "u:p@" not in str(error.value)
