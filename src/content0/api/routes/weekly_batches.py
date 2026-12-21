"""Weekly batches: propose, read, curate, produce (api.md › Weekly batches). Slice P2-0 declares the routes;
slice P2-B replaces the bodies (``content0.agent.planning``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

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
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["calendar"])

NOT_BUILT = "The weekly batch"


@router.post("/weekly-batches", status_code=202, response_model=Envelope[BatchStarted])
def propose(body: BatchCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/weekly-batches", response_model=Envelope[Page[WeeklyBatchSummary]])
def list_batches(brand_id: str, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
                 ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/weekly-batches/{batch_id}", response_model=Envelope[WeeklyBatch])
def get_batch(batch_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/weekly-batches/{batch_id}/items/{item_id}/curate", response_model=Envelope[WeeklyBatchItem])
def curate(batch_id: str, item_id: str, body: CurateAction,
           ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/weekly-batches/{batch_id}/produce", status_code=202, response_model=Envelope[BatchProduced])
def produce(batch_id: str, body: BatchProduce, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
