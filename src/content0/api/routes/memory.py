"""Learned brand notes (api.md › Brand memory). Slice P2-0 declared the routes; slice P2-E filled in the
bodies (``content0.agent.learning``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.agent.learning import service
from content0.api.envelope import ok, page
from content0.contracts.api import Deleted, Envelope, JobStarted, Page
from content0.contracts.memory import MemoryKind, MemoryNote, MemoryNoteUpdate
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["brands"])


@router.get("/brands/{brand_id}/memory", response_model=Envelope[Page[MemoryNote]])
def list_notes(brand_id: str, kind: MemoryKind | None = None, enabled: bool | None = None,
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = service.list_notes(ctx, brand_id, kind, enabled)
    return page(items, total)


@router.patch("/brands/{brand_id}/memory/{note_id}", response_model=Envelope[MemoryNote])
def update_note(brand_id: str, note_id: str, body: MemoryNoteUpdate,
                ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(service.update_note(ctx, brand_id, note_id, body))


@router.delete("/brands/{brand_id}/memory/{note_id}", response_model=Envelope[Deleted])
def delete_note(brand_id: str, note_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    service.delete_note(ctx, brand_id, note_id)
    return ok(Deleted())


@router.post("/brands/{brand_id}/memory/learn", status_code=202, response_model=Envelope[JobStarted])
def learn_now(brand_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(JobStarted(job_id=service.start_learning(ctx, brand_id)), status=202)
