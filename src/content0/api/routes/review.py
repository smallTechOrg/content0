"""The review queue, comments, request changes, bulk approve (api.md › Review). Slice P2-0 declares the
routes; slice P2-C replaces the bodies (``content0.review``; it also takes over ``posts/status.py``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.contracts.api import Envelope, Page, PostDetail
from content0.contracts.base import Channel
from content0.contracts.review import (
    BulkApprove,
    BulkApproveResult,
    Comment,
    CommentCreate,
    CommentResolve,
    RequestChanges,
    ReviewQueueItem,
    ReviewQueueStatus,
)
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["review"])

NOT_BUILT = "The review workflow"


@router.get("/review/queue", response_model=Envelope[Page[ReviewQueueItem]])
def queue(brand_id: str | None = None, channel: Channel | None = None, author: str | None = None,
          status: ReviewQueueStatus = "in_review", limit: int = Query(20, ge=1, le=50),
          offset: int = Query(0, ge=0), ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/review/posts/{post_id}/comments", response_model=Envelope[Page[Comment]])
def list_comments(post_id: str, include_resolved: bool = True,
                  ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/review/posts/{post_id}/comments", status_code=201, response_model=Envelope[Comment])
def add_comment(post_id: str, body: CommentCreate, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/review/comments/{comment_id}/resolve", response_model=Envelope[Comment])
def resolve_comment(comment_id: str, body: CommentResolve,
                    ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/review/posts/{post_id}/request-changes", response_model=Envelope[PostDetail])
def request_changes(post_id: str, body: RequestChanges, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/review/bulk-approve", response_model=Envelope[BulkApproveResult])
def bulk_approve(body: BulkApprove, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
