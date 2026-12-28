"""What production reads from learning: enabled notes, approved examples, used openings (and only the tenant's)."""

from __future__ import annotations

import datetime as dt

import anyio
import pytest

from content0.agent import blocks
from content0.agent.learning import notes as learning
from content0.agent.state import Fact, PlanDraft, PostState, Run
from content0.agent.steps import context as context_step
from content0.clock import utc_now
from content0.contracts.production import Direction, PostRequest
from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import bundle
from tests.unit.learning import helpers

NOW = utc_now()


def test_enabled_notes_skip_switched_off_ones_put_preferences_first_and_are_bounded(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    helpers.note(alpha, brand_id, "Numbers lead the post", kind="what_works")
    helpers.note(alpha, brand_id, "Headlines are cut to one clause")
    helpers.note(alpha, brand_id, "Emoji are removed", enabled=False)
    found = learning.enabled_notes(alpha, brand_id)
    assert found == ["Headlines are cut to one clause", "Numbers lead the post"]
    for index in range(12):
        helpers.note(alpha, brand_id, f"Preference number {index}")
    assert len(learning.enabled_notes(alpha, brand_id)) == learning.MAX_NOTES
    assert "Emoji are removed" not in learning.enabled_notes(alpha, brand_id)


def test_reads_never_cross_tenants_or_brands(alpha: TenantContext, beta: TenantContext) -> None:
    mine, other = helpers.brand(alpha), helpers.brand(alpha, "Other Co")
    theirs = helpers.brand(beta)
    helpers.note(beta, theirs, "Beta prefers exclamation marks")
    helpers.note(alpha, other, "Other brand note")
    helpers.post(beta, theirs, agent={"linkedin": "Beta secret opening line"})
    helpers.post(alpha, other, agent={"linkedin": "Other brand opening"})
    assert learning.enabled_notes(alpha, mine) == []
    assert learning.enabled_notes(alpha, theirs) == []                     # beta's id seen from alpha
    assert learning.approved_examples(alpha, theirs, ["linkedin"]) == []
    assert learning.used_openings(alpha, theirs) == []
    assert learning.approved_examples(alpha, mine, ["linkedin"]) == []
    assert learning.used_openings(alpha, mine) == []


def test_approved_examples_are_newest_first_share_the_limit_across_channels_and_skip_unapproved(
        alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    for days, text in ((5, "Oldest linkedin"), (3, "Middle linkedin"), (1, "Newest linkedin")):
        helpers.post(alpha, brand_id, agent={"linkedin": text}, approved_at=NOW - dt.timedelta(days=days))
    helpers.post(alpha, brand_id, agent={"x": "Only x"}, approved_at=NOW - dt.timedelta(days=4))
    helpers.post(alpha, brand_id, agent={"linkedin": "A draft"}, status="draft")
    helpers.post(alpha, brand_id, agent={"instagram": "Other channel"}, approved_at=NOW)

    only_linkedin = learning.approved_examples(alpha, brand_id, ["linkedin"])
    assert [example.text for example in only_linkedin] == ["Newest linkedin", "Middle linkedin", "Oldest linkedin"]
    both = learning.approved_examples(alpha, brand_id, ["linkedin", "x"], limit=2)
    assert [(example.channel, example.text) for example in both] == [("linkedin", "Newest linkedin"), ("x", "Only x")]
    assert learning.approved_examples(alpha, brand_id, ["linkedin"], limit=0) == []
    assert learning.approved_examples(alpha, brand_id, []) == []


def test_used_openings_are_the_first_lines_of_recent_approvals_once_each(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    helpers.post(alpha, brand_id, agent={"linkedin": "\n  Most teams think meetings are work.\nRest", "x": "Short x"},
                 approved_at=NOW - dt.timedelta(days=2))
    helpers.post(alpha, brand_id, agent={"linkedin": "Most teams think meetings are work.\nOther body"},
                 approved_at=NOW - dt.timedelta(days=1))
    helpers.post(alpha, brand_id, agent={"linkedin": "Too old to count"}, approved_at=NOW - dt.timedelta(days=40))
    long_first = "A very long opening sentence. " + "word " * 60
    helpers.post(alpha, brand_id, agent={"linkedin": long_first}, approved_at=NOW - dt.timedelta(days=3))
    openings = learning.used_openings(alpha, brand_id)
    assert openings == ["Most teams think meetings are work.", "Short x", "A very long opening sentence."]
    assert "Too old to count" in learning.used_openings(alpha, brand_id, days=60)


class _Report:
    job_id = ""


def test_an_enabled_note_reaches_the_production_prompt_and_a_switched_off_one_does_not(
        monkeypatch: pytest.MonkeyPatch, alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    helpers.note(alpha, brand_id, "Headlines are cut to one clause")
    helpers.note(alpha, brand_id, "Every post ends with three emoji", enabled=False)
    helpers.post(alpha, brand_id, agent={"linkedin": "We shipped the calm way.\nMore."})
    monkeypatch.setattr(context_step.knowledge, "search", lambda *_args: [])
    monkeypatch.setattr(context_step.knowledge, "overview", lambda *_args: [])

    request = PostRequest(post_id="po_1", brand_id=brand_id, topic="Ship faster", channels=["linkedin"],
                          format="auto", direction=Direction(angle="Proof"))
    post = PostState(request=request, post_id="po_1", bundle=bundle(),
                     facts=[Fact(ref="K1", title="Survey", text="42%.")], plan=PlanDraft(key_message="Ship"))
    anyio.run(context_step.gather_context, Run(ctx=alpha, deps=None, report=_Report()), post)  # type: ignore[arg-type]

    prompt = blocks.writing_context(post)
    assert f"{blocks.LEARNED_HEADING}:\n- Headlines are cut to one clause" in prompt
    assert "three emoji" not in prompt and "three emoji" not in blocks.direction_block(post)
    assert f"{blocks.APPROVED_HEADING}:\n- (LinkedIn company page) We shipped the calm way." in prompt
    assert "OPENINGS ALREADY USED (do not repeat):\n- We shipped the calm way." in prompt
