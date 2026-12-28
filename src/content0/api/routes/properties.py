"""Properties, items, history import, repurposing, coverage and gaps (api.md › Properties). Slice P2-D;
the work is in ``content0.properties``.

The two routes without a property id (``coverage``, ``gaps``) are declared first so they are matched before
``/properties/{property_id}``.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.contracts.api import Deleted, Envelope, JobStarted, Page
from content0.contracts.planning import CoverageMatrix
from content0.contracts.properties import (
    CandidatePick,
    CandidatePicked,
    CandidateStatus,
    GapIdeasRequest,
    HistoryImport,
    ImportResult,
    ItemDate,
    LinkedInExportResult,
    Property,
    PropertyCreate,
    PropertyItem,
    PropertyItemDetail,
    PropertyLinks,
    PropertyUpdate,
    RepurposeCandidate,
    RepurposeRequest,
)
from content0.properties import service
from content0.properties.coverage import compute_coverage
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_editor, require_viewer

router = APIRouter(tags=["properties"])

Limit = Query(20, ge=1, le=50)
Offset = Query(0, ge=0)


@router.get("/properties/coverage", response_model=Envelope[CoverageMatrix])
def coverage(brand_id: str, as_of: dt.date | None = None, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(compute_coverage(ctx, brand_id, as_of))


@router.post("/properties/gaps", status_code=202, response_model=Envelope[JobStarted])
def gap_ideas(body: GapIdeasRequest, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.start_gap_ideas(ctx, body)), status=202)


@router.get("/properties", response_model=Envelope[Page[Property]])
def list_properties(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(service.list_properties(ctx, brand_id))


@router.post("/properties", status_code=201, response_model=Envelope[Property])
def create_property(body: PropertyCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.create_property(ctx, body), status=201)


@router.get("/properties/{property_id}", response_model=Envelope[Property])
def get_property(property_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_property(ctx, property_id))


@router.patch("/properties/{property_id}", response_model=Envelope[Property])
def update_property(property_id: str, body: PropertyUpdate,
                    ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.update_property(ctx, property_id, body))


@router.delete("/properties/{property_id}", response_model=Envelope[Deleted])
def delete_property(property_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    service.delete_property(ctx, property_id)
    return ok(Deleted())


@router.post("/properties/{property_id}/read", status_code=202, response_model=Envelope[JobStarted])
def read_now(property_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.start_refresh(ctx, property_id)), status=202)


@router.post("/properties/{property_id}/links", status_code=202, response_model=Envelope[JobStarted])
def read_links(property_id: str, body: PropertyLinks, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.read_links(ctx, property_id, body.urls)), status=202)


@router.post("/properties/linkedin-export", response_model=Envelope[LinkedInExportResult])
async def import_linkedin_export(file: UploadFile = File(...), property_id: str = Form("", max_length=40),
                                 brand_id: str = Form("", max_length=40), page_url: str = Form("", max_length=2000),
                                 ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """P4-X: the page's Analytics -> Content -> Export file (XLS, XLSX or CSV) into a LinkedIn property; with no
    ``property_id`` a LinkedIn property is made for ``brand_id``."""
    data = await file.read()
    return ok(service.import_linkedin_export(ctx, data, file.filename or "export", property_id=property_id or None,
                                             brand_id=brand_id or None, page_url=page_url or None))


@router.post("/properties/{property_id}/read-linkedin", response_model=Envelope[ImportResult])
def read_linkedin_page(property_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """P4-L: the connected LinkedIn page's recent posts as this property's history."""
    return ok(service.import_linkedin_page(ctx, property_id))


@router.post("/properties/{property_id}/history", response_model=Envelope[ImportResult])
def import_history(property_id: str, body: HistoryImport,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.import_history(ctx, property_id, body))


@router.get("/properties/{property_id}/items", response_model=Envelope[Page[PropertyItem]])
def list_items(property_id: str, q: str | None = Query(None, max_length=200), limit: int = Limit,
               offset: int = Offset, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_items(ctx, property_id, q, limit, offset)
    return page(items, total)


@router.get("/properties/{property_id}/items/{item_id}", response_model=Envelope[PropertyItemDetail])
def get_item(property_id: str, item_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(service.get_item(ctx, property_id, item_id))


@router.patch("/properties/{property_id}/items/{item_id}", response_model=Envelope[PropertyItem])
def set_item_date(property_id: str, item_id: str, body: ItemDate,
                  ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.set_item_date(ctx, property_id, item_id, body.published_at))


@router.delete("/properties/{property_id}/items/{item_id}", response_model=Envelope[Deleted])
def delete_item(property_id: str, item_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    service.delete_item(ctx, property_id, item_id)
    return ok(Deleted())


@router.post("/properties/{property_id}/items/{item_id}/repurpose", status_code=202,
             response_model=Envelope[JobStarted])
def repurpose(property_id: str, item_id: str, body: RepurposeRequest,
              ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(JobStarted(job_id=service.start_repurpose(ctx, property_id, item_id, body)), status=202)


@router.get("/properties/{property_id}/items/{item_id}/candidates",
            response_model=Envelope[Page[RepurposeCandidate]])
def list_candidates(property_id: str, item_id: str, status: CandidateStatus | None = None,
                    ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(service.list_candidates(ctx, property_id, item_id, status))


@router.post("/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick",
             response_model=Envelope[CandidatePicked])
def pick_candidate(property_id: str, item_id: str, candidate_id: str, body: CandidatePick,
                   ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.pick_candidate(ctx, property_id, item_id, candidate_id, body))


@router.post("/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss",
             response_model=Envelope[RepurposeCandidate])
def dismiss_candidate(property_id: str, item_id: str, candidate_id: str,
                      ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(service.dismiss_candidate(ctx, property_id, item_id, candidate_id))
