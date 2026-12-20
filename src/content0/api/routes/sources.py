"""Brand sources (api.md). Mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.brands import sources
from content0.contracts.api import Deleted, Envelope, Page, Source, SourceCreate
from content0.deps import get_deps
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["sources"])


@router.get("/brands/{brand_id}/sources", response_model=Envelope[Page[Source]])
def list_sources(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(sources.list_sources(ctx, brand_id))


@router.post("/brands/{brand_id}/sources", status_code=201, response_model=Envelope[Source])
def add_source(brand_id: str, body: SourceCreate = Body(...),
               ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(sources.add_source(ctx, brand_id, body), status=201)


@router.post("/brands/{brand_id}/sources/upload", status_code=201, response_model=Envelope[Source])
def upload_source(brand_id: str, file: UploadFile = File(...), title: str | None = Form(default=None, max_length=200),
                  ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    data = file.file.read(get_deps().settings.max_upload_bytes + 1)       # one byte over is enough for a 413
    upload = sources.UploadedFile(name=file.filename or "", mime=file.content_type or "", data=data)
    return ok(sources.add_upload(ctx, brand_id, upload, title), status=201)


@router.post("/brands/{brand_id}/sources/{source_id}/refresh", response_model=Envelope[Source])
def refresh_source(brand_id: str, source_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(sources.refresh_source(ctx, brand_id, source_id))


@router.delete("/brands/{brand_id}/sources/{source_id}", response_model=Envelope[Deleted])
def delete_source(brand_id: str, source_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    sources.delete_source(ctx, brand_id, source_id)
    return ok(Deleted())
