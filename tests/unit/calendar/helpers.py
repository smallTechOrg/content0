"""Shared set-up of the calendar tests: a brand, a fixed "now", a tenant zone, a post row."""

from __future__ import annotations

import datetime as dt

import pytest

from content0.calendar import common
from content0.contracts.calendar import CadenceRuleCreate, CalendarSettingsUpdate
from content0.db import models
from content0.db.session import tenant_session
from content0.tenancy import settings as tenant_settings
from content0.tenancy.context import TenantContext

# Wednesday 2027-03-17, 12:00 UTC. The coming week (Mon 22 - Sun 28 March) holds Europe's change to summer
# time on Sunday 28 March 2027 (02:00 CET -> 03:00 CEST).
NOW = dt.datetime(2027, 3, 17, 12, 0, tzinfo=dt.UTC)
DST_WEEK = dt.date(2027, 3, 22)


def fix_now(monkeypatch: pytest.MonkeyPatch, now: dt.datetime = NOW) -> None:
    monkeypatch.setattr(common, "utc_now", lambda: now)


def set_zone(ctx: TenantContext, zone: str) -> None:
    tenant_settings.update_tenant_settings(ctx, CalendarSettingsUpdate(timezone=zone))


def make_brand(ctx: TenantContext, name: str = "Example Co", *, archived: bool = False) -> str:
    with tenant_session(ctx) as session:
        brand = models.Brand(name=name, status="active",
                             archived_at=dt.datetime(2027, 1, 1, tzinfo=dt.UTC) if archived else None)
        session.add(brand)
        session.flush()
        return brand.id


def make_post(ctx: TenantContext, brand_id: str, *, status: str = "draft", idea_id: str | None = None) -> str:
    with tenant_session(ctx) as session:
        post = models.Post(brand_id=brand_id, title="A post", topic="A topic", format="image", channels=["x"],
                           direction={}, status=status, idea_id=idea_id)
        session.add(post)
        session.flush()
        return post.id


def set_post_status(ctx: TenantContext, post_id: str, status: str) -> None:
    with tenant_session(ctx) as session:
        session.get(models.Post, post_id).status = status


def two_linkedin_seven_x(brand_id: str) -> list[CadenceRuleCreate]:
    """Two LinkedIn posts a week (Tuesday and Thursday 09:00) and one X post every day at 12:30."""
    rules = [CadenceRuleCreate(brand_id=brand_id, channel="linkedin", weekday=day, time="09:00", pillar="Proof")
             for day in (1, 3)]
    rules += [CadenceRuleCreate(brand_id=brand_id, channel="x", weekday=day, time="12:30") for day in range(7)]
    return rules
