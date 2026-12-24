"""Extraction and proposals (api.md). Mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.brands import extract
from content0.contracts.api import Envelope, ExtractRequest, JobStarted, Proposal
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["extraction"])


@router.post("/brands/{brand_id}/extract", status_code=202, response_model=Envelope[JobStarted])
def start_extraction(brand_id: str, body: ExtractRequest | None = Body(default=None),
                     ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    source_ids = body.source_ids if body is not None else None
    return ok(extract.start_extraction(ctx, brand_id, source_ids), status=202)


@router.get("/brands/{brand_id}/proposals/latest", response_model=Envelope[Proposal])
def latest_proposal(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(extract.latest_proposal(ctx, brand_id))


@router.get("/brands/{brand_id}/proposals/{proposal_id}", response_model=Envelope[Proposal])
def get_proposal(brand_id: str, proposal_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(extract.get_proposal(ctx, brand_id, proposal_id))


@router.post("/brands/{brand_id}/proposals/{proposal_id}/discard", response_model=Envelope[Proposal])
def discard_proposal(brand_id: str, proposal_id: str,
                     ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(extract.discard_proposal(ctx, brand_id, proposal_id))
