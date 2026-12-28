"""Fixtures of the properties slice: the fake LLM (gateway "configured"), the stand-in internet, a ready brand
with content pillars, and helpers that drive the API as a tenant (jobs run inline in tests)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.design.defaults import default_profile
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.unit.brands.helpers import FakeWeb
from tests.unit.posts.helpers import install_deps, make_brand

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "properties"
PILLARS = [{"name": "Delivery", "share": 0.5}, {"name": "Culture", "share": 0.3}, {"name": "Product"}]
BLOG = "https://northwind.example/blog"
FEED = "https://northwind.example/feed.xml"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def set_pillars(ctx: TenantContext, brand_id: str, pillars: list[dict[str, Any]] | None = None) -> None:
    """Give the brand's current profile these content pillars."""
    with tenant_session(ctx) as session:
        brand = session.get(models.Brand, brand_id)
        version = session.get(models.BrandVersion, brand.current_version_id)
        profile = default_profile(brand.name).model_dump(mode="json")
        profile["pillars"] = pillars if pillars is not None else PILLARS
        version.profile = profile


@dataclass
class Desk:
    """One tenant's view of the properties API."""

    ctx: TenantContext
    client: TestClient
    llm: FakeLLM
    web: FakeWeb
    brand_id: str

    def call(self, method: str, path: str, *, expect: int = 200, **kwargs: Any) -> Any:
        response = self.client.request(method, path, **kwargs)
        assert response.status_code == expect, f"{method} {path}: {response.status_code} {response.text[:500]}"
        return response.json()

    def add(self, kind: str = "blog", url: str = BLOG, *, expect: int = 201, **extra: Any) -> dict[str, Any]:
        body = {"brand_id": self.brand_id, "kind": kind, "url": url, **extra}
        return self.call("POST", "/api/properties", json=body, expect=expect)["data" if expect < 300 else "error"]

    def job(self, job_id: str) -> dict[str, Any]:
        return self.call("GET", f"/api/jobs/{job_id}")["data"]

    def prop(self, property_id: str) -> dict[str, Any]:
        return self.call("GET", f"/api/properties/{property_id}")["data"]

    def items(self, property_id: str, **params: Any) -> dict[str, Any]:
        return self.call("GET", f"/api/properties/{property_id}/items", params=params)["data"]

    def feed(self, body: bytes | None = None, url: str = FEED) -> None:
        self.web.pages[url] = (200, {"content-type": "application/rss+xml"},
                               body if body is not None else fixture_bytes("feed.xml"))


@pytest.fixture
def wiring() -> Deps:
    return install_deps()


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    return FakeWeb().install(monkeypatch)


@pytest.fixture
def desk_for(wiring: Deps, web: FakeWeb,
             client_as: Callable[[TenantContext], TestClient]) -> Callable[[TenantContext], Desk]:
    made: dict[str, Desk] = {}

    def _for(ctx: TenantContext) -> Desk:
        if ctx.tenant not in made:
            brand_id = make_brand(ctx, wiring, name=f"Northwind {ctx.tenant}")
            set_pillars(ctx, brand_id)
            made[ctx.tenant] = Desk(ctx=ctx, client=client_as(ctx), llm=wiring.llm, web=web,  # type: ignore[arg-type]
                                    brand_id=brand_id)
        desk = made[ctx.tenant]
        client_as(ctx)                                   # switch the shared app to this tenant
        return desk

    return _for


@pytest.fixture
def desk(desk_for: Callable[[TenantContext], Desk], alpha: TenantContext) -> Desk:
    return desk_for(alpha)
