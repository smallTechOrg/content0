"""Brand fonts and logos; SVG sanitising. (Slice P1-A fills this in.)"""

from __future__ import annotations

from content0.contracts.api import BrandFont, BrandLogo
from content0.tenancy.context import TenantContext

_OWNER = "P1-A: brands/assets.py"


def attach_bundled_font(ctx: TenantContext, brand_id: str, key: str) -> list[BrandFont]:
    """Attach every style of a bundled family (``fonts/catalog.py``) to the brand."""
    raise NotImplementedError(_OWNER)


def upload_font(ctx: TenantContext, brand_id: str, name: str, data: bytes) -> BrandFont:
    """Family, style and weights are read from the file; 415 when it does not parse."""
    raise NotImplementedError(_OWNER)


def upload_logo(ctx: TenantContext, brand_id: str, ground: str, name: str, data: bytes) -> BrandLogo:
    """SVG (sanitised) or PNG; replaces the logo for that ground."""
    raise NotImplementedError(_OWNER)


def sanitize_svg(data: bytes) -> bytes:
    """Remove ``script``, ``foreignObject``, event attributes, external references and ``javascript:`` URLs."""
    raise NotImplementedError(_OWNER)
