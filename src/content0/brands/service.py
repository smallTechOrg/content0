"""Brands, versions, readiness and the bundle. (Slice P1-A fills this in.)"""

from __future__ import annotations

from content0.contracts.api import BrandDetail, BrandSummary, Readiness, SaveVersionRequest
from content0.contracts.brand import BrandBundle
from content0.tenancy.context import TenantContext

_OWNER = "P1-A: brands/service.py"


def create_brand(ctx: TenantContext, name: str) -> BrandSummary:
    """Create a draft brand. ``Conflict`` on a duplicate name among brands that are not archived."""
    raise NotImplementedError(_OWNER)


def get_brand(ctx: TenantContext, brand_id: str) -> BrandDetail:
    raise NotImplementedError(_OWNER)


def save_version(ctx: TenantContext, brand_id: str, body: SaveVersionRequest) -> BrandDetail:
    """Validate, save a new immutable version and attach the bundled fonts the design system names."""
    raise NotImplementedError(_OWNER)


def load_bundle(ctx: TenantContext, brand_id: str, version_id: str | None = None) -> BrandBundle:
    """Everything the renderer, preflight and agent need. Raises
    ``BrandNotReady(code="brand_not_ready", details=readiness)``."""
    raise NotImplementedError(_OWNER)


def readiness(ctx: TenantContext, brand_id: str) -> Readiness:
    raise NotImplementedError(_OWNER)
