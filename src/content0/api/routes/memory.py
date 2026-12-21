"""Learned brand notes (api.md › Brand memory). Slice P2-0 declares the routes; slice P2-E replaces the
bodies (``content0.agent.learning``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from content0.contracts.api import Deleted, Envelope, JobStarted, Page
from content0.contracts.memory import MemoryKind, MemoryNote, MemoryNoteUpdate
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["brands"])

NOT_BUILT = "Learned notes"


@router.get("/brands/{brand_id}/memory", response_model=Envelope[Page[MemoryNote]])
def list_notes(brand_id: str, kind: MemoryKind | None = None, enabled: bool | None = None,
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/brands/{brand_id}/memory/{note_id}", response_model=Envelope[MemoryNote])
def update_note(brand_id: str, note_id: str, body: MemoryNoteUpdate,
                ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/brands/{brand_id}/memory/{note_id}", response_model=Envelope[Deleted])
def delete_note(brand_id: str, note_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/brands/{brand_id}/memory/learn", status_code=202, response_model=Envelope[JobStarted])
def learn_now(brand_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
