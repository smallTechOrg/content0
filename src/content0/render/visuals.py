"""Per visual type: the view model built from a ``Visual`` spec; sample specs. (Slice P1-C.)"""

from __future__ import annotations

from content0.contracts.brand import BrandBundle
from content0.contracts.specs import ImageSpec


def sample_spec(bundle: BrandBundle, visual_type: str) -> ImageSpec:
    """Neutral placeholder content for previews (built from the profile's name and series; no claims)."""
    raise NotImplementedError("P1-C: render/visuals.py :: sample_spec")
