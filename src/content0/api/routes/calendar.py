"""Calendar: tenant time zone and weekly run, themes, cadence rules, slots (api.md › Calendar).

Slice P2-0 declared every route with its final path, role and shapes; slice P2-A filled in the bodies
(``content0.calendar``; the settings live in ``tenancy/settings.py``).
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from content0.api.envelope import ok, page
from content0.calendar import cadence, entries, slots, themes
from content0.calendar import lineup as lined_up
from content0.contracts.api import Deleted, Envelope, Page
from content0.contracts.calendar import (
    CadenceRule,
    CadenceRuleCreate,
    CadenceRuleUpdate,
    CalendarEntries,
    CalendarSettings,
    CalendarSettingsUpdate,
    CalendarSlot,
    Lineup,
    SlotCreate,
    SlotList,
    SlotUpdate,
    Theme,
    ThemeCreate,
    ThemeUpdate,
)
from content0.tenancy import settings as tenant_settings
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_admin, require_viewer

router = APIRouter(tags=["calendar"])


@router.get("/calendar/settings", response_model=Envelope[CalendarSettings])
def get_settings(ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(tenant_settings.calendar_settings(ctx))


@router.put("/calendar/settings", response_model=Envelope[CalendarSettings])
def put_settings(body: CalendarSettingsUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    tenant_settings.update_tenant_settings(ctx, body)
    return ok(tenant_settings.calendar_settings(ctx))


@router.get("/calendar/themes", response_model=Envelope[Page[Theme]])
def list_themes(brand_id: str, from_: dt.date | None = Query(None, alias="from"), to: dt.date | None = None,
                ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(themes.list_themes(ctx, brand_id, from_, to))


@router.post("/calendar/themes", status_code=201, response_model=Envelope[Theme])
def create_theme(body: ThemeCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(themes.create_theme(ctx, body), status=201)


@router.patch("/calendar/themes/{theme_id}", response_model=Envelope[Theme])
def update_theme(theme_id: str, body: ThemeUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(themes.update_theme(ctx, theme_id, body))


@router.delete("/calendar/themes/{theme_id}", response_model=Envelope[Deleted])
def delete_theme(theme_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    themes.delete_theme(ctx, theme_id)
    return ok(Deleted())


@router.get("/calendar/cadence", response_model=Envelope[Page[CadenceRule]])
def list_cadence(brand_id: str, ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return page(cadence.list_rules(ctx, brand_id))


@router.post("/calendar/cadence", status_code=201, response_model=Envelope[CadenceRule])
def create_cadence_rule(body: CadenceRuleCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(cadence.create_rule(ctx, body), status=201)


@router.patch("/calendar/cadence/{rule_id}", response_model=Envelope[CadenceRule])
def update_cadence_rule(rule_id: str, body: CadenceRuleUpdate,
                        ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(cadence.update_rule(ctx, rule_id, body))


@router.delete("/calendar/cadence/{rule_id}", response_model=Envelope[Deleted])
def delete_cadence_rule(rule_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    cadence.delete_rule(ctx, rule_id)
    return ok(Deleted())


@router.get("/calendar/slots", response_model=Envelope[SlotList])
def list_slots(brand_id: str, from_: dt.date = Query(alias="from"), to: dt.date = Query(),
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    return ok(slots.list_slots(ctx, brand_id, from_, to))


@router.get("/calendar/entries", response_model=Envelope[CalendarEntries])
def list_entries(brand_id: str, from_: dt.date = Query(alias="from"), to: dt.date = Query(),
                 ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    """A230: the range's slots plus the posts already on the brand's pages and those scheduled outside content0."""
    return ok(entries.calendar_entries(ctx, brand_id, from_, to))


@router.get("/calendar/lineup", response_model=Envelope[Lineup])
def get_lineup(brand_id: str, free: int = Query(10, ge=0, le=lined_up.MAX_FREE),
               ctx: TenantContext = Depends(require_viewer)) -> JSONResponse:
    """A235: what is scheduled and until when, what waits, and the next ``free`` free days."""
    return ok(lined_up.lineup(ctx, brand_id, free))


@router.post("/calendar/slots", status_code=201, response_model=Envelope[CalendarSlot])
def create_slot(body: SlotCreate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(slots.create_slot(ctx, body), status=201)


@router.patch("/calendar/slots/{slot_id}", response_model=Envelope[CalendarSlot])
def update_slot(slot_id: str, body: SlotUpdate, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    return ok(slots.update_slot(ctx, slot_id, body))


@router.delete("/calendar/slots/{slot_id}", response_model=Envelope[Deleted])
def delete_slot(slot_id: str, ctx: TenantContext = Depends(require_admin)) -> JSONResponse:
    slots.delete_slot(ctx, slot_id)
    return ok(Deleted())
