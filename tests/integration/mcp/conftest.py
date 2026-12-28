"""Fixtures of the MCP tests: Zer0 configured against the local fake issuer, two bearer tokens, a public URL, the
fake LLM, and job handlers that record instead of running a pipeline (jobs run inline)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.config import reset_settings
from content0.jobs import registry
from content0.tenancy.context import TenantContext
from tests.fakes.fake_zer0 import FakeZer0, set_zer0_env
from tests.integration.mcp.support import OTHER_TOKEN, PUBLIC, TOKEN, Mcp, admin_of
from tests.unit.posts.helpers import install_deps, record_jobs


@pytest.fixture
def mcp(monkeypatch: pytest.MonkeyPatch) -> Iterator[Mcp]:
    set_zer0_env(monkeypatch)
    monkeypatch.setenv("CONTENT0_MCP_TOKEN", f"{TOKEN}, {OTHER_TOKEN}")
    monkeypatch.setenv("CONTENT0_PUBLIC_URL", PUBLIC)
    reset_settings()
    fake = FakeZer0()
    fake.install(monkeypatch)
    wiring = install_deps()
    jobs = record_jobs(monkeypatch)

    async def weekly(ctx: TenantContext, job_input: dict, report: Any) -> dict:
        jobs.calls.append(("weekly_batch", ctx.tenant, job_input))
        return {}

    monkeypatch.setitem(registry.HANDLERS, "weekly_batch", weekly)
    from content0.api.app import create_app

    with TestClient(create_app()) as client:
        yield Mcp(client=client, zer0=fake, wiring=wiring, jobs=jobs)


@pytest.fixture
def smalltech() -> TenantContext:
    return admin_of("smalltech")


@pytest.fixture
def beta_co() -> TenantContext:
    return admin_of("beta-co")
