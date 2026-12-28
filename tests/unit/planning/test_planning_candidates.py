"""Step ``candidates``: the prompt, reading the model's reply, and the model misbehaving (bad JSON once, a
truncated multi-slot reply, one batch failing completely). The fake LLM stands in for the model."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from content0.agent.planning import candidates
from content0.agent.planning.candidates import CandidatesReply, _Candidate, _Source
from content0.llm.client import LLMAuthError, LLMUnavailable, Usage
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_planning import candidates_reply, slot_keys
from tests.unit.planning.helpers import idea, inputs, slot
from tests.unit.posts.helpers import install_deps

IDEAS = [idea(1, "Launch note: the approval queue", pinned=True, priority="high", pillar="Product"),
         idea(2, "Northwind cut onboarding to four days", pinned=True, priority="high"),
         idea(3, "Five mistakes in weekly planning", fmt="carousel", pillar="Product"),
         idea(4, "A day with our support lead", pillar="People")]


@pytest.fixture
def fake() -> FakeLLM:
    wiring = install_deps()
    wiring.llm.replies["candidates"] = candidates_reply()  # type: ignore[attr-defined]
    return wiring.llm  # type: ignore[return-value]


def _run(fake: FakeLLM, count: int = 9, **kwargs: Any) -> candidates.Found:
    planning = inputs([slot(number, channel="linkedin" if number in (2, 4) else "x",
                            fmt="auto" if number in (2, 4) else "image") for number in range(1, count + 1)], IDEAS)
    return asyncio.run(candidates.propose(fake, planning, None, tenant="alpha", job_id=None, usage=Usage(), **kwargs))


# --- reading one candidate -----------------------------------------------------------------------------------

def test_a_candidate_names_a_real_origin_or_is_dropped() -> None:
    planning = inputs([slot(1, fmt="auto"), slot(2, fmt="carousel")], IDEAS)
    first, second = planning.slots
    from_idea = candidates.to_candidate(_Candidate(topic="The approval queue in one click", pillar="product",
                                                   why_now="Launch week.", source=_Source(kind="idea", ref="i1"),
                                                   format="carousel"), first, planning)
    assert from_idea is not None and from_idea.origin.kind == "idea" and from_idea.origin.id == "idea_1"
    assert from_idea.pinned and from_idea.idea_id == "idea_1" and from_idea.pillar == "Product"
    assert from_idea.format == "carousel"
    item = candidates.to_candidate(_Candidate(topic="Plan a quarter in an afternoon", source=_Source(ref="P1"),
                                              format="video"), second, planning)
    assert item is not None and (item.origin.kind, item.origin.id) == ("property_item", "pi_1")
    assert item.origin.title == "Field guide: planning a quarter" and item.format == "carousel"   # the slot's
    strategy = candidates.to_candidate(_Candidate(topic="Why proof beats promises", pillar="Unknown pillar",
                                                  source=_Source(kind="strategy", title="Proof")), first, planning)
    assert strategy is not None and strategy.origin.kind == "strategy" and strategy.origin.id is None
    assert strategy.origin.title == "Strategy: Proof" and strategy.format == "image"
    assert strategy.pillar is None                                         # a made-up pillar is not kept
    for bad in (_Candidate(topic="Made-up idea", source=_Source(kind="idea", ref="I99")),
                _Candidate(topic="Made-up item", source=_Source(kind="property_item", ref="P7")),
                _Candidate(topic="Made-up activity", source=_Source(kind="activity", ref="A1")),
                _Candidate(topic="  ", source=_Source(kind="strategy"))):
        assert candidates.to_candidate(bad, first, planning) is None


def test_pinned_ideas_the_model_did_not_propose_enter_as_themselves() -> None:
    planning = inputs([slot(1)], IDEAS)
    added = candidates.pinned_candidates(planning, {"idea_1"})
    assert [(found.idea_id, found.topic, found.slot_key, found.pinned) for found in added] == [
        ("idea_2", "Northwind cut onboarding to four days", None, True)]
    assert added[0].origin.kind == "idea" and added[0].flexible


def test_the_reply_shape_is_checked() -> None:
    reply = CandidatesReply.model_validate({"slots": [{"slot": "S1", "candidates": [
        {"topic": "x" * 10, "source": {"kind": "idea", "ref": 3}, "extra": True}]}]})
    assert reply.slots[0].candidates[0].source.ref == "3"
    with pytest.raises(ValueError):
        CandidatesReply.model_validate({"items": []})


def test_the_prompt_shows_the_strategy_backlog_items_posts_and_the_slots_asked() -> None:
    planning = inputs([slot(1, pillar="Proof"), slot(2, channel="linkedin", fmt="auto")], IDEAS)
    text = candidates.render_prompt(planning, planning.slots, None)
    assert text.startswith("<step:candidates>")
    assert "- Proof (50%)" in text and "I1 [pinned] [high] [pillar: Product] Launch note" in text
    assert "P1 \"Field guide: planning a quarter\"" in text and "COVERAGE GAPS" in text
    assert "### SLOT S1" in text and "Format: fixed: image" in text and "Pillar: Proof" in text
    assert "### SLOT S2" in text and "Format: open: you suggest one" in text
    assert "(not connected)" not in text


# --- the step with the fake model ----------------------------------------------------------------------------

def test_four_slots_per_call_two_candidates_each(fake: FakeLLM) -> None:
    found = _run(fake)
    assert [len(slot_keys(call)) for call in fake.calls_for("candidates")] == [4, 4, 1] and found.calls == 3
    assert sorted(found.candidates, key=lambda key: int(key[1:])) == [f"S{n}" for n in range(1, 10)]
    assert all(len(found.candidates[key]) == 2 for key in found.candidates) and found.failures == {}
    assert {fake.calls_for("candidates")[0].max_tokens} == {candidates.OUTPUT_TOKENS}


def test_bad_json_once_is_repaired_in_the_same_call(fake: FakeLLM) -> None:
    fake.bad_json_once = True
    found = _run(fake)
    assert len(found.candidates) == 9 and found.failures == {}
    calls = fake.calls_for("candidates")
    assert sum(1 for call in calls if call.repair) == 1 and len(calls) == 4


def test_a_truncated_multi_slot_reply_is_split_slot_by_slot(fake: FakeLLM) -> None:
    fake.truncate_multi = True
    fake.multi_steps = {"candidates"}
    fake.count_items = lambda prompt: prompt.count("### SLOT ")
    found = _run(fake)
    assert len(found.candidates) == 9 and found.failures == {}
    sizes = [len(slot_keys(call)) for call in fake.calls_for("candidates")]
    assert sorted(sizes) == [*[1] * 9, 4, 4]                  # two cut-off calls of 4, then 9 slots alone
    assert not any(call.repair for call in fake.calls_for("candidates"))      # a cut-off reply is not repaired


def test_one_batch_failing_completely_leaves_only_its_slots_without_candidates(fake: FakeLLM) -> None:
    working = candidates_reply()

    def reply(call: Any) -> Any:
        if {"S5", "S6", "S7", "S8"} & set(slot_keys(call)):
            return LLMUnavailable("The language model is not reachable right now.")
        return working(call)

    fake.replies["candidates"] = reply
    found = _run(fake)
    assert sorted(found.failures) == ["S5", "S6", "S7", "S8"]
    assert sorted(found.candidates, key=lambda key: int(key[1:])) == ["S1", "S2", "S3", "S4", "S9"]
    assert all(reason.startswith("No candidate: the model did not answer for this slot (The language model is not")
               for reason in found.failures.values())
    sizes = [len(slot_keys(call)) for call in fake.calls_for("candidates")]
    assert sorted(sizes) == [1, 1, 1, 1, 1, 4, 4]                       # the failing call of 4, then each alone


def test_a_reply_that_skips_slots_asks_again_only_for_those(fake: FakeLLM) -> None:
    working = candidates_reply()

    def reply(call: Any) -> Any:
        answer = working(call)
        if len(slot_keys(call)) > 1:
            answer["slots"] = [entry for entry in answer["slots"] if entry["slot"] != "S3"]
        return answer

    fake.replies["candidates"] = reply
    found = _run(fake, count=4)
    assert len(found.candidates) == 4 and found.failures == {}
    assert [slot_keys(call) for call in fake.calls_for("candidates")] == [["S1", "S2", "S3", "S4"], ["S3"]]


def test_a_rejected_key_stops_the_step(fake: FakeLLM) -> None:
    fake.replies["candidates"] = LLMAuthError()
    with pytest.raises(LLMAuthError):
        _run(fake, count=4)
    assert len(fake.calls_for("candidates")) == 1
