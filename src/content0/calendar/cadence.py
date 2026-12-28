"""Cadence rules (api.md › Calendar): per brand, which channel posts on which weekday at which local time.

Slots are made from the active rules when a range is read (``slots.ensure_slots``, A65). Changing a rule
deletes its open future slots that nobody has touched (no topic, idea, post or batch), so they are made again from
the changed rule; deleting a rule deletes them for good. Touched slots stay as they are.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import delete, select

from content0.calendar.common import brand_for_read, brand_for_write, current_time
from content0.contracts.calendar import CadenceRule, CadenceRuleCreate, CadenceRuleUpdate
from content0.db.models import CadenceRule as RuleRow
from content0.db.models import CalendarSlot as SlotRow
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound
from content0.tenancy.context import TenantContext, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def rule_view(row: RuleRow) -> CadenceRule:
    return CadenceRule(id=row.id, brand_id=row.brand_id, channel=row.channel, weekday=row.weekday,  # type: ignore[arg-type]
                       time=row.time, format=row.format, pillar=row.pillar, active=row.active)  # type: ignore[arg-type]


def brand_rules(session: Session, brand_id: str, *, active_only: bool = False) -> list[RuleRow]:
    query = select(RuleRow).where(RuleRow.brand_id == brand_id)
    if active_only:
        query = query.where(RuleRow.active.is_(True))
    return list(session.scalars(query.order_by(RuleRow.weekday, RuleRow.time, RuleRow.channel, RuleRow.id)).all())


def list_rules(ctx: TenantContext, brand_id: str) -> list[CadenceRule]:
    """Every rule of the brand (inactive ones too), by weekday and time."""
    with tenant_session(ctx) as session:
        brand_for_read(session, brand_id)
        return [rule_view(row) for row in brand_rules(session, brand_id)]


def _check_unique(session: Session, brand_id: str, channel: str, weekday: int, time: str,
                  rule_id: str | None = None) -> None:
    """One rule per channel, weekday and time (A72): a second one would make the same slot twice."""
    query = select(RuleRow.id).where(RuleRow.brand_id == brand_id, RuleRow.channel == channel,
                                     RuleRow.weekday == weekday, RuleRow.time == time)
    if rule_id is not None:
        query = query.where(RuleRow.id != rule_id)
    if session.scalar(query.limit(1)) is not None:
        raise Conflict(message="This brand already has a rule for this channel, weekday and time.",
                       hint="Change or delete the existing rule instead.")


def _clean_pillar(value: str | None) -> str | None:
    return (value or "").strip() or None


def create_rule(ctx: TenantContext, body: CadenceRuleCreate) -> CadenceRule:
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        brand_for_write(session, body.brand_id)
        _check_unique(session, body.brand_id, body.channel, body.weekday, body.time)
        row = RuleRow(brand_id=body.brand_id, channel=body.channel, weekday=body.weekday, time=body.time,
                      format=body.format, pillar=_clean_pillar(body.pillar), active=True)
        session.add(row)
        session.flush()
        return rule_view(row)


def _rule_row(session: Session, rule_id: str) -> RuleRow:
    row = session.get(RuleRow, rule_id)
    if row is None:
        raise NotFound("This cadence rule does not exist.")
    return row


def _drop_untouched_future_slots(session: Session, rule_id: str) -> int:
    """Delete the rule's open future slots without a topic, idea, post or batch. Returns how many."""
    result = session.execute(delete(SlotRow).where(
        SlotRow.cadence_rule_id == rule_id, SlotRow.status == "open", SlotRow.starts_at >= current_time(),
        SlotRow.topic.is_(None), SlotRow.idea_id.is_(None), SlotRow.post_id.is_(None), SlotRow.batch_id.is_(None),
    ).execution_options(synchronize_session=False))
    return int(getattr(result, "rowcount", 0) or 0)


def update_rule(ctx: TenantContext, rule_id: str, body: CadenceRuleUpdate) -> CadenceRule:
    require_role(ctx, "admin")
    given = body.model_fields_set
    with tenant_session(ctx) as session:
        row = _rule_row(session, rule_id)
        brand_for_write(session, row.brand_id)
        for field in ("channel", "weekday", "time", "format", "active"):
            value = getattr(body, field)
            if field in given and value is not None:
                setattr(row, field, value)
        if "pillar" in given:
            row.pillar = _clean_pillar(body.pillar)
        _check_unique(session, row.brand_id, row.channel, row.weekday, row.time, row.id)
        session.flush()
        _drop_untouched_future_slots(session, row.id)
        return rule_view(row)


def delete_rule(ctx: TenantContext, rule_id: str) -> None:
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        row = _rule_row(session, rule_id)
        brand_for_write(session, row.brand_id)
        _drop_untouched_future_slots(session, row.id)
        session.delete(row)
