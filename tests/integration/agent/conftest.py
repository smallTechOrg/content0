"""Fixtures of the agent slice: the wiring with the fake LLM and the fake renderer, a ready brand with a
small knowledge base, and helpers that drive the pipeline through the API (jobs run inline in tests)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.brands.knowledge import replace_chunks
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps, reset_deps
from content0.design.defaults import default_profile
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_renderer import FakeRenderer, install_fake_video_export
from tests.fakes.replies_production import install
from tests.support.design_fixtures import FAMILY, design_dict
from tests.unit.posts.helpers import design_for_posts, install_deps, make_brand

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "render"
# the rules the fake renderer's measured page can answer
FAKE_RULES = ("canvas_size", "max_words", "question_marks", "numbers_match", "headline", "text_fits",
              "visual_allowed", "motion")
KNOWLEDGE = ("Our 2026 delivery survey of 1,200 product teams found that 42% of teams ship faster once they "
             "cut the weekly status meeting. Teams that kept it reported no change.")
TOPIC = "42% of teams ship faster with fewer meetings"


def fake_design(**copy_rules: Any) -> dict[str, Any]:
    data = design_for_posts(**{"max_words": 35, "forbid_question_marks": True, **copy_rules})
    data["preflight"] = [{"rule": rule, "severity": "fail", "params": {}} for rule in FAKE_RULES]
    data["process"] = {"design_options": 2, "ask_mode": False, "design_note": True}
    return data


def add_knowledge(ctx: TenantContext, brand_id: str, text: str = KNOWLEDGE, title: str = "Delivery survey") -> str:
    with tenant_session(ctx) as session:
        source = models.BrandSource(brand_id=brand_id, kind="paste", title=title, status="ready", text=text)
        session.add(source)
        session.flush()
        replace_chunks(session, source)
        return source.id


@dataclass
class Studio:
    """Everything a test of the pipeline needs, for one tenant."""

    ctx: TenantContext
    deps: Deps
    llm: FakeLLM
    renderer: FakeRenderer
    client: TestClient
    brand_id: str

    def create(self, *, expect: int = 202, **body: Any) -> dict[str, Any]:
        payload = {"brand_id": self.brand_id, "topic": TOPIC, "channels": ["linkedin", "x"], "format": "image",
                   **body}
        response = self.client.post("/api/posts", json=payload)
        assert response.status_code == expect, response.text
        return response.json()["data"] if expect == 202 else response.json()

    def job(self, job_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def detail(self, post_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/posts/{post_id}")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def produce(self, **body: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        """Create a post and return (its detail, the finished job)."""
        created = self.create(**body)
        return self.detail(created["post_id"]), self.job(created["job_id"])

    def post(self, path: str, body: dict[str, Any] | None = None, *, expect: int = 202) -> dict[str, Any]:
        response = self.client.post(path, json=body or {})
        assert response.status_code == expect, response.text
        return response.json()["data"]

    def row(self, post_id: str) -> models.Post:
        with tenant_session(self.ctx) as session:
            return session.get(models.Post, post_id)


@pytest.fixture
def wiring(monkeypatch: pytest.MonkeyPatch) -> Deps:
    """Fake LLM with the happy path scripted, fake renderer, fake ffmpeg, gateway "configured"."""
    deps = install_deps()
    deps.engine = FakeRenderer()  # type: ignore[assignment]
    reset_deps(deps)
    install(deps.llm)  # type: ignore[arg-type]
    install_fake_video_export(monkeypatch)
    return deps


@pytest.fixture
def studio(wiring: Deps, alpha: TenantContext, client_as: Callable[[TenantContext], TestClient]) -> Studio:
    brand_id = make_brand(alpha, wiring, design=fake_design())
    add_knowledge(alpha, brand_id)
    return Studio(ctx=alpha, deps=wiring, llm=wiring.llm, renderer=wiring.engine,  # type: ignore[arg-type]
                  client=client_as(alpha), brand_id=brand_id)


def variable_font_bytes() -> bytes:
    for family in bundled_catalog():
        for file in family.files:
            if file.style == "normal" and file.weight_min <= 400 and file.weight_max >= 700:
                return family.path(file).read_bytes()
    raise AssertionError("no bundled variable font")


def make_real_brand(ctx: TenantContext, deps: Deps, *, name: str = "Example Co", design: dict[str, Any] | None = None,
                    profile: dict[str, Any] | None = None) -> str:
    """A brand as rows whose font and logos are real files, so the real renderer can draw it."""
    with tenant_session(ctx) as session:
        brand = models.Brand(name=name, status="active")
        session.add(brand)
        session.flush()
        brand_id = brand.id
    font = deps.files.put(ctx, kind="font", data=variable_font_bytes(), ext="ttf", mime="font/ttf", brand_id=brand_id)
    logos = {ground: deps.files.put(ctx, kind="logo", data=(FIXTURES / f"logo_{ground}.svg").read_bytes(), ext="svg",
                                    mime="image/svg+xml", brand_id=brand_id, meta={"width": 400, "height": 100})
             for ground in ("light", "dark")}
    with tenant_session(ctx) as session:
        version = models.BrandVersion(brand_id=brand_id, number=1,
                                      profile=profile or default_profile(name).model_dump(mode="json"),
                                      design_system=design or design_dict(), created_by=ctx.actor.sub)
        session.add(version)
        session.flush()
        session.get(models.Brand, brand_id).current_version_id = version.id
        session.add(models.BrandFont(brand_id=brand_id, family=FAMILY, style="normal", weight_min=100,
                                     weight_max=900, source="upload", file_id=font.id))
        for ground, stored in logos.items():
            session.add(models.BrandLogo(brand_id=brand_id, ground=ground, file_id=stored.id, format="svg",
                                         width=400, height=100))
    return brand_id
