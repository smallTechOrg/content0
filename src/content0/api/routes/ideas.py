"""The idea backlog (api.md › Ideas). Slice P2-0 declared the routes; slice P2-A filled in the bodies."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.calendar import ideas
from content0.contracts.api import Deleted, Envelope, Page
from content0.contracts.calendar import Idea, IdeaCreate, IdeaSource, IdeaStatus, IdeaUpdate
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor, require_viewer

router = APIRouter(tags=["calendar"])


@router.get("/ideas", response_model=Envelope[Page[Idea]])
def list_ideas(brand_id: str, status: IdeaStatus | None = None, source: IdeaSource | None = None,
               pinned: bool | None = None, q: str | None = Query(None, max_length=200),
               limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    items, total = ideas.list_ideas(ctx, brand_id, status=status, source=source, pinned=pinned, q=q,
                                    limit=limit, offset=offset)
    return page(items, total)


@router.post("/ideas", status_code=201, response_model=Envelope[Idea])
def create_idea(body: IdeaCreate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(ideas.create_idea(ctx, body), status=201)


@router.get("/ideas/{idea_id}", response_model=Envelope[Idea])
def get_idea(idea_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(ideas.get_idea(ctx, idea_id))


@router.patch("/ideas/{idea_id}", response_model=Envelope[Idea])
def update_idea(idea_id: str, body: IdeaUpdate, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(ideas.update_idea(ctx, idea_id, body))


@router.delete("/ideas/{idea_id}", response_model=Envelope[Deleted])
def delete_idea(idea_id: str, ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    ideas.delete_idea(ctx, idea_id)
    return ok(Deleted())
