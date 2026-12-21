"""Calendar: tenant time zone and weekly run, themes, cadence rules, slots (api.md › Calendar).

Slice P2-0 declares every route with its final path, role and shapes; slice P2-A replaces the bodies
(``content0.calendar``; ``tenancy/settings.py`` already holds the settings helpers).
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.contracts.api import Deleted, Envelope, Page
from content0.contracts.calendar import (
    CadenceRule,
    CadenceRuleCreate,
    CadenceRuleUpdate,
    CalendarSettings,
    CalendarSettingsUpdate,
    CalendarSlot,
    SlotCreate,
    SlotList,
    SlotUpdate,
    Theme,
    ThemeCreate,
    ThemeUpdate,
)
from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["calendar"])

NOT_BUILT = "The calendar"


@router.get("/calendar/settings", response_model=Envelope[CalendarSettings])
def get_settings(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.put("/calendar/settings", response_model=Envelope[CalendarSettings])
def put_settings(body: CalendarSettingsUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/calendar/themes", response_model=Envelope[Page[Theme]])
def list_themes(brand_id: str, from_: dt.date | None = Query(None, alias="from"), to: dt.date | None = None,
                ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/calendar/themes", status_code=201, response_model=Envelope[Theme])
def create_theme(body: ThemeCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/calendar/themes/{theme_id}", response_model=Envelope[Theme])
def update_theme(theme_id: str, body: ThemeUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/calendar/themes/{theme_id}", response_model=Envelope[Deleted])
def delete_theme(theme_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/calendar/cadence", response_model=Envelope[Page[CadenceRule]])
def list_cadence(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/calendar/cadence", status_code=201, response_model=Envelope[CadenceRule])
def create_cadence_rule(body: CadenceRuleCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/calendar/cadence/{rule_id}", response_model=Envelope[CadenceRule])
def update_cadence_rule(rule_id: str, body: CadenceRuleUpdate,
                        ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/calendar/cadence/{rule_id}", response_model=Envelope[Deleted])
def delete_cadence_rule(rule_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.get("/calendar/slots", response_model=Envelope[SlotList])
def list_slots(brand_id: str, from_: dt.date = Query(alias="from"), to: dt.date = Query(),
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.post("/calendar/slots", status_code=201, response_model=Envelope[CalendarSlot])
def create_slot(body: SlotCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.patch("/calendar/slots/{slot_id}", response_model=Envelope[CalendarSlot])
def update_slot(slot_id: str, body: SlotUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)


@router.delete("/calendar/slots/{slot_id}", response_model=Envelope[Deleted])
def delete_slot(slot_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    raise NotBuilt(NOT_BUILT)
