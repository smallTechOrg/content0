"""Start with defaults (P2-J): a brand created and saved from the starter design system, with no source, no
font upload and no logo, produces an image post on the real renderer and the real preflight; the brand name
stands in for the logo as a wordmark and the missing logo is a warning, never a failure."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.deps import Deps
from content0.design.defaults import default_profile, starter_family
from content0.tenancy.context import TenantContext
from tests.fakes.replies_production import install
from tests.integration.agent.conftest import Studio, add_knowledge
from tests.unit.posts.helpers import install_deps

pytestmark = pytest.mark.browser

NAME = "Northwind Studio"


@pytest.fixture
def started(alpha: TenantContext, client_as: Callable[[TenantContext], TestClient]) -> Studio:
    deps: Deps = install_deps()
    install(deps.llm)  # type: ignore[arg-type]
    client = client_as(alpha)
    created = client.post("/api/brands", json={"name": NAME})
    assert created.status_code == 201, created.text
    brand_id = created.json()["data"]["id"]
    return Studio(ctx=alpha, deps=deps, llm=deps.llm, renderer=None, client=client,  # type: ignore[arg-type]
                  brand_id=brand_id)


def start_with_defaults(studio: Studio) -> dict[str, Any]:
    """What the "Start with defaults" button does: fetch the starter, save it as version 1."""
    starter = studio.client.get("/api/design-system/starter")
    assert starter.status_code == 200, starter.text
    body = {"profile": default_profile(NAME).model_dump(mode="json"),
            "design_system": starter.json()["data"]["design_system"]}
    saved = studio.client.post(f"/api/brands/{studio.brand_id}/versions", json=body)
    assert saved.status_code == 201, saved.text
    return saved.json()["data"]


def test_start_with_defaults_saves_a_ready_brand_whose_image_post_passes_preflight_with_the_wordmark(
        started: Studio) -> None:
    detail = start_with_defaults(started)
    assert detail["version"] == 1 and detail["status"] == "active"
    readiness = detail["readiness"]
    assert readiness["ready"] is True and readiness["fonts_missing"] == []
    assert readiness["logos_missing"] == ["light", "dark"]
    assert {issue["severity"] for issue in readiness["issues"]} == {"warning"}
    assert {font["family"] for font in detail["fonts"]} == {starter_family()}     # attached on save
    assert set(detail["provenance"]) and {entry["status"] for entry in detail["provenance"].values()} == {"default"}

    add_knowledge(started.ctx, started.brand_id)
    post, job = started.produce(channels=["linkedin"])
    assert job["status"] == "succeeded", job
    asset = post["assets"][0]
    results = [result for rendition in asset["renditions"] for slide in rendition["slides"]
               for result in slide["preflight"]["results"]]
    assert asset["status"] == "ready" and asset["mode"] == "light", \
        [f"{r['rule']}: {r['status']}: {r['message']}" for r in results if r["status"] != "pass"]
    assert results and not [r for r in results if r["status"] == "fail"], \
        [f"{r['rule']}: {r['message']}" for r in results if r["status"] == "fail"]
    logo = [result for result in results if result["rule"] == "logo"]
    assert logo and all(result["status"] == "warn" for result in logo)
    assert all(result["details"]["wordmark"] == NAME for result in logo)
    fonts = [result for result in results if result["rule"] == "fonts"]
    assert fonts and all(result["status"] == "pass" for result in fonts)
    assert post["preflight"]["passed"] is True


def test_start_with_defaults_needs_an_admin_and_an_editor_only_sees_the_starter(
        alpha: TenantContext, client_as: Callable[[TenantContext], TestClient], started: Studio) -> None:
    editor = client_as(dataclasses.replace(alpha, role="editor"))
    answered = editor.get("/api/design-system/starter")
    assert answered.status_code == 200
    refused = editor.post(f"/api/brands/{started.brand_id}/versions",
                          json={"profile": {"name": NAME}, "design_system": answered.json()["data"]["design_system"]})
    assert refused.status_code == 403
    admin = client_as(alpha)
    assert admin.get(f"/api/brands/{started.brand_id}").json()["data"]["version"] is None


def test_a_long_brand_name_fits_as_a_wordmark_in_the_dark_mode_and_the_split_layout(started: Studio) -> None:
    long_name = "The Very Long Northwind Studio for Applied Research and Careful Consulting Ltd"
    assert started.client.patch(f"/api/brands/{started.brand_id}", json={"name": long_name}).status_code == 200
    start_with_defaults(started)
    add_knowledge(started.ctx, started.brand_id)
    post, job = started.produce(channels=["linkedin", "x"], direction={"mode": "dark"})
    assert job["status"] == "succeeded", job
    asset = post["assets"][0]
    results = [result for rendition in asset["renditions"] for slide in rendition["slides"]
               for result in slide["preflight"]["results"]]
    assert asset["mode"] == "dark" and len(asset["renditions"]) == 2
    assert not [r for r in results if r["status"] == "fail"], \
        [f"{r['rule']}: {r['message']}" for r in results if r["status"] == "fail"]
    assert {r["status"] for r in results if r["rule"] == "logo"} == {"warn"}
