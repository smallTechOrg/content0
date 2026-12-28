"""Calendar themes (api.md › Calendar): a name, an optional pillar and a date range that informs proposals.

Themes force nothing. Each slot records the theme in effect on its local date (``calendar_slot.theme_id``);
creating, changing or deleting a theme updates the slots of the dates it covered and covers.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import select

from content0.calendar.common import brand_for_read, brand_for_write, check_range, theme_on
from content0.contracts.calendar import Theme, ThemeCreate, ThemeUpdate
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import CalendarTheme
from content0.db.session import tenant_session
from content0.errors import NotFound, ValidationFailed
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.settings import local_instant, local_parts, tenant_zone

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def theme_view(row: CalendarTheme) -> Theme:
    return Theme(id=row.id, brand_id=row.brand_id, name=row.name, pillar=row.pillar, starts_on=row.starts_on,
                 ends_on=row.ends_on, notes=row.notes or "", created_at=row.created_at)


def brand_themes(session: Session, brand_id: str, start: dt.date | None = None,
                 end: dt.date | None = None) -> list[CalendarTheme]:
    """The brand's themes overlapping ``start``..``end`` (both included; open ends), by start date."""
    query = select(CalendarTheme).where(CalendarTheme.brand_id == brand_id)
    if start is not None:
        query = query.where(CalendarTheme.ends_on >= start)
    if end is not None:
        query = query.where(CalendarTheme.starts_on <= end)
    return list(session.scalars(query.order_by(CalendarTheme.starts_on, CalendarTheme.ends_on,
                                               CalendarTheme.name, CalendarTheme.id)).all())


def retheme(session: Session, zone: ZoneInfo, brand_id: str, start: dt.date, end: dt.date) -> int:
    """Set ``theme_id`` of the brand's slots on the local dates ``start``..``end`` to the theme in effect.
    Returns how many slots changed."""
    themes = brand_themes(session, brand_id, start, end)
    slots = session.scalars(select(SlotRow).where(
        SlotRow.brand_id == brand_id, SlotRow.starts_at >= local_instant(zone, start, "00:00"),
        SlotRow.starts_at < local_instant(zone, end + dt.timedelta(days=1), "00:00"))).all()
    changed = 0
    for slot in slots:
        wanted = theme_on(themes, local_parts(zone, slot.starts_at)[0])
        if slot.theme_id != wanted:
            slot.theme_id = wanted
            changed += 1
    return changed


def list_themes(ctx: TenantContext, brand_id: str, start: dt.date | None = None,
                end: dt.date | None = None) -> list[Theme]:
    if start is not None and end is not None:
        check_range(start, end)
    with tenant_session(ctx) as session:
        brand_for_read(session, brand_id)
        return [theme_view(row) for row in brand_themes(session, brand_id, start, end)]


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValidationFailed("name: a theme needs a name.")
    return cleaned


def _clean_optional(value: str | None) -> str | None:
    return (value or "").strip() or None


def create_theme(ctx: TenantContext, body: ThemeCreate) -> Theme:
    require_role(ctx, "admin")
    zone = tenant_zone(ctx)
    with tenant_session(ctx) as session:
        brand_for_write(session, body.brand_id)
        row = CalendarTheme(brand_id=body.brand_id, name=_clean_name(body.name), pillar=_clean_optional(body.pillar),
                            starts_on=body.starts_on, ends_on=body.ends_on, notes=(body.notes or "").strip())
        session.add(row)
        session.flush()
        retheme(session, zone, row.brand_id, row.starts_on, row.ends_on)
        return theme_view(row)


def _theme_row(session: Session, theme_id: str) -> CalendarTheme:
    row = session.get(CalendarTheme, theme_id)
    if row is None:
        raise NotFound("This theme does not exist.")
    return row


def update_theme(ctx: TenantContext, theme_id: str, body: ThemeUpdate) -> Theme:
    require_role(ctx, "admin")
    zone = tenant_zone(ctx)
    given = body.model_fields_set
    with tenant_session(ctx) as session:
        row = _theme_row(session, theme_id)
        brand_for_write(session, row.brand_id)
        before = (row.starts_on, row.ends_on)
        if "name" in given and body.name is not None:
            row.name = _clean_name(body.name)
        if "pillar" in given:
            row.pillar = _clean_optional(body.pillar)
        if "notes" in given:
            row.notes = (body.notes or "").strip()
        if "starts_on" in given and body.starts_on is not None:
            row.starts_on = body.starts_on
        if "ends_on" in given and body.ends_on is not None:
            row.ends_on = body.ends_on
        if row.ends_on < row.starts_on:
            raise ValidationFailed("ends_on: the theme would end before it starts.")
        session.flush()
        retheme(session, zone, row.brand_id, min(before[0], row.starts_on), max(before[1], row.ends_on))
        return theme_view(row)


def delete_theme(ctx: TenantContext, theme_id: str) -> None:
    """Delete the theme; its slots keep no reference (another theme in effect takes over)."""
    require_role(ctx, "admin")
    zone = tenant_zone(ctx)
    with tenant_session(ctx) as session:
        row = _theme_row(session, theme_id)
        brand_for_write(session, row.brand_id)
        brand_id, start, end = row.brand_id, row.starts_on, row.ends_on
        session.delete(row)
        session.flush()
        retheme(session, zone, brand_id, start, end)
