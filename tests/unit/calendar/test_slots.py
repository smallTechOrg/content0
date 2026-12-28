"""Slots from the cadence (A65), by hand, and the post status they show; themes on slots; cadence changes."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from content0.calendar import cadence, slots, themes
from content0.contracts.calendar import (
    CadenceRuleCreate,
    CadenceRuleUpdate,
    SlotCreate,
    SlotUpdate,
    ThemeCreate,
    ThemeUpdate,
)
from content0.contracts.production import Direction
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.tenancy.context import TenantContext
from tests.unit.calendar.helpers import (
    DST_WEEK,
    fix_now,
    make_brand,
    make_post,
    set_post_status,
    set_zone,
    two_linkedin_seven_x,
)

SUNDAY = DST_WEEK + dt.timedelta(days=6)


def _utc(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.UTC)


@pytest.fixture
def berlin(alpha: TenantContext, monkeypatch: pytest.MonkeyPatch) -> str:
    """Alpha in Europe/Berlin on Wednesday 17 March 2027 with a brand of 2 LinkedIn + 7 X slots a week."""
    fix_now(monkeypatch)
    set_zone(alpha, "Europe/Berlin")
    brand_id = make_brand(alpha)
    for rule in two_linkedin_seven_x(brand_id):
        cadence.create_rule(alpha, rule)
    return brand_id


def test_two_linkedin_and_seven_x_rules_make_nine_open_slots_at_local_times_across_the_clock_change(
        alpha: TenantContext, berlin: str) -> None:
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 9
    week = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)
    assert len(week) == 9 and {slot.status for slot in week} == {"open"}
    assert {slot.origin for slot in week} == {"cadence"}
    linkedin = [slot for slot in week if slot.channel == "linkedin"]
    x = [slot for slot in week if slot.channel == "x"]
    assert [(s.local_date, s.local_time, s.pillar) for s in linkedin] == [
        (dt.date(2027, 3, 23), "09:00", "Proof"), (dt.date(2027, 3, 25), "09:00", "Proof")]
    assert [s.local_date for s in x] == [DST_WEEK + dt.timedelta(days=n) for n in range(7)]
    assert {s.local_time for s in x} == {"12:30"}
    # winter time (UTC+1) on Monday to Saturday, summer time (UTC+2) on Sunday 28 March
    assert linkedin[0].starts_at == _utc(2027, 3, 23, 8, 0)
    assert x[0].starts_at == _utc(2027, 3, 22, 11, 30) and x[-1].starts_at == _utc(2027, 3, 28, 10, 30)
    # idempotent: a second read makes nothing new
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 0
    assert len(slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)) == 9


def test_a_time_skipped_by_the_clock_change_moves_forward(alpha: TenantContext, berlin: str) -> None:
    cadence.create_rule(alpha, CadenceRuleCreate(brand_id=berlin, channel="instagram", weekday=6, time="02:30"))
    slots.ensure_slots(alpha, berlin, SUNDAY, SUNDAY)
    [night] = [slot for slot in slots.slot_views(alpha, berlin, SUNDAY, SUNDAY) if slot.channel == "instagram"]
    assert (night.local_date, night.local_time, night.starts_at) == (SUNDAY, "03:30", _utc(2027, 3, 28, 1, 30))


def test_days_already_past_get_no_new_slots_and_a_range_reads_only_its_own_slots(
        alpha: TenantContext, berlin: str, monkeypatch: pytest.MonkeyPatch) -> None:
    fix_now(monkeypatch, _utc(2027, 3, 24, 12, 0))                  # Wednesday of the week itself
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 6   # Wed to Sun: 5 X + Thursday's LinkedIn
    listed = slots.list_slots(alpha, berlin, dt.date(2027, 3, 25), dt.date(2027, 3, 25))
    assert listed.timezone == "Europe/Berlin" and listed.total == 2
    assert {slot.local_date for slot in listed.items} == {dt.date(2027, 3, 25)}


def test_a_range_longer_than_62_days_or_reversed_is_refused(alpha: TenantContext, berlin: str) -> None:
    with pytest.raises(ValidationFailed):
        slots.list_slots(alpha, berlin, DST_WEEK, DST_WEEK + dt.timedelta(days=62))
    with pytest.raises(ValidationFailed):
        slots.list_slots(alpha, berlin, SUNDAY, DST_WEEK)
    assert slots.list_slots(alpha, berlin, DST_WEEK, DST_WEEK + dt.timedelta(days=61)).total > 0
    with pytest.raises(NotFound):
        slots.list_slots(alpha, "br_none", DST_WEEK, SUNDAY)


def test_an_inactive_rule_makes_no_slots_and_an_archived_brand_gets_none(
        alpha: TenantContext, berlin: str) -> None:
    for rule in cadence.list_rules(alpha, berlin):
        cadence.update_rule(alpha, rule.id, CadenceRuleUpdate(active=False))
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 0
    archived = make_brand(alpha, "Old Co", archived=True)
    assert slots.ensure_slots(alpha, archived, DST_WEEK, SUNDAY) == 0


def test_a_duplicate_cadence_rule_is_a_conflict(alpha: TenantContext, berlin: str) -> None:
    with pytest.raises(Conflict):
        cadence.create_rule(alpha, CadenceRuleCreate(brand_id=berlin, channel="x", weekday=0, time="12:30"))
    tuesday_x = next(rule for rule in cadence.list_rules(alpha, berlin) if rule.channel == "x" and rule.weekday == 1)
    with pytest.raises(Conflict):
        cadence.update_rule(alpha, tuesday_x.id, CadenceRuleUpdate(weekday=0))
    # the same channel at another time is a second slot that day, not a duplicate
    cadence.create_rule(alpha, CadenceRuleCreate(brand_id=berlin, channel="x", weekday=0, time="17:00"))
    assert len(cadence.list_rules(alpha, berlin)) == 10
    ordered = [(rule.weekday, rule.time) for rule in cadence.list_rules(alpha, berlin)]
    assert ordered == sorted(ordered)


def test_changing_a_rule_remakes_its_untouched_future_slots_and_keeps_the_touched_ones(
        alpha: TenantContext, berlin: str) -> None:
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    tuesday, thursday = [s for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY) if s.channel == "linkedin"]
    slots.update_slot(alpha, thursday.id, SlotUpdate(topic="Our launch story"))
    thursday_rule = next(r for r in cadence.list_rules(alpha, berlin) if r.channel == "linkedin" and r.weekday == 3)
    cadence.update_rule(alpha, thursday_rule.id, CadenceRuleUpdate(time="15:00"))
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    linkedin = [(s.local_date, s.local_time, s.topic) for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)
                if s.channel == "linkedin"]
    assert linkedin == [(dt.date(2027, 3, 23), "09:00", None), (dt.date(2027, 3, 25), "09:00", "Our launch story"),
                        (dt.date(2027, 3, 25), "15:00", None)]
    assert tuesday.id in {s.id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)}


def test_deleting_a_rule_removes_its_open_future_slots(alpha: TenantContext, berlin: str) -> None:
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    x_rules = [r for r in cadence.list_rules(alpha, berlin) if r.channel == "x"]
    for rule in x_rules:
        cadence.delete_rule(alpha, rule.id)
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 0
    assert [s.channel for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)] == ["linkedin", "linkedin"]
    with pytest.raises(NotFound):
        cadence.delete_rule(alpha, x_rules[0].id)


def test_a_removed_cadence_slot_is_never_made_again_and_a_manual_slot_is_deleted(
        alpha: TenantContext, berlin: str) -> None:
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    first = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)[0]
    slots.delete_slot(alpha, first.id)
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY) == 0
    assert first.id not in {s.id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)}
    with tenant_session(alpha) as session:
        assert session.get(models.CalendarSlot, first.id).status == "removed"
    with pytest.raises(NotFound):
        slots.update_slot(alpha, first.id, SlotUpdate(topic="Back again"))

    manual = slots.create_slot(alpha, SlotCreate(brand_id=berlin, date=dt.date(2027, 3, 24), time="17:15",
                                                 channel="instagram", topic="Behind the scenes"))
    assert (manual.origin, manual.status, manual.local_time, manual.topic) == ("manual", "open", "17:15",
                                                                               "Behind the scenes")
    slots.delete_slot(alpha, manual.id)
    with tenant_session(alpha) as session:
        assert session.get(models.CalendarSlot, manual.id) is None


def test_a_manual_slot_on_a_taken_moment_is_a_conflict_and_the_cadence_does_not_double_it(
        alpha: TenantContext, berlin: str) -> None:
    manual = slots.create_slot(alpha, SlotCreate(brand_id=berlin, date=DST_WEEK, time="12:30", channel="x"))
    assert slots.ensure_slots(alpha, berlin, DST_WEEK, DST_WEEK) == 0          # Monday's X slot is the manual one
    assert [s.id for s in slots.slot_views(alpha, berlin, DST_WEEK, DST_WEEK)] == [manual.id]
    with pytest.raises(Conflict):
        slots.create_slot(alpha, SlotCreate(brand_id=berlin, date=DST_WEEK, time="12:30", channel="x"))
    with pytest.raises(NotFound):
        slots.create_slot(alpha, SlotCreate(brand_id=berlin, date=DST_WEEK, time="13:00", channel="x",
                                            idea_id="idea_none"))


def test_a_slot_shows_its_post_status_and_cannot_be_edited_or_removed_once_it_has_a_post(
        alpha: TenantContext, berlin: str) -> None:
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    slot = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)[0]
    post_id = make_post(alpha, berlin)
    linked = slots.update_slot(alpha, slot.id, SlotUpdate(post_id=post_id))
    assert (linked.status, linked.post_id, linked.post_status) == ("produced", post_id, "draft")
    set_post_status(alpha, post_id, "in_review")
    shown = next(s for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY) if s.id == slot.id)
    assert (shown.status, shown.post_status) == ("produced", "in_review")
    with pytest.raises(Conflict):
        slots.delete_slot(alpha, slot.id)
    with pytest.raises(Conflict):
        slots.update_slot(alpha, slot.id, SlotUpdate(topic="Something else"))
    other = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)[1]
    with pytest.raises(Conflict):                                   # one post fills one slot
        slots.update_slot(alpha, other.id, SlotUpdate(post_id=post_id))


def test_an_idea_put_on_a_slot_gives_its_text_as_topic_unless_one_is_given(alpha: TenantContext, berlin: str) -> None:
    from content0.calendar.ideas import create_ideas
    from content0.contracts.calendar import IdeaDraft

    [idea_id] = create_ideas(alpha, berlin, [IdeaDraft(text="Why our onboarding takes ten minutes", source="gap",
                                                       pillar="Speed")])
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    first, second = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)[:2]
    moved = slots.update_slot(alpha, first.id, SlotUpdate(idea_id=idea_id,
                                                          direction=Direction(angle="Numbers first")))
    assert (moved.idea_id, moved.topic, moved.direction.angle) == (idea_id, "Why our onboarding takes ten minutes",
                                                                   "Numbers first")
    assert moved.pillar == "Speed"                                  # the X slot had no pillar of its own
    own = slots.update_slot(alpha, second.id, SlotUpdate(idea_id=idea_id, topic="Onboarding in one chart"))
    assert own.topic == "Onboarding in one chart"


def test_overlapping_themes_are_allowed_and_each_slot_takes_the_most_specific(
        alpha: TenantContext, berlin: str) -> None:
    month = themes.create_theme(alpha, ThemeCreate(brand_id=berlin, name="Spring launch", pillar="Launch",
                                                   starts_on=dt.date(2027, 3, 1), ends_on=dt.date(2027, 3, 31)))
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    assert {s.theme_id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)} == {month.id}
    week = themes.create_theme(alpha, ThemeCreate(brand_id=berlin, name="Customer week",
                                                  starts_on=dt.date(2027, 3, 24), ends_on=dt.date(2027, 3, 26)))
    by_day = {s.local_date: s.theme_id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)}
    assert by_day[dt.date(2027, 3, 23)] == month.id and by_day[dt.date(2027, 3, 25)] == week.id
    assert [t.id for t in themes.list_themes(alpha, berlin, dt.date(2027, 3, 25), dt.date(2027, 3, 25))] == [
        month.id, week.id]
    assert [t.id for t in themes.list_themes(alpha, berlin, dt.date(2027, 4, 1), dt.date(2027, 4, 30))] == []
    themes.update_theme(alpha, week.id, ThemeUpdate(starts_on=dt.date(2027, 3, 27), ends_on=dt.date(2027, 3, 27)))
    by_day = {s.local_date: s.theme_id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)}
    assert by_day[dt.date(2027, 3, 25)] == month.id and by_day[dt.date(2027, 3, 27)] == week.id
    with pytest.raises(ValidationFailed):
        themes.update_theme(alpha, week.id, ThemeUpdate(ends_on=dt.date(2027, 3, 1)))
    themes.delete_theme(alpha, month.id)
    by_day = {s.local_date: s.theme_id for s in slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)}
    assert by_day[dt.date(2027, 3, 23)] is None and by_day[dt.date(2027, 3, 27)] == week.id
    with tenant_session(alpha) as session:
        assert session.scalars(select(models.CalendarSlot.id)
                               .where(models.CalendarSlot.theme_id == month.id)).all() == []


def test_alpha_calendar_is_invisible_to_beta(alpha: TenantContext, beta: TenantContext, berlin: str) -> None:
    slots.ensure_slots(alpha, berlin, DST_WEEK, SUNDAY)
    slot = slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)[0]
    theme = themes.create_theme(alpha, ThemeCreate(brand_id=berlin, name="Alpha only", starts_on=DST_WEEK,
                                                   ends_on=SUNDAY))
    rule = cadence.list_rules(alpha, berlin)[0]
    for call in (lambda: slots.list_slots(beta, berlin, DST_WEEK, SUNDAY),
                 lambda: slots.ensure_slots(beta, berlin, DST_WEEK, SUNDAY),
                 lambda: cadence.list_rules(beta, berlin),
                 lambda: themes.list_themes(beta, berlin),
                 lambda: slots.update_slot(beta, slot.id, SlotUpdate(topic="Taken over")),
                 lambda: slots.delete_slot(beta, slot.id),
                 lambda: cadence.update_rule(beta, rule.id, CadenceRuleUpdate(active=False)),
                 lambda: cadence.delete_rule(beta, rule.id),
                 lambda: themes.update_theme(beta, theme.id, ThemeUpdate(name="Taken over")),
                 lambda: themes.delete_theme(beta, theme.id),
                 lambda: cadence.create_rule(beta, CadenceRuleCreate(brand_id=berlin, channel="x", weekday=0,
                                                                     time="08:00")),
                 lambda: slots.create_slot(beta, SlotCreate(brand_id=berlin, date=DST_WEEK, time="08:00",
                                                            channel="x"))):
        with pytest.raises(NotFound):
            call()
    assert slots.slot_views(beta, berlin, DST_WEEK, SUNDAY) == []
    assert len(slots.slot_views(alpha, berlin, DST_WEEK, SUNDAY)) == 9
    assert len(cadence.list_rules(alpha, berlin)) == 9 and themes.list_themes(alpha, berlin)[0].name == "Alpha only"
