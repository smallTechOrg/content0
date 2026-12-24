"""Scheduled work (A66): the weekly batch, the daily property read and the weekly learning run.

``tick(now)`` decides what is due for every tenant and asks the owning slice to start it, as actor ``system``
with role ``editor`` (architecture.md › Tenancy). It is idempotent: calling it twice in a row starts nothing
the second time, because each kind of work leaves a trace that says it is done (a ``weekly_batch`` row for the
week, ``property.last_read_at``, a recent ``learn_notes`` job).

Who calls it: in ``thread`` job mode the server's sweeper thread, every ``SWEEP_SECONDS`` (``api/app.py``);
from ``POST /internal/tick`` (Cloud Scheduler, Phase 3 P3-E). Never in ``inline`` mode (tests call it directly).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select

from content0.clock import utc_now
from content0.db.models import Brand, CadenceRule, Job, Post, Property, WeeklyBatch
from content0.db.session import tenant_session
from content0.db.system import list_tenants
from content0.errors import AppError, NotBuilt
from content0.logging import get_logger
from content0.tenancy.context import TenantContext, system_context
from content0.tenancy.settings import coming_week, get_tenant_settings, local_now

log = get_logger(__name__)

PROPERTY_REFRESH_AFTER = dt.timedelta(hours=24)
LEARN_EVERY = dt.timedelta(days=7)
READABLE_KINDS = ("website", "blog")
ACTIVE = ("queued", "running")


@dataclass
class TickResult:
    """What one tick started (ids of the jobs) and what it skipped because a slice is not built yet."""

    weekly_batches: list[str] = field(default_factory=list)
    property_reads: list[str] = field(default_factory=list)
    learning: list[str] = field(default_factory=list)
    publications: dict[str, int] = field(default_factory=dict)      # Phase 4: due publications moved on
    metrics: int = 0                                                 # Phase 4: readings from a MetricsSource
    not_built: set[str] = field(default_factory=set)
    errors: int = 0


# --- what is due (pure reads; complete in P2-0) --------------------------------------------------------------

def weekly_run_due(ctx: TenantContext, now: dt.datetime) -> bool:
    """The tenant's weekly run is on and this week's weekday and time (tenant zone) have passed (A49)."""
    run = get_tenant_settings(ctx).weekly_run
    if not run.enabled:
        return False
    local = local_now(ctx, now)
    hour, minute = (int(part) for part in run.time.split(":", 1))
    return (local.weekday(), local.hour, local.minute) >= (run.weekday, hour, minute)


def brands_due_for_batch(ctx: TenantContext, week_start: dt.date) -> list[str]:
    """Active brands with at least one active cadence rule and no batch for ``week_start`` yet."""
    with tenant_session(ctx) as session:
        brands = session.scalars(
            select(Brand.id).where(Brand.archived_at.is_(None), Brand.current_version_id.is_not(None))
            .order_by(Brand.created_at)
        ).all()
        with_cadence = set(session.scalars(select(CadenceRule.brand_id).where(CadenceRule.active.is_(True))))
        batched = set(session.scalars(select(WeeklyBatch.brand_id).where(WeeklyBatch.week_start == week_start)))
    return [brand_id for brand_id in brands if brand_id in with_cadence and brand_id not in batched]


def properties_due_for_read(ctx: TenantContext, now: dt.datetime) -> list[str]:
    """Website and blog properties not read in the last 24 hours and not being read right now."""
    cutoff = now - PROPERTY_REFRESH_AFTER
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(Property.id, Property.last_read_at).join(Brand, Brand.id == Property.brand_id)
            .where(Property.kind.in_(READABLE_KINDS), Brand.archived_at.is_(None)).order_by(Property.created_at)
        ).all()
        reading = set(session.scalars(select(Job.subject_id).where(
            Job.kind == "property_refresh", Job.status.in_(ACTIVE), Job.subject_type == "property")))
    return [row.id for row in rows
            if row.id not in reading and (row.last_read_at is None or row.last_read_at <= cutoff)]


def brands_due_for_learning(ctx: TenantContext, now: dt.datetime) -> list[str]:
    """Active brands with at least one approved post and no ``learn_notes`` job in the last seven days."""
    cutoff = now - LEARN_EVERY
    with tenant_session(ctx) as session:
        with_approvals = session.scalars(
            select(Post.brand_id).join(Brand, Brand.id == Post.brand_id)
            .where(Post.status.in_(("approved", "scheduled", "published")), Brand.archived_at.is_(None)).distinct()
        ).all()
        recent = set(session.scalars(select(Job.subject_id).where(
            Job.kind == "learn_notes", Job.subject_type == "brand", Job.created_at > cutoff)))
    return sorted(brand_id for brand_id in with_approvals if brand_id not in recent)


# --- the tick --------------------------------------------------------------------------------------------------

def _start(result: TickResult, kind: str, starter: Callable[[], str], into: list[str]) -> None:
    """Run one starter; a slice that is not built yet is noted, any other failure is logged and counted."""
    try:
        into.append(starter())
    except NotBuilt:
        result.not_built.add(kind)
    except AppError as exc:
        result.errors += 1
        log.warning("schedule_start_failed", kind=kind, error=exc.code)
    except Exception as exc:  # noqa: BLE001 - one tenant's failure never stops the others
        result.errors += 1
        log.warning("schedule_start_failed", kind=kind, error=type(exc).__name__)


def tick_tenant(tenant: str, now: dt.datetime | None = None) -> TickResult:
    from content0.agent.learning.service import start_learning
    from content0.agent.planning.service import start_weekly_batch
    from content0.properties.service import start_refresh

    now = now or utc_now()
    ctx = system_context(tenant)
    result = TickResult()
    if weekly_run_due(ctx, now):
        week = coming_week(ctx, now)
        for brand_id in brands_due_for_batch(ctx, week):
            _start(result, "weekly_batch",
                   lambda brand_id=brand_id: start_weekly_batch(ctx, brand_id, week, scheduled=True)[1],
                   result.weekly_batches)
    for property_id in properties_due_for_read(ctx, now):
        _start(result, "property_refresh", lambda property_id=property_id: start_refresh(ctx, property_id),
               result.property_reads)
    for brand_id in brands_due_for_learning(ctx, now):
        _start(result, "learn_notes", lambda brand_id=brand_id: start_learning(ctx, brand_id), result.learning)
    _phase4(ctx, now, result)
    return result


def _phase4(ctx: TenantContext, now: dt.datetime, result: TickResult) -> None:
    """Due publications become ready to post (or go to a connected publisher); a connected metrics source is
    asked for numbers once a day. Neither ever stops the rest of the tick."""
    from content0.performance.service import refresh_due
    from content0.properties import service_reader
    from content0.publishing import handoff
    from content0.publishing.service import process_due

    try:
        handoff.sync(ctx, now)                   # A224: cancels, hand-overs, reconciles, polls (webhook fallback)
    except Exception as exc:  # noqa: BLE001
        result.errors += 1
        log.warning("schedule_start_failed", kind="handoff_sync", error=type(exc).__name__)
    for property_id in service_reader.properties_due(ctx, now):     # A227: page posts and numbers, daily
        try:
            service_reader.read_from_service(ctx, property_id, now=now)
        except Exception as exc:  # noqa: BLE001
            result.errors += 1
            log.warning("schedule_start_failed", kind="service_read", error=type(exc).__name__)
    try:
        result.publications = process_due(ctx, now)
    except Exception as exc:  # noqa: BLE001
        result.errors += 1
        log.warning("schedule_start_failed", kind="publish_due", error=type(exc).__name__)
    try:
        result.metrics = refresh_due(ctx, now)
    except Exception as exc:  # noqa: BLE001
        result.errors += 1
        log.warning("schedule_start_failed", kind="performance_refresh", error=type(exc).__name__)


def tick(now: dt.datetime | None = None) -> TickResult:
    """One pass over every tenant. Never raises for one tenant's failure."""
    now = now or utc_now()
    total = TickResult()
    for tenant in list_tenants():
        try:
            result = tick_tenant(tenant, now)
        except Exception as exc:  # noqa: BLE001 - keep the scheduler alive
            log.warning("schedule_tenant_failed", tenant=tenant, error=type(exc).__name__)
            total.errors += 1
            continue
        total.weekly_batches += result.weekly_batches
        total.property_reads += result.property_reads
        total.learning += result.learning
        total.not_built |= result.not_built
        total.errors += result.errors
    if total.weekly_batches or total.property_reads or total.learning or total.errors:
        log.info("schedule_tick", weekly_batches=len(total.weekly_batches), property_reads=len(total.property_reads),
                 learning=len(total.learning), errors=total.errors)
    return total


__all__ = ["TickResult", "brands_due_for_batch", "brands_due_for_learning", "properties_due_for_read", "tick",
           "tick_tenant", "weekly_run_due"]
