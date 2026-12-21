"""The idea backlog (api.md › Ideas). Slice P2-0 declares the routes; slice P2-A replaces the bodies."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.contracts.api import Deleted, Envelope, Page
from content0.contracts.calendar import Idea, IdeaCreate, IdeaSource, IdeaStatus, IdeaUpdate
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["calendar"])

NOT_BUILT = "The idea backlog"


@router.get("/ideas", response_model=Envelope[Page[Idea]])
def list_ideas(brand_id: str, status: IdeaStatus | None = None, source: IdeaSource | None = None,
               pinned: bool | None = None, q: str | None = Query(None, max_length=200),
               limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/ideas", status_code=201, response_model=Envelope[Idea])
def create_idea(body: IdeaCreate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/ideas/{idea_id}", response_model=Envelope[Idea])
def get_idea(idea_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/ideas/{idea_id}", response_model=Envelope[Idea])
def update_idea(idea_id: str, body: IdeaUpdate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/ideas/{idea_id}", response_model=Envelope[Deleted])
def delete_idea(idea_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
