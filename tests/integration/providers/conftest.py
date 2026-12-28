"""Zer0 turned on against the fake issuer, with the fake Figma and Drive APIs behind the providers' HTTP seam."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from content0.brands import sources
from content0.config import reset_settings
from content0.deps import Deps, build_deps, get_deps, reset_deps
from content0.tenancy.context import Actor, TenantContext
from tests.fakes.fake_figma import FakeFigma, install_apis
from tests.fakes.fake_google import FakeGoogle
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_zer0 import TENANT, FakeZer0, set_zer0_env, sub_for

OTHER_TENANT = "beta-co"


@pytest.fixture
def zer0(monkeypatch: pytest.MonkeyPatch) -> FakeZer0:
    """Zer0 configured (not developer mode); the wiring rebuilt with Zer0's providers and the fake LLM."""
    fake = FakeZer0()
    fake.install(monkeypatch)
    set_zer0_env(monkeypatch)
    reset_settings()
    wiring = build_deps()
    wiring.settings = wiring.settings.model_copy(update={
        "llm_base_url": "http://llm.invalid/v1", "llm_api_key": SecretStr("test-key"), "llm_model": "test-model"})
    wiring.llm = FakeLLM()
    reset_deps(wiring)
    return fake


@pytest.fixture
def figma(monkeypatch: pytest.MonkeyPatch, google: FakeGoogle) -> FakeFigma:
    fake = FakeFigma()
    install_apis(monkeypatch, fake, google)
    return fake


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    install_apis(monkeypatch, fake)
    return fake


@pytest.fixture
def wiring(zer0: FakeZer0) -> Deps:
    return get_deps()


@pytest.fixture
def llm(wiring: Deps) -> FakeLLM:
    return wiring.llm  # type: ignore[return-value]


@pytest.fixture
def person(zer0: FakeZer0) -> Callable[..., TenantContext]:
    """``person("priya@smalltech.in")`` -> the context of a person Zer0 knows (a mailbox subject works for them)."""

    def make(email: str = "priya@smalltech.in", tenant: str = TENANT, role: str = "editor") -> TenantContext:
        sub = sub_for(email)
        zer0.people[email] = {"sub": sub, "email": email, "tenant": tenant, "roles": [role]}
        return TenantContext(tenant=tenant, actor=Actor(sub=sub, email=email, name=email.split("@")[0].title()),
                             role=role, source="web")  # type: ignore[arg-type]

    return make


@pytest.fixture
def api(zer0: FakeZer0, client_as: Callable[[TenantContext], TestClient]) -> Callable[[TenantContext], TestClient]:
    """``api(ctx)`` -> a client acting as that person (Zer0 is configured before the app is built)."""
    return client_as


def new_brand(client: TestClient, name: str = "Smalltech") -> str:
    response = client.post("/api/brands", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def add_source(client: TestClient, brand: str, kind: str, url: str) -> dict[str, Any]:
    response = client.post(f"/api/brands/{brand}/sources", json={"kind": kind, "url": url})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def ingest(ctx: TenantContext, brand: str) -> dict[str, Any]:
    """Fetch every pending source of the brand (what an extraction's gather step does); views by id."""
    views = asyncio.run(sources.ingest_pending(ctx, brand, get_deps().providers))
    return {view.id: view for view in views}
