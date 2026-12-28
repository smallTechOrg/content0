"""Creative video (Phase 3, P3-B): make a video from a post, the editor's live preview, variants and export
sizes. Mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Envelope, JobStarted, PostCreated
from content0.posts import video
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["video"])


@router.post("/posts/{post_id}/video", status_code=202, response_model=Envelope[PostCreated])
def make_video(post_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(video.animate_post(ctx, post_id), status=202)


@router.post("/posts/{post_id}/assets/{asset_id}/video/preview", response_model=Envelope[video.VideoPreview])
def preview(post_id: str, asset_id: str, body: video.VideoPreviewRequest,
            ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(video.video_preview(ctx, post_id, asset_id, body))


@router.post("/posts/{post_id}/assets/{asset_id}/video/variants", response_model=Envelope[video.VideoVariants])
def variants(post_id: str, asset_id: str, body: video.VideoPreviewRequest,
             ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(video.video_variants(ctx, post_id, asset_id, body))


@router.post("/posts/{post_id}/animation/variants", status_code=202,
             response_model=Envelope[video.AnimationVariants])
def animation_variants(post_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(video.animation_variants(ctx, post_id), status=202)


@router.put("/posts/{post_id}/assets/{asset_id}/video/export-sizes", status_code=202,
            response_model=Envelope[JobStarted])
def export_sizes(post_id: str, asset_id: str, body: video.ExportSizesUpdate,
                 ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=video.set_export_sizes(ctx, post_id, asset_id, body)), status=202)
