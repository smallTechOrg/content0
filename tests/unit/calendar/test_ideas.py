"""The idea backlog: order, filters, who may pin, prioritise, change status, edit and delete."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pytest

from content0.calendar import ideas
from content0.contracts.calendar import IdeaCreate, IdeaDraft, IdeaUpdate
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import Conflict, Forbidden, NotFound
from content0.tenancy.context import TenantContext
from tests.unit.calendar.helpers import make_brand, make_post


def _age(ctx: TenantContext, idea_id: str, minutes: int) -> None:
    """Make the idea ``minutes`` old, so "newest first" does not depend on how fast the test runs."""
    with tenant_session(ctx) as session:
        session.get(models.Idea, idea_id).created_at = dt.datetime(2027, 1, 1, 12, tzinfo=dt.UTC) - \
            dt.timedelta(minutes=minutes)


def test_the_backlog_lists_pinned_first_then_priority_then_newest_and_hides_dismissed(alpha: TenantContext) -> None:
    brand_id = make_brand(alpha)
    made = {}
    for age, (text, priority, pinned, status) in enumerate([
            ("Old normal idea", "normal", False, "new"), ("Low priority idea", "low", False, "new"),
            ("High priority idea", "high", False, "shortlisted"), ("Pinned low idea", "low", True, "new"),
            ("Newest normal idea", "normal", False, "new"), ("Dismissed idea", "high", True, "dismissed")]):
        idea = ideas.create_idea(alpha, IdeaCreate(brand_id=brand_id, text=text, priority=priority, pinned=pinned))
        if status != "new":
            ideas.update_idea(alpha, idea.id, IdeaUpdate(status=status))
        _age(alpha, idea.id, 100 - age)
        made[text] = idea.id
    listed, total = ideas.list_ideas(alpha, brand_id)
    assert [idea.text for idea in listed] == ["Pinned low idea", "High priority idea", "Newest normal idea",
                                              "Old normal idea", "Low priority idea"]
    assert total == 5
    dismissed, total = ideas.list_ideas(alpha, brand_id, status="dismissed")
    assert [idea.id for idea in dismissed] == [made["Dismissed idea"]] and total == 1
    page, total = ideas.list_ideas(alpha, brand_id, limit=2, offset=2)
    assert [idea.text for idea in page] == ["Newest normal idea", "Old normal idea"] and total == 5
    found, _ = ideas.list_ideas(alpha, brand_id, q="PRIORITY")
    assert {idea.text for idea in found} == {"High priority idea", "Low priority idea"}
    pinned, _ = ideas.list_ideas(alpha, brand_id, pinned=True)
    assert [idea.text for idea in pinned] == ["Pinned low idea"]
    shortlisted, _ = ideas.list_ideas(alpha, brand_id, status="shortlisted")
    assert [idea.text for idea in shortlisted] == ["High priority idea"]


def test_agent_and_person_ideas_are_told_apart_and_link_their_posts(alpha: TenantContext) -> None:
    brand_id = make_brand(alpha)
    [agent_id] = ideas.create_ideas(alpha, brand_id, [IdeaDraft(text="Pricing explainer for X", source="gap",
                                                                reason="No pricing post in 30 days")])
    person = ideas.create_idea(alpha, IdeaCreate(brand_id=brand_id, text="Customer story: 100% search",
                                                 link="https://example.com/story", format="carousel"))
    assert (person.source, person.reason, person.status, person.created_by) == ("person", "", "new",
                                                                                alpha.actor.sub)
    gaps, _ = ideas.list_ideas(alpha, brand_id, source="gap")
    assert [idea.id for idea in gaps] == [agent_id] and gaps[0].reason == "No pricing post in 30 days"
    post_id = make_post(alpha, brand_id, idea_id=agent_id)
    assert ideas.get_idea(alpha, agent_id).post_ids == [post_id]
    assert ideas.get_idea(alpha, person.id).post_ids == []


def test_an_editor_adds_ideas_but_pins_prioritises_and_changes_status_only_as_admin(
        alpha: TenantContext, make_ctx: Callable[..., TenantContext]) -> None:
    brand_id = make_brand(alpha)
    editor, other_editor = make_ctx("alpha", role="editor", sub="ed1"), make_ctx("alpha", role="editor", sub="ed2")
    idea = ideas.create_idea(editor, IdeaCreate(brand_id=brand_id, text="A tour of the new dashboard"))
    assert (idea.created_by, idea.priority, idea.pinned) == ("ed1", "normal", False)
    with pytest.raises(Forbidden):
        ideas.create_idea(editor, IdeaCreate(brand_id=brand_id, text="Pinned by an editor", pinned=True))
    with pytest.raises(Forbidden):
        ideas.create_idea(editor, IdeaCreate(brand_id=brand_id, text="Urgent by an editor", priority="high"))
    for change in (IdeaUpdate(pinned=True), IdeaUpdate(priority="low"), IdeaUpdate(status="dismissed")):
        with pytest.raises(Forbidden):
            ideas.update_idea(editor, idea.id, change)
    # sending the unchanged values is not a change
    same = ideas.update_idea(editor, idea.id, IdeaUpdate(text="A tour of the new dashboard, in 5 slides",
                                                         priority="normal", pinned=False))
    assert same.text == "A tour of the new dashboard, in 5 slides"
    with pytest.raises(Forbidden):
        ideas.update_idea(other_editor, idea.id, IdeaUpdate(text="Rewritten by someone else"))
    with pytest.raises(Forbidden):
        ideas.delete_idea(other_editor, idea.id)
    admin = ideas.update_idea(alpha, idea.id, IdeaUpdate(pinned=True, priority="high", status="shortlisted",
                                                         text="Admin rewrite of the tour", pillar=" Product "))
    assert (admin.pinned, admin.priority, admin.status, admin.text, admin.pillar) == (
        True, "high", "shortlisted", "Admin rewrite of the tour", "Product")
    ideas.delete_idea(editor, idea.id)
    with pytest.raises(NotFound):
        ideas.get_idea(alpha, idea.id)


def test_a_used_idea_cannot_be_deleted_and_is_dismissed_instead(alpha: TenantContext) -> None:
    brand_id = make_brand(alpha)
    idea = ideas.create_idea(alpha, IdeaCreate(brand_id=brand_id, text="Launch recap"))
    ideas.update_idea(alpha, idea.id, IdeaUpdate(status="used"))
    with pytest.raises(Conflict):
        ideas.delete_idea(alpha, idea.id)
    assert ideas.update_idea(alpha, idea.id, IdeaUpdate(status="dismissed")).status == "dismissed"
    assert ideas.list_ideas(alpha, brand_id) == ([], 0)


def test_archived_and_foreign_brands_take_no_ideas(alpha: TenantContext, beta: TenantContext) -> None:
    archived = make_brand(alpha, "Old Co", archived=True)
    with pytest.raises(NotFound):
        ideas.create_idea(alpha, IdeaCreate(brand_id=archived, text="Too late for this brand"))
    brand_id = make_brand(alpha)
    idea = ideas.create_idea(alpha, IdeaCreate(brand_id=brand_id, text="Alpha's secret plan"))
    for call in (lambda: ideas.list_ideas(beta, brand_id), lambda: ideas.get_idea(beta, idea.id),
                 lambda: ideas.update_idea(beta, idea.id, IdeaUpdate(text="Taken over")),
                 lambda: ideas.delete_idea(beta, idea.id),
                 lambda: ideas.create_idea(beta, IdeaCreate(brand_id=brand_id, text="Planted idea")),
                 lambda: ideas.create_ideas(beta, brand_id, [IdeaDraft(text="Planted", source="gap")])):
        with pytest.raises(NotFound):
            call()
    assert ideas.get_idea(alpha, idea.id).text == "Alpha's secret plan"
