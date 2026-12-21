"""Properties, items, history import, repurposing, coverage and gaps (api.md › Properties). Slice P2-0
declares the routes; slice P2-D replaces the bodies (``content0.properties``).

The two routes without a property id (``coverage``, ``gaps``) are declared first so they are matched before
``/properties/{property_id}``.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.contracts.api import Deleted, Envelope, JobStarted, Page
from content0.contracts.planning import CoverageMatrix
from content0.contracts.properties import (
    CandidatePick,
    CandidatePicked,
    CandidateStatus,
    GapIdeasRequest,
    HistoryImport,
    ImportResult,
    Property,
    PropertyCreate,
    PropertyItem,
    PropertyItemDetail,
    PropertyLinks,
    PropertyUpdate,
    RepurposeCandidate,
    RepurposeRequest,
)
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["properties"])

NOT_BUILT = "Properties"
Limit = Query(20, ge=1, le=50)
Offset = Query(0, ge=0)


@router.get("/properties/coverage", response_model=Envelope[CoverageMatrix])
def coverage(brand_id: str, as_of: dt.date | None = None, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/gaps", status_code=202, response_model=Envelope[JobStarted])
def gap_ideas(body: GapIdeasRequest, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/properties", response_model=Envelope[Page[Property]])
def list_properties(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties", status_code=201, response_model=Envelope[Property])
def create_property(body: PropertyCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/properties/{property_id}", response_model=Envelope[Property])
def get_property(property_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/properties/{property_id}", response_model=Envelope[Property])
def update_property(property_id: str, body: PropertyUpdate,
                    ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/properties/{property_id}", response_model=Envelope[Deleted])
def delete_property(property_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/read", status_code=202, response_model=Envelope[JobStarted])
def read_now(property_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/links", status_code=202, response_model=Envelope[JobStarted])
def read_links(property_id: str, body: PropertyLinks, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/history", response_model=Envelope[ImportResult])
def import_history(property_id: str, body: HistoryImport,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/properties/{property_id}/items", response_model=Envelope[Page[PropertyItem]])
def list_items(property_id: str, q: str | None = Query(None, max_length=200), limit: int = Limit,
               offset: int = Offset, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/properties/{property_id}/items/{item_id}", response_model=Envelope[PropertyItemDetail])
def get_item(property_id: str, item_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/properties/{property_id}/items/{item_id}", response_model=Envelope[Deleted])
def delete_item(property_id: str, item_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/items/{item_id}/repurpose", status_code=202,
             response_model=Envelope[JobStarted])
def repurpose(property_id: str, item_id: str, body: RepurposeRequest,
              ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/properties/{property_id}/items/{item_id}/candidates",
            response_model=Envelope[Page[RepurposeCandidate]])
def list_candidates(property_id: str, item_id: str, status: CandidateStatus | None = None,
                    ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick",
             response_model=Envelope[CandidatePicked])
def pick_candidate(property_id: str, item_id: str, candidate_id: str, body: CandidatePick,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss",
             response_model=Envelope[RepurposeCandidate])
def dismiss_candidate(property_id: str, item_id: str, candidate_id: str,
                      ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
