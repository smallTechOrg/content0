"""Performance (Phase 4): numbers per post (typed, CSV, a connected MetricsSource) and the summary."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.contracts.api import Envelope
from content0.contracts.performance import CsvImport, CsvImportResult, MetricEntry, PerformanceSummary, PostMetrics
from content0.deps import get_deps
from content0.errors import Conflict
from content0.performance import service
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["performance"])


@router.get("/posts/{post_id}/metrics", response_model=Envelope[PostMetrics])
def get_metrics(post_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.post_metrics(ctx, post_id))


@router.post("/posts/{post_id}/metrics", response_model=Envelope[PostMetrics])
def add_metrics(post_id: str, body: MetricEntry, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.add_metrics(ctx, post_id, body))


@router.post("/performance/import", response_model=Envelope[CsvImportResult])
def import_csv(body: CsvImport, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.import_csv(ctx, body.text))


@router.get("/performance", response_model=Envelope[PerformanceSummary])
def get_summary(brand_id: str | None = None, days: int = Query(90, ge=7, le=730),
                ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.summary(ctx, brand_id, days))


@router.post("/performance/refresh", response_model=Envelope[CsvImportResult])
def refresh(ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    state = get_deps().providers.performance.state(ctx)
    if state.state != "connected":
        raise Conflict("conflict", state.reason)
    return ok(CsvImportResult(imported=service.refresh_from_source(ctx), errors=[]))
