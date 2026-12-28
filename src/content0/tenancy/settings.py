"""Tenant settings (A63): the time zone and the weekly run, and the date arithmetic every Phase 2 slice
shares (weeks start on Monday in the tenant's time zone, A49).

``tenant.settings`` is read and written only here (through ``db/system.py``); everything else asks these
functions. Complete in slice P2-0.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import ValidationError

from content0.clock import utc_now
from content0.contracts.calendar import CalendarSettings, CalendarSettingsUpdate, TenantSettings
from content0.db.system import read_tenant_settings, write_tenant_settings
from content0.errors import ValidationFailed
from content0.logging import get_logger
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

UTC_NAME = "UTC"


def _parse(raw: dict) -> TenantSettings:
    known = {key: value for key, value in raw.items() if key in TenantSettings.model_fields}
    try:
        return TenantSettings.model_validate(known)
    except ValidationError:
        log.warning("tenant_settings_unreadable")
        return TenantSettings(timezone=known.get("timezone") if isinstance(known.get("timezone"), str) else None)


def get_tenant_settings(ctx: TenantContext) -> TenantSettings:
    return _parse(read_tenant_settings(ctx.tenant))


def is_known_zone(name: str) -> bool:
    if name == UTC_NAME:
        return True
    if name not in available_timezones():
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def update_tenant_settings(ctx: TenantContext, update: CalendarSettingsUpdate) -> TenantSettings:
    """Admin only. Fields left out stay as they are. An unknown zone is a ``ValidationFailed``."""
    require_role(ctx, "admin")
    if update.timezone is not None and not is_known_zone(update.timezone):
        raise ValidationFailed(f"timezone: {update.timezone!r} is not a known time zone (for example "
                               "Europe/Berlin).")
    raw = read_tenant_settings(ctx.tenant)
    current = _parse(raw)
    changed = current.model_copy(update={
        **({"timezone": update.timezone} if update.timezone is not None else {}),
        **({"weekly_run": update.weekly_run} if update.weekly_run is not None else {}),
    })
    write_tenant_settings(ctx.tenant, {**raw, **changed.model_dump(mode="json")})
    return changed


def calendar_settings(ctx: TenantContext) -> CalendarSettings:
    current = get_tenant_settings(ctx)
    return CalendarSettings(timezone=current.timezone, effective_timezone=current.timezone or UTC_NAME,
                            weekly_run=current.weekly_run)


def tenant_zone(ctx: TenantContext) -> ZoneInfo:
    """The tenant's zone; UTC until an admin sets one."""
    name = get_tenant_settings(ctx).timezone
    if name and is_known_zone(name):
        return ZoneInfo(name)
    return ZoneInfo(UTC_NAME)


def local_now(ctx: TenantContext, now: dt.datetime | None = None) -> dt.datetime:
    return (now or utc_now()).astimezone(tenant_zone(ctx))


def local_today(ctx: TenantContext, now: dt.datetime | None = None) -> dt.date:
    return local_now(ctx, now).date()


def week_start_of(day: dt.date) -> dt.date:
    """The Monday of the week ``day`` is in (A49)."""
    return day - dt.timedelta(days=day.weekday())


def coming_week(ctx: TenantContext, now: dt.datetime | None = None) -> dt.date:
    """The Monday of the week after the current one, in the tenant's zone: what "next week" means."""
    return week_start_of(local_today(ctx, now)) + dt.timedelta(days=7)


def local_instant(zone: ZoneInfo, day: dt.date, hhmm: str) -> dt.datetime:
    """``day`` at ``HH:MM`` in ``zone`` as a UTC instant. A time skipped by a clock change moves forward."""
    hour, minute = (int(part) for part in hhmm.split(":", 1))
    local = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=zone)
    return local.astimezone(dt.UTC)


def local_parts(zone: ZoneInfo, instant: dt.datetime) -> tuple[dt.date, str]:
    """(date, "HH:MM") of a UTC instant in ``zone``."""
    local = instant.astimezone(zone)
    return local.date(), f"{local.hour:02d}:{local.minute:02d}"
