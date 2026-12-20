"""``build_document``: the HTML page of one or more slides, from the design system. (Slice P1-C.)"""

from __future__ import annotations

from content0.contracts.brand import BrandBundle
from content0.contracts.specs import SlideSpec


def build_document(bundle: BrandBundle, slides: list[SlideSpec], size_key: str, mode: str) -> str:
    raise NotImplementedError("P1-C: render/document.py :: build_document")
