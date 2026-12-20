"""``check_spec``: the brand rules a spec breaks, before any render. (Slice P1-D fills this in.)"""

from __future__ import annotations

from content0.contracts.brand import BrandBundle
from content0.contracts.preflight import SpecViolation
from content0.contracts.specs import CarouselSpec, ImageSpec, VideoSpec

__all__ = ["SpecViolation", "check_spec"]


def check_spec(bundle: BrandBundle, spec: ImageSpec | CarouselSpec | VideoSpec,
               source_texts: list[str]) -> list[SpecViolation]:
    """Same word, number and case logic as the preflight rules."""
    raise NotImplementedError("P1-D: preflight/spec_check.py :: check_spec")
