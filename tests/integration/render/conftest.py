"""Fixtures of the renderer's integration tests: a made-up brand whose font and logos are real files in the
tenant's file store, and a render engine on the installed browser."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from content0.contracts.brand import BrandBundle, FontRef, LogoRef
from content0.fonts.catalog import bundled_catalog
from content0.render.engine import RenderEngine
from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import FAMILY, bundle

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "render"


def variable_font_bytes(skip: int = 0) -> bytes:
    """The upright variable file of a bundled family (any will do: the page calls it by the brand's name)."""
    found = []
    for family in bundled_catalog():
        for file in family.files:
            if file.style == "normal" and file.weight_min <= 400 and file.weight_max >= 700:
                found.append(family.path(file))
    return found[skip].read_bytes()


@pytest.fixture
def samples_dir() -> Path | None:
    """Where renders are saved for a person to look at (``RENDER_SAMPLES_DIR``); None when unset."""
    target = os.environ.get("RENDER_SAMPLES_DIR")
    if not target:
        return None
    path = Path(target)
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def make_brand(deps) -> Callable[..., BrandBundle]:  # type: ignore[no-untyped-def]
    def _make(ctx: TenantContext, *, font: bytes | None = None, design: dict | None = None) -> BrandBundle:
        files = deps.files
        font_file = files.put(ctx, kind="font", data=font or variable_font_bytes(), ext="ttf", mime="font/ttf")
        logos = {}
        for ground in ("light", "dark"):
            stored = files.put(ctx, kind="logo", data=(FIXTURES / f"logo_{ground}.svg").read_bytes(), ext="svg",
                               mime="image/svg+xml", meta={"width": 400, "height": 100})
            logos[ground] = LogoRef(ground=ground, file_id=stored.id, format="svg", width=400, height=100)
        made = bundle()
        made.fonts = [FontRef(id="bf_test", family=FAMILY, weight_min=100, weight_max=900, style="normal",
                              file_id=font_file.id, source="upload")]
        made.logos = logos
        if design is not None:
            made.design = type(made.design).model_validate(design)
        return made

    return _make


@pytest.fixture
def brand(make_brand, ctx: TenantContext) -> BrandBundle:  # type: ignore[no-untyped-def]
    return make_brand(ctx)


@pytest.fixture
def engine(deps, settings) -> RenderEngine:  # type: ignore[no-untyped-def]
    return RenderEngine(settings, deps.files)
