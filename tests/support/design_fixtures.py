"""A small, valid, made-up design system and bundle for tests (not any real brand)."""

from __future__ import annotations

from typing import Any

from content0.contracts.brand import BrandBundle, BrandProfile, FontRef, LogoRef
from content0.contracts.design_system import DesignSystem
from content0.design.defaults import default_design_system

FAMILY = "Testface Sans"


def design_dict() -> dict[str, Any]:
    """A complete design system as plain JSON: two modes, one family, the neutral structure."""
    data = default_design_system().model_dump(mode="json")
    data["palette"] = [
        {"token": "ink", "name": "Ink", "hex": "#101820", "usage": "dark ground, light text"},
        {"token": "paper", "name": "Paper", "hex": "#F7F5F0", "usage": "light ground, dark text"},
        {"token": "signal", "name": "Signal", "hex": "#C8702A", "usage": "highlight"},
        {"token": "mist", "name": "Mist", "hex": "#8A9099", "usage": "muted text and lines"},
    ]
    data["modes"] = {
        "dark": {"label": "Dark", "logo_ground": "dark",
                 "roles": {"ground": "ink", "text": "paper", "highlight": "signal", "muted_text": "mist"}},
        "light": {"label": "Light", "logo_ground": "light",
                  "roles": {"ground": "paper", "text": "ink", "highlight": "signal"}},
    }
    data["default_mode"] = "dark"
    data["fonts"] = {"families": [FAMILY], "on_missing": "fail", "fallback_family": None}
    for role in data["text_roles"].values():
        role["family"] = FAMILY
    return data


def design_system() -> DesignSystem:
    return DesignSystem.model_validate(design_dict())


def font_refs(family: str = FAMILY) -> list[FontRef]:
    return [FontRef(id="bf_test", family=family, weight_min=100, weight_max=900, style="normal",
                    file_id="f_font", source="upload")]


def logo_refs() -> dict[str, LogoRef]:
    return {
        "light": LogoRef(ground="light", file_id="f_logo_light", format="svg", width=400, height=100),
        "dark": LogoRef(ground="dark", file_id="f_logo_dark", format="svg", width=400, height=100),
    }


def bundle() -> BrandBundle:
    return BrandBundle(brand_id="br_test", brand_name="Example Co", version_id="bv_test", version=1,
                       profile=BrandProfile(name="Example Co"), design=design_system(), fonts=font_refs(),
                       logos=logo_refs())
