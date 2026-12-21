"""The Phase 2 hook points of production (A69): learned notes, approved examples, used openings, "already
said" passages and a property item as the only fact source.

While the hooks return nothing (their slices have not landed) every block is exactly the Phase 1 block; once
they return something it reaches the prompts under its own heading.
"""

from __future__ import annotations

import datetime as dt

import anyio
import pytest

from content0.agent import blocks
from content0.agent.learning import notes as learning
from content0.agent.state import Fact, PlanDraft, PostState, Run
from content0.agent.steps import context as context_step
from content0.agent.steps.plan import stored_plan
from content0.contracts.brand import ExamplePost
from content0.contracts.production import Direction, PostRequest
from content0.contracts.properties import AlreadySaid, ItemFact
from content0.properties import context as properties
from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import bundle

PHASE_1_FACTS_HEADING = "FACTS (from the brand's knowledge [K] and the attached references [R])"


def _post(*, item: str | None = None, **direction: object) -> PostState:
    made = bundle()
    request = PostRequest(post_id="po_1", brand_id=made.brand_id, topic="42% of teams ship faster",
                          channels=["linkedin"], format="auto", direction=Direction(**direction),  # type: ignore[arg-type]
                          property_item_id=item)
    return PostState(request=request, post_id="po_1", bundle=made,
                     facts=[Fact(ref="K1", title="Survey", text="42% of teams ship faster."),
                            Fact(ref="R1", title="Memo", text="Shipping is up.")],
                     plan=PlanDraft(key_message="Ship faster", angle="Proof"))


def test_with_empty_hooks_every_block_is_the_phase_1_block_word_for_word() -> None:
    post = _post(angle="Show the proof", notes="Keep it calm")
    assert blocks.facts_block(post.facts).split("\n", 1)[0] == PHASE_1_FACTS_HEADING
    assert blocks.direction_block(post) == ('CREATIVE DIRECTION (follow this first):\nAngle: "Show the proof"\n'
                                            'Notes: "Keep it calm"')
    assert blocks.direction_block(_post()) == "CREATIVE DIRECTION: (none given: use the brand defaults)"
    context = blocks.writing_context(post)
    for heading in (blocks.LEARNED_HEADING, blocks.APPROVED_HEADING, "OPENINGS ALREADY USED", "[S", "[P"):
        assert heading not in context


def test_learned_notes_approved_examples_and_used_openings_reach_the_writing_context() -> None:
    post = _post(angle="Show the proof")
    post.notes = ["Headlines are cut to one clause before approval: 7 of 9 posts"]
    post.approved = [ExamplePost(channel="linkedin", text="We shipped the calm way.")]
    post.used_hooks = ["Most teams think"]
    direction = blocks.direction_block(post)
    assert direction.startswith('CREATIVE DIRECTION (follow this first):\nAngle: "Show the proof"\n')
    assert direction.endswith(f"{blocks.LEARNED_HEADING}:\n- Headlines are cut to one clause before approval: "
                              "7 of 9 posts")
    context = blocks.writing_context(post)
    assert f"{blocks.APPROVED_HEADING}:\n- (LinkedIn company page) We shipped the calm way." in context
    assert "OPENINGS ALREADY USED (do not repeat):\n- Most teams think" in context


def test_the_facts_heading_names_item_and_already_said_facts_only_when_present() -> None:
    said = [Fact(ref="K1", title="Survey", text="a"), Fact(ref="S1", title="Blog: speed", text="b")]
    assert blocks.facts_heading(said) == ("FACTS (from the brand's knowledge [K] and what the brand already "
                                          "published on this subject [S] (build on it, never repeat it))")
    item = [Fact(ref="P1", title="Article", text="a"), Fact(ref="R1", title="Memo", text="b")]
    assert blocks.facts_heading(item).startswith("FACTS (from the property item this post is made from [P]")
    assert blocks.facts_heading([Fact(ref="R1", title="Memo", text="b")]) == PHASE_1_FACTS_HEADING


def test_the_stored_plan_lists_already_said_items_once_each_and_omits_the_field_when_empty() -> None:
    post = _post()
    assert stored_plan(post).already_said is None                       # type: ignore[union-attr]
    assert "already_said" not in stored_plan(post).model_dump(mode="json")  # type: ignore[union-attr]
    passage = AlreadySaid(item_id="pi_1", property_name="Blog", title="Speed", url="https://example.com/speed",
                          published_at=dt.datetime(2026, 11, 1, tzinfo=dt.UTC), passage="We ship weekly.", score=2.0)
    post.already_said = [passage, passage.model_copy(update={"passage": "Again."}),
                         passage.model_copy(update={"item_id": "pi_2", "title": "Other"})]
    refs = stored_plan(post).already_said                               # type: ignore[union-attr]
    assert [(ref.item_id, ref.title) for ref in refs or []] == [("pi_1", "Speed"), ("pi_2", "Other")]


class _Report:
    job_id = ""


def _run(ctx: TenantContext) -> Run:
    return Run(ctx=ctx, deps=None, report=_Report())  # type: ignore[arg-type]


def test_gather_context_uses_the_hooks_and_an_item_replaces_the_knowledge_hits(
        monkeypatch: pytest.MonkeyPatch, ctx: TenantContext) -> None:
    def no_search(*_args: object) -> list:
        raise AssertionError("a post made from an item does not search the brand's knowledge")

    monkeypatch.setattr(context_step.knowledge, "search", no_search)
    monkeypatch.setattr(context_step.knowledge, "overview", no_search)
    monkeypatch.setattr(properties, "item_facts", lambda _ctx, item_id: [
        ItemFact(item_id=item_id, title="Article", url=None, text="Step one. Step two.")])
    said = AlreadySaid(item_id="pi_other", property_name="Blog", title="Earlier", url=None, published_at=None,
                       passage="We said this before.", score=1.0)
    own = said.model_copy(update={"item_id": "pi_1"})
    monkeypatch.setattr(properties, "already_said", lambda *_args: [own, said])
    monkeypatch.setattr(learning, "enabled_notes", lambda *_args: ["Short headlines"])
    monkeypatch.setattr(learning, "approved_examples", lambda *_args: [ExamplePost(channel="linkedin", text="Ok")])
    monkeypatch.setattr(learning, "used_openings", lambda *_args: ["Most teams"])

    post = _post(item="pi_1")
    anyio.run(context_step.gather_context, _run(ctx), post)
    assert [fact.ref for fact in post.facts] == ["P1", "S1"]          # the item's own passage is not "already said"
    assert post.already_said == [said]
    assert post.notes == ["Short headlines"] and post.used_hooks == ["Most teams"] and len(post.approved) == 1


def test_an_unreadable_item_falls_back_to_the_knowledge_with_a_warning(
        monkeypatch: pytest.MonkeyPatch, ctx: TenantContext) -> None:
    monkeypatch.setattr(context_step.knowledge, "search", lambda *_args: [])
    monkeypatch.setattr(context_step.knowledge, "overview", lambda *_args: [])
    post = _post(item="pi_gone")
    anyio.run(context_step.gather_context, _run(ctx), post)
    assert post.facts == [] and context_step.ITEM_UNREADABLE in post.warnings
    assert post.notes == [] and post.approved == [] and post.used_hooks == [] and post.already_said == []
