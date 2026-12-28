"""Step ``learn``: batches of at most 30 pairs, tolerant JSON, split-and-retry, evidence checked by code."""

from __future__ import annotations

import anyio
import pytest

from content0.agent.learning.distil import Distilled, clean_text, distil, merge, similar
from content0.agent.learning.pairs import CaptionChange, EditPair
from content0.llm.client import LLMNotConfigured, LLMUnavailable, Usage
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_learning import learn_reply, note, pair_refs


def _pairs(count: int) -> list[EditPair]:
    return [EditPair(post_id=f"po_{index}", title=f"Post {index}", format="image",
                     captions=[CaptionChange(channel="linkedin", agent=f"Long draft {index}\nline two",
                                             approved=f"Short {index}")])
            for index in range(count)]


def _run(fake: FakeLLM, pairs: list[EditPair], existing: list[tuple[str, str]] | None = None) -> Distilled:
    async def go() -> Distilled:
        return await distil(fake, tenant="alpha", job_id=None, usage=Usage(), brand="Example Co", pairs=pairs,
                            existing=existing or [])
    return anyio.run(go)


def test_45_pairs_take_two_calls_of_at_most_30_and_the_notes_merge_their_evidence() -> None:
    fake = FakeLLM(replies={"learn": learn_reply(["Captions are cut to two lines before approval: 7 of 9 posts"])})
    result = _run(fake, _pairs(45))
    calls = fake.calls_for("learn")
    assert [len(pair_refs(call)) for call in calls] == [30, 15]
    assert result.calls == 2 and result.succeeded and not result.dropped
    assert len(result.notes) == 1
    assert result.notes[0].text == "Captions are cut to two lines before approval"     # the model's count is dropped
    assert result.notes[0].post_ids == [f"po_{index}" for index in range(45)]
    assert '"Long draft 0\\nline two"' in calls[0].user                   # texts reach the model as JSON strings


def test_bad_json_once_is_repaired_by_one_more_call() -> None:
    fake = FakeLLM(bad_json_once=True, replies={"learn": learn_reply(["Hashtags are trimmed to one"])})
    result = _run(fake, _pairs(3))
    assert len(fake.calls_for("learn")) == 2 and fake.calls_for("learn")[1].repair
    assert [note.text for note in result.notes] == ["Hashtags are trimmed to one"]


def test_a_truncated_reply_splits_the_batch_and_the_halves_answer() -> None:
    fake = FakeLLM(truncate_multi=True, multi_steps={"learn"},
                   replies={"learn": learn_reply(["Openings are rewritten as a question"])})
    fake.count_items = lambda prompt: 2 if prompt.count("### PAIR") > 10 else 1      # an oversized batch is cut off
    result = _run(fake, _pairs(20))
    sizes = [len(pair_refs(call)) for call in fake.calls_for("learn")]
    assert sizes == [20, 10, 10]
    assert result.succeeded and len(result.notes[0].post_ids) == 20


def test_a_part_that_keeps_failing_is_dropped_and_counted_while_the_rest_is_kept() -> None:
    def reply(call):  # type: ignore[no-untyped-def]
        refs = pair_refs(call)
        if "p1" in refs and len(refs) > 1:
            raise LLMUnavailable("down")
        return learn_reply(["Calls to action become questions"])(call)

    fake = FakeLLM(replies={"learn": reply})
    result = _run(fake, _pairs(40))                       # 30 + 10; every part holding p1 fails
    assert [len(pair_refs(call)) for call in fake.calls] == [30, 15, 8, 7, 15, 10]   # 30 -> 15 -> 8, no deeper
    assert result.succeeded and result.dropped == 8
    assert len(result.notes[0].post_ids) == 32


def test_total_failure_reports_it_and_a_missing_configuration_stops_at_once() -> None:
    fake = FakeLLM(replies={"learn": LLMUnavailable("The gateway is down.")})
    result = _run(fake, _pairs(4))
    assert not result.succeeded and result.notes == []
    assert result.errors[0].message == "The gateway is down."
    fatal = FakeLLM(replies={"learn": LLMNotConfigured()})
    with pytest.raises(LLMNotConfigured):
        _run(fatal, _pairs(40))
    assert len(fatal.calls) == 2                       # one per batch: a fatal error is never retried or split


def test_code_checks_the_evidence_the_model_names() -> None:
    fake = FakeLLM(replies={"learn": learn_reply([
        note("Names pairs that do not exist", posts=["p9", "p77"]),
        note("Uses numbers and ids", posts=["1", "P2", "p2", "#3"], same_as="n1"),
        note("  ", posts=["p1"]),
    ])})
    result = _run(fake, _pairs(3), existing=[("bm_kept", "Shorter captions")])
    assert [(item.text, item.post_ids, item.same_as) for item in result.notes] == [
        ("Uses numbers and ids", ["po_0", "po_1", "po_2"], "bm_kept")]
    assert 'N1: "Shorter captions"' in fake.calls[0].user


def test_note_text_helpers() -> None:
    assert clean_text("  Headlines are cut:\n 7 of 9 posts ") == "Headlines are cut"
    assert clean_text("Softer calls to action (in 3 of 4 posts).") == "Softer calls to action"
    assert len(clean_text("x" * 600)) == 200
    assert similar("Headlines are cut to one clause.", "headlines are cut to one clause")
    assert not similar("Headlines are cut", "Emoji are removed")
    from content0.agent.learning.distil import LearnedNote
    merged = merge([LearnedNote("Shorter captions", ["a"]), LearnedNote("shorter captions!", ["b", "a"]),
                    LearnedNote("Fewer emoji", ["c"], same_as="bm_1"), LearnedNote("No emoji", ["d"], same_as="bm_1")])
    assert [(item.text, item.post_ids) for item in merged] == [("Shorter captions", ["a", "b"]),
                                                               ("Fewer emoji", ["c", "d"])]
