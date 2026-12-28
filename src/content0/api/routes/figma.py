"""Premade posts from Figma (A232, A234, A235): the token, the brand's files, adding frames as posts."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Deleted, Envelope, PostDetail
from content0.contracts.figma import (
    FigmaConnection,
    FigmaFileAdd,
    FigmaFileRead,
    FigmaFileView,
    FigmaImport,
    FigmaImportResult,
    FigmaPosts,
    FigmaTokenUpdate,
)
from content0.figma import files, posts
from content0.posts import service
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["figma"])


@router.get("/figma/connection", response_model=Envelope[FigmaConnection])
def get_connection(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(files.connections().view(ctx))


@router.put("/figma/connection", response_model=Envelope[FigmaConnection])
def save_token(body: FigmaTokenUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(files.connections().save(ctx, body))


@router.delete("/figma/connection", response_model=Envelope[FigmaConnection])
def remove_token(ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(files.connections().remove(ctx))


@router.get("/figma/posts", response_model=Envelope[FigmaPosts])
def get_posts(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    """The brand's Figma files as last read. Never calls Figma."""
    return ok(files.brand_posts(ctx, brand_id))


@router.post("/figma/files", status_code=201, response_model=Envelope[FigmaFileView])
def add_file(body: FigmaFileAdd, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(files.add_file(ctx, body), status=201)


@router.post("/figma/files/{file_id}/read", response_model=Envelope[FigmaFileView])
def read_file(file_id: str, body: FigmaFileRead, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(files.read_again(ctx, file_id, body))


@router.delete("/figma/files/{file_id}", response_model=Envelope[Deleted])
def remove_file(file_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    files.remove_file(ctx, file_id)
    return ok(Deleted())


@router.post("/figma/import", status_code=201, response_model=Envelope[FigmaImportResult])
def import_posts(body: FigmaImport, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(posts.import_posts(ctx, body), status=201)


@router.post("/posts/{post_id}/figma-refresh", response_model=Envelope[PostDetail])
def refresh_post(post_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    posts.refresh_post(ctx, post_id)
    return ok(service.get_post(ctx, post_id))
