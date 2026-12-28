"""Brands, versions, validate, preview and knowledge search (api.md). Mounted under ``/api``."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.brands import knowledge, service
from content0.contracts.api import (
    Archived,
    BrandCreate,
    BrandDetail,
    BrandRename,
    BrandSummary,
    BrandVersionDetail,
    BrandVersionSummary,
    Envelope,
    KnowledgeHitView,
    Page,
    PreviewRequest,
    PreviewResponse,
    SaveVersionRequest,
    StarterResponse,
    ValidateRequest,
    ValidateResponse,
)
from content0.contracts.preflight import PreflightContext
from content0.deps import get_deps
from content0.design.defaults import starter_design_system
from content0.preflight import runner as preflight_runner
from content0.render import visuals
from content0.storage.files import to_file_ref
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["brands"])

Limit = Query(20, ge=1, le=50)
Offset = Query(0, ge=0)


@router.get("/brands", response_model=Envelope[Page[BrandSummary]])
def list_brands(limit: int = Limit, offset: int = Offset,
                ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_brands(ctx, limit, offset)
    return page(items, total)


@router.post("/brands", status_code=201, response_model=Envelope[BrandDetail])
def create_brand(body: BrandCreate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    created = service.create_brand(ctx, body.name)
    return ok(service.get_brand(ctx, created.id), status=201)


@router.get("/brands/{brand_id}", response_model=Envelope[BrandDetail])
def get_brand(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_brand(ctx, brand_id))


@router.patch("/brands/{brand_id}", response_model=Envelope[BrandDetail])
def rename_brand(brand_id: str, body: BrandRename, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.rename_brand(ctx, brand_id, body.name))


@router.delete("/brands/{brand_id}", response_model=Envelope[Archived])
def archive_brand(brand_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    service.archive_brand(ctx, brand_id)
    return ok(Archived())


@router.get("/brands/{brand_id}/versions", response_model=Envelope[Page[BrandVersionSummary]])
def list_versions(brand_id: str, limit: int = Limit, offset: int = Offset,
                  ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_versions(ctx, brand_id, limit, offset)
    return page(items, total)


@router.get("/brands/{brand_id}/versions/{version_id}", response_model=Envelope[BrandVersionDetail])
def get_version(brand_id: str, version_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_version(ctx, brand_id, version_id))


@router.post("/brands/{brand_id}/versions", status_code=201, response_model=Envelope[BrandDetail])
def save_version(brand_id: str, body: SaveVersionRequest,
                 ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.save_version(ctx, brand_id, body), status=201)


@router.post("/brands/{brand_id}/versions/{version_id}/restore", status_code=201,
             response_model=Envelope[BrandDetail])
def restore_version(brand_id: str, version_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.restore_version(ctx, brand_id, version_id), status=201)


@router.get("/design-system/starter", response_model=Envelope[StarterResponse])
def starter(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    """The starter design system a new brand, "set up by hand" and "start with defaults" begin with."""
    return ok(StarterResponse(design_system=starter_design_system()))


@router.post("/design-system/validate", response_model=Envelope[ValidateResponse])
def validate_design_system(body: ValidateRequest, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.validate_design(ctx, body.brand_id, body.design_system))


def _texts_of(value: object) -> list[str]:
    """Every string in a spec, in order."""
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts_of(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts_of(item)]
    return []


@router.post("/brands/{brand_id}/preview", response_model=Envelope[PreviewResponse])
async def preview(brand_id: str, body: PreviewRequest,
                  ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """One sample image of a design system that may be unsaved, with its check results."""
    deps = get_deps()

    def build():  # type: ignore[no-untyped-def]
        return service.preview_bundle(ctx, brand_id, body.design_system, visual_type=body.visual_type,
                                      mode=body.mode, size_key=body.size_key)

    bundle = await anyio.to_thread.run_sync(build)
    spec = visuals.sample_spec(bundle, body.visual_type)
    async with deps.engine.open(ctx) as session:
        still = await session.render_image(bundle, spec, body.size_key)
    # the sample's own placeholder copy is "the copy" its numbers are checked against
    report = preflight_runner.run_preflight(
        bundle, spec, still, PreflightContext(source_texts=_texts_of(spec), kind="image"))

    def store():  # type: ignore[no-untyped-def]
        return deps.files.put(ctx, kind="preview", data=still.png, ext="png", mime="image/png",
                              brand_id=brand_id, meta={"width": still.dom.width, "height": still.dom.height})

    stored = await anyio.to_thread.run_sync(store)
    return ok(PreviewResponse(image=to_file_ref(stored), preflight=report))


@router.get("/brands/{brand_id}/knowledge/search", response_model=Envelope[Page[KnowledgeHitView]])
def search_knowledge(brand_id: str, q: str = Query("", max_length=500), k: int = Query(6, ge=1, le=50),
                     ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    service.readiness(ctx, brand_id)                 # 404 for a brand of another tenant
    hits = knowledge.search(ctx, brand_id, q, k)
    return page([KnowledgeHitView(**hit.model_dump()) for hit in hits])
