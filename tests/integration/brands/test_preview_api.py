"""The preview route, against fakes of the renderer and preflight contracts (slices P1-C and P1-D)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.clock import utc_now
from content0.contracts.brand import BrandBundle
from content0.contracts.preflight import PreflightContext, PreflightReport, RuleResult
from content0.contracts.render import DomReport, RenderedStill
from content0.contracts.specs import ImageSpec
from content0.deps import build_deps, get_deps, reset_deps
from content0.errors import RenderError
from content0.preflight import runner as preflight_runner
from content0.render import visuals
from tests.support.design_fixtures import design_dict
from tests.unit.brands.helpers import SVG_LOGO, bundled_design, bundled_family, png_bytes

PREVIEW = {"visual_type": "hero_number", "mode": "light", "size_key": "linkedin_square"}


class FakeSession:
    def __init__(self, engine: FakeEngine) -> None:
        self.engine = engine

    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str) -> RenderedStill:
        if self.engine.error is not None:
            raise self.engine.error
        self.engine.calls.append((bundle, spec, size_key))
        size = bundle.design.size(size_key)
        dom = DomReport(width=size.width, height=size.height, background="#F7F5F0",
                        mode=bundle.design.default_mode or "", size_key=size_key)
        return RenderedStill(png=png_bytes(size.width // 10, size.height // 10), html="<html></html>", dom=dom)


class FakeEngine:
    """``contracts.render.RenderEnginePort``."""

    def __init__(self) -> None:
        self.calls: list[tuple[BrandBundle, Any, str]] = []
        self.error: Exception | None = None

    @asynccontextmanager
    async def open(self, ctx: Any):  # type: ignore[no-untyped-def]
        yield FakeSession(self)


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> FakeEngine:
    fake = FakeEngine()
    wiring = build_deps()
    wiring.engine = fake  # type: ignore[assignment]
    reset_deps(wiring)

    def sample_spec(bundle: BrandBundle, visual_type: str) -> dict[str, Any]:
        return {"sample_for": bundle.brand_name, "visual_type": visual_type}

    def run_preflight(bundle: BrandBundle, spec: Any, still: RenderedStill,
                      context: PreflightContext) -> PreflightReport:
        # the sample's own placeholder copy is what its numbers are checked against
        assert context.kind == "image" and context.source_texts == [bundle.brand_name, spec["visual_type"]]
        result = RuleResult(rule="text_fits", label="Text fits", status="pass", severity="fail",
                            message=f"checked {still.dom.width}x{still.dom.height}")
        return PreflightReport(passed=True, results=[result], checked_at=utc_now())

    monkeypatch.setattr(visuals, "sample_spec", sample_spec)
    monkeypatch.setattr(preflight_runner, "run_preflight", run_preflight)
    return fake


def brand_with_logos(client: TestClient) -> str:
    brand = client.post("/api/brands", json={"name": "Acme <b>"}).json()["data"]["id"]
    client.put(f"/api/brands/{brand}/logos/light", files={"file": ("l.svg", SVG_LOGO)})
    client.put(f"/api/brands/{brand}/logos/dark", files={"file": ("d.png", png_bytes())})
    return brand


def test_preview_of_an_unsaved_design_system_renders_with_the_bundled_family_and_saves_nothing(
        client: TestClient, engine: FakeEngine) -> None:
    brand = brand_with_logos(client)
    response = client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "design_system": bundled_design()})
    data = response.json()["data"]
    assert response.status_code == 200, response.text
    assert set(data) == {"image", "preflight"} and data["image"]["mime"] == "image/png"
    assert (data["image"]["width"], data["image"]["height"]) == (108, 108)          # the size of the stored PNG
    assert data["preflight"]["passed"] is True and data["preflight"]["results"][0]["message"] == "checked 1080x1080"
    served = client.get(data["image"]["url"])
    assert served.status_code == 200 and served.content[:8] == b"\x89PNG\r\n\x1a\n"

    bundle, spec, size_key = engine.calls[0]
    assert size_key == "linkedin_square" and bundle.design.default_mode == "light"       # the chosen mode
    assert spec == {"sample_for": "Acme <b>", "visual_type": "hero_number"}               # the renderer's sample copy
    assert bundle.profile.name == "Acme <b>" and set(bundle.logos) == {"light", "dark"}
    family = bundled_family()
    assert {font.family for font in bundle.fonts} == {family.family} and len(bundle.fonts) == len(family.files)
    files = get_deps().files
    from content0.tenancy.context import DEV_ACTOR, TenantContext
    dev = TenantContext(tenant="local", actor=DEV_ACTOR, role="admin", source="dev")
    assert all(files.info(dev, font.file_id).kind == "preview" for font in bundle.fonts)  # real files to render with

    detail = client.get(f"/api/brands/{brand}").json()["data"]
    assert detail["version"] is None and detail["fonts"] == []                           # nothing became brand truth
    client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "design_system": bundled_design()})
    assert [font.file_id for font in engine.calls[1][0].fonts] == [font.file_id for font in bundle.fonts]  # reused


def test_preview_without_a_design_system_uses_the_saved_one(client: TestClient, engine: FakeEngine) -> None:
    brand = brand_with_logos(client)
    none_yet = client.post(f"/api/brands/{brand}/preview", json=PREVIEW)
    assert none_yet.status_code == 409 and none_yet.json()["error"]["code"] == "brand_not_ready"
    saved = client.post(f"/api/brands/{brand}/versions",
                        json={"profile": {"name": "Acme", "series": [{"label": "Field notes"}]},
                              "design_system": bundled_design()}).json()["data"]
    response = client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "mode": "dark"})
    assert response.status_code == 200
    bundle = engine.calls[-1][0]
    assert (bundle.version, bundle.version_id, bundle.design.default_mode) == (1, saved["version_id"], "dark")
    assert bundle.profile.series[0].label == "Field notes"
    assert all(font.source == "bundled" and not font.id.startswith("preview-") for font in bundle.fonts)


def test_preview_answers_409_when_a_font_or_the_logo_for_the_mode_is_missing(client: TestClient,
                                                                            engine: FakeEngine) -> None:
    brand = client.post("/api/brands", json={"name": "Acme"}).json()["data"]["id"]
    client.put(f"/api/brands/{brand}/logos/light", files={"file": ("l.svg", SVG_LOGO)})
    no_font = client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "design_system": design_dict()})
    error = no_font.json()["error"]
    assert no_font.status_code == 409 and error["code"] == "brand_not_ready" and "Testface Sans" in error["message"]
    assert error["details"]["fonts_missing"] == ["Testface Sans"]

    no_logo = client.post(f"/api/brands/{brand}/preview",
                          json={**PREVIEW, "mode": "dark", "design_system": bundled_design()})
    assert no_logo.status_code == 409 and "dark grounds" in no_logo.json()["error"]["message"]
    assert no_logo.json()["error"]["details"]["logos_missing"] == ["dark"]
    light = client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "design_system": bundled_design()})
    assert light.status_code == 200                                    # the light logo is there: this mode renders
    assert len(engine.calls) == 1


def test_preview_validates_the_visual_type_mode_and_size(client: TestClient, engine: FakeEngine) -> None:
    brand = brand_with_logos(client)
    for change, field in (({"mode": "neon"}, "mode"), ({"size_key": "billboard"}, "size_key"),
                          ({"visual_type": "hologram"}, "visual_type")):
        response = client.post(f"/api/brands/{brand}/preview",
                               json={**PREVIEW, "design_system": bundled_design(), **change})
        assert response.status_code == 422 and field in response.json()["error"]["message"], change
    assert client.post(f"/api/brands/{brand}/preview", json={"mode": "light"}).status_code == 422
    assert client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "extra": 1}).status_code == 422
    assert client.post("/api/brands/br_nope/preview", json=PREVIEW).status_code == 404
    assert engine.calls == []


def test_a_broken_render_environment_is_reported_with_its_reason_and_saving_still_works(
        client: TestClient, engine: FakeEngine) -> None:
    brand = brand_with_logos(client)
    engine.error = RenderError("The browser could not be started.", hint="Install Chrome.")
    response = client.post(f"/api/brands/{brand}/preview", json={**PREVIEW, "design_system": bundled_design()})
    assert response.status_code == 500 and response.json()["error"] == {
        "code": "render_failed", "message": "The browser could not be started.", "hint": "Install Chrome."}
    saved = client.post(f"/api/brands/{brand}/versions",
                        json={"profile": {"name": "Acme"}, "design_system": bundled_design()})
    assert saved.status_code == 201                                    # a preview failure never blocks saving


@pytest.mark.browser
@pytest.mark.parametrize("mode,size_key,size", [("dark", "linkedin_portrait", (1080, 1350)),
                                                ("light", "x_landscape", (1600, 900))])
def test_a_real_preview_renders_an_unsaved_design_system_with_the_bundled_family(
        client: TestClient, mode: str, size_key: str, size: tuple[int, int]) -> None:
    """Nothing faked: the real renderer, sample copy and preflight (slices P1-C and P1-D)."""
    brand = brand_with_logos(client)
    response = client.post(f"/api/brands/{brand}/preview",
                           json={"visual_type": "hero_number", "mode": mode, "size_key": size_key,
                                 "design_system": bundled_design()})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["image"]["width"], data["image"]["height"]) == size and data["image"]["bytes"] > 5000
    assert client.get(data["image"]["url"]).content[:8] == b"\x89PNG\r\n\x1a\n"
    results = {result["rule"]: result for result in data["preflight"]["results"]}
    assert results and data["preflight"]["checked_at"].endswith("Z")
    assert results["fonts"]["status"] == "pass", results["fonts"]            # the bundled family really loaded
    assert results["canvas_size"]["status"] == "pass" and results["logo"]["status"] == "pass", results
    assert client.get(f"/api/brands/{brand}").json()["data"]["fonts"] == []  # still nothing saved
