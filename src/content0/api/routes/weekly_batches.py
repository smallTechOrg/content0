"""Weekly batches: propose, read, curate, produce (api.md › Weekly batches). Slice P2-0 declared the routes;
slice P2-B filled in the bodies (``content0.agent.planning.service``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.agent.planning import service
from content0.api.envelope import ok, page
from content0.contracts.api import Envelope, Page
from content0.contracts.planning import (
    BatchCreate,
    BatchProduce,
    BatchProduced,
    BatchStarted,
    CurateAction,
    WeeklyBatch,
    WeeklyBatchItem,
    WeeklyBatchSummary,
)
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["calendar"])


@router.post("/weekly-batches", status_code=202, response_model=Envelope[BatchStarted])
def propose(body: BatchCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    batch_id, job_id = service.start_weekly_batch(ctx, body.brand_id, body.week_start)
    return ok(BatchStarted(batch_id=batch_id, job_id=job_id), status=202)


@router.get("/weekly-batches", response_model=Envelope[Page[WeeklyBatchSummary]])
def list_batches(brand_id: str, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
                 ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_batches(ctx, brand_id, limit=limit, offset=offset)
    return page(items, total)


@router.get("/weekly-batches/{batch_id}", response_model=Envelope[WeeklyBatch])
def get_batch(batch_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_batch(ctx, batch_id))


@router.post("/weekly-batches/{batch_id}/items/{item_id}/curate", response_model=Envelope[WeeklyBatchItem])
def curate(batch_id: str, item_id: str, body: CurateAction,
           ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.curate(ctx, batch_id, item_id, body))


@router.post("/weekly-batches/{batch_id}/produce", status_code=202, response_model=Envelope[BatchProduced])
def produce(batch_id: str, body: BatchProduce, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.produce_batch(ctx, batch_id, body), status=202)
