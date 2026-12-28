"""The review queue, comments, request changes, bulk approve (api.md › Review; slice P2-C,
``content0.review``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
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
from content0.review import comments, workflow
from content0.review import queue as review_queue
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["review"])


@router.get("/review/queue", response_model=Envelope[Page[ReviewQueueItem]])
def queue(brand_id: str | None = None, channel: Channel | None = None, author: str | None = None,
          status: ReviewQueueStatus = "in_review", limit: int = Query(20, ge=1, le=50),
          offset: int = Query(0, ge=0), ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = review_queue.review_queue(ctx, brand_id=brand_id, channel=channel, author=author, status=status,
                                             limit=limit, offset=offset)
    return page(items, total)


@router.get("/review/posts/{post_id}/comments", response_model=Envelope[Page[Comment]])
def list_comments(post_id: str, include_resolved: bool = True,
                  ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = comments.list_comments(ctx, post_id, include_resolved=include_resolved)
    return page(items, total)


@router.post("/review/posts/{post_id}/comments", status_code=201, response_model=Envelope[Comment])
def add_comment(post_id: str, body: CommentCreate, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(comments.add_comment(ctx, post_id, body), status=201)


@router.post("/review/comments/{comment_id}/resolve", response_model=Envelope[Comment])
def resolve_comment(comment_id: str, body: CommentResolve,
                    ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(comments.resolve_comment(ctx, comment_id, resolved=body.resolved))


@router.post("/review/posts/{post_id}/request-changes", response_model=Envelope[PostDetail])
def request_changes(post_id: str, body: RequestChanges, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(workflow.request_changes(ctx, post_id, body))


@router.post("/review/bulk-approve", response_model=Envelope[BulkApproveResult])
def bulk_approve(body: BulkApprove, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(workflow.bulk_approve(ctx, body.post_ids))
