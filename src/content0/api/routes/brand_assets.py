"""Fonts and logos (api.md). Mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.brands import assets
from content0.contracts.api import (
    BrandFont,
    BrandFontList,
    BrandLogo,
    BundledFont,
    BundledFontAttach,
    Deleted,
    Envelope,
    Page,
)
from content0.deps import get_deps
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["brand_assets"])


def _read(file: UploadFile) -> bytes:
    return file.file.read(get_deps().settings.max_upload_bytes + 1)       # one byte over is enough for a 413


@router.get("/fonts/bundled", response_model=Envelope[Page[BundledFont]])
def list_bundled_fonts(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page([BundledFont(key=family.key, family=family.family, styles=family.styles,
                             weight_min=family.weight_min, weight_max=family.weight_max, licence=family.licence)
                 for family in bundled_catalog()])


@router.get("/brands/{brand_id}/fonts", response_model=Envelope[Page[BrandFont]])
def list_fonts(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(assets.list_fonts(ctx, brand_id))


@router.post("/brands/{brand_id}/fonts/bundled", status_code=201, response_model=Envelope[BrandFontList])
def attach_bundled_font(brand_id: str, body: BundledFontAttach,
                        ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(BrandFontList(items=assets.attach_bundled_font(ctx, brand_id, body.key)), status=201)


@router.post("/brands/{brand_id}/fonts/upload", status_code=201, response_model=Envelope[BrandFont])
def upload_font(brand_id: str, file: UploadFile = File(...),
                ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(assets.upload_font(ctx, brand_id, file.filename or "", _read(file)), status=201)


@router.delete("/brands/{brand_id}/fonts/{font_id}", response_model=Envelope[Deleted])
def delete_font(brand_id: str, font_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    assets.delete_font(ctx, brand_id, font_id)
    return ok(Deleted())


@router.put("/brands/{brand_id}/logos/{ground}", response_model=Envelope[BrandLogo])
def upload_logo(brand_id: str, ground: str, file: UploadFile = File(...),
                ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(assets.upload_logo(ctx, brand_id, assets.check_ground(ground), file.filename or "", _read(file)))


@router.delete("/brands/{brand_id}/logos/{ground}", response_model=Envelope[Deleted])
def delete_logo(brand_id: str, ground: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    assets.delete_logo(ctx, brand_id, ground)
    return ok(Deleted())
