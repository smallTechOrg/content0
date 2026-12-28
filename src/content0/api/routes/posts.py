"""Posts, revisions, status and the ready-to-post pack (api.md). Mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response

from content0.api.envelope import ok, page
from content0.contracts.api import (
    AssetSpecUpdate,
    CaptionUpdate,
    CheckResult,
    CheckViolation,
    Deleted,
    Envelope,
    JobStarted,
    Page,
    PostCreate,
    PostCreated,
    PostDetail,
    PostFilters,
    PostPack,
    PostPatch,
    PostSummary,
    RefineBody,
    RegenerateBody,
    Revision,
    RevisionDetail,
    StatusChange,
)
from content0.contracts.base import Channel, Format, PostStatus
from content0.deps import get_deps
from content0.posts import library, pack, revisions, service, status
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["posts"])

Limit = Query(20, ge=1, le=50)
Offset = Query(0, ge=0)


@router.post("/posts", status_code=202, response_model=Envelope[PostCreated])
def create_post(body: PostCreate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    post_id, job_id = service.create_post(ctx, body)
    return ok(PostCreated(post_id=post_id, job_id=job_id), status=202)


@router.get("/posts", response_model=Envelope[Page[PostSummary]])
def list_posts(brand_id: str | None = None, status: PostStatus | None = None, channel: Channel | None = None,
               format: Format | None = None, q: str | None = Query(None, max_length=200),
               limit: int = Limit, offset: int = Offset,
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    found = library.list_posts(ctx, PostFilters(brand_id=brand_id, status=status, channel=channel, format=format,
                                                q=q, limit=limit, offset=offset))
    return page(found.items, found.total)


@router.get("/posts/{post_id}", response_model=Envelope[PostDetail])
def get_post(post_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_post(ctx, post_id))


@router.patch("/posts/{post_id}", response_model=Envelope[PostDetail])
def update_post(post_id: str, body: PostPatch, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.update_post(ctx, post_id, body))


@router.delete("/posts/{post_id}", response_model=Envelope[Deleted])
def delete_post(post_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    service.delete_post(ctx, post_id)
    return ok(Deleted())


@router.put("/posts/{post_id}/captions/{channel}", response_model=Envelope[PostDetail])
def set_caption(post_id: str, channel: Channel, body: CaptionUpdate,
                ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.set_caption(ctx, post_id, channel, body.text))


@router.post("/posts/{post_id}/assets/{asset_id}/check", response_model=Envelope[CheckResult])
def check_asset_spec(post_id: str, asset_id: str, body: AssetSpecUpdate,
                     ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    violations = service.check_asset_spec(ctx, post_id, asset_id, body)
    return ok(CheckResult(violations=[CheckViolation(rule=item.rule, message=item.message) for item in violations]))


@router.put("/posts/{post_id}/assets/{asset_id}/spec", status_code=202, response_model=Envelope[JobStarted])
def set_asset_spec(post_id: str, asset_id: str, body: AssetSpecUpdate,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.set_asset_spec(ctx, post_id, asset_id, body)), status=202)


@router.post("/posts/{post_id}/assets/{asset_id}/select", response_model=Envelope[PostDetail])
def select_asset(post_id: str, asset_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.select_asset(ctx, post_id, asset_id))


@router.post("/posts/{post_id}/refine", status_code=202, response_model=Envelope[JobStarted])
def refine_post(post_id: str, body: RefineBody, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.submit_refine(ctx, post_id, body)), status=202)


@router.post("/posts/{post_id}/regenerate", status_code=202, response_model=Envelope[JobStarted])
def regenerate_post(post_id: str, body: RegenerateBody,
                    ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.regenerate(ctx, post_id, body)), status=202)


@router.post("/posts/{post_id}/status", response_model=Envelope[PostDetail])
def change_status(post_id: str, body: StatusChange, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """Editor at least; approving needs an admin (``posts/status.py``)."""
    return ok(status.change_status(ctx, post_id, body))


@router.get("/posts/{post_id}/revisions", response_model=Envelope[Page[Revision]])
def list_revisions(post_id: str, limit: int = Limit, offset: int = Offset,
                   ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_revisions(ctx, post_id, limit, offset)
    return page(items, total)


@router.get("/posts/{post_id}/revisions/{number}", response_model=Envelope[RevisionDetail])
def get_revision(post_id: str, number: int, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_revision(ctx, post_id, number))


@router.post("/posts/{post_id}/revisions/{number}/restore", status_code=202, response_model=Envelope[JobStarted])
def restore_revision(post_id: str, number: int, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=revisions.restore_revision(ctx, post_id, number)), status=202)


@router.get("/posts/{post_id}/pack", response_model=Envelope[PostPack])
def get_pack(post_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(pack.build_pack(ctx, post_id))


@router.get("/posts/{post_id}/pack.zip", response_class=Response,
            responses={200: {"content": {"application/zip": {}}}})
def get_pack_zip(post_id: str, channel: Channel | None = None,
                 ctx: TenantContext = Depends(require_viewer)) -> Response:
    filename, data = pack.build_pack_zip(ctx, post_id, channel, files=get_deps().files)
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store"})
