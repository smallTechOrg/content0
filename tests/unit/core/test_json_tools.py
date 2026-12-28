from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel

from content0.llm.client import CallContext, LLMInvalidOutput, LLMTruncated, Usage
from content0.llm.json_tools import chat_json, parse_json
from tests.fakes.fake_llm import FakeLLM

CTX = CallContext(tenant="alpha", job_id=None, purpose="plan")
MESSAGES = [{"role": "system", "content": "You write JSON."}, {"role": "user", "content": "<step:plan>\nPlan it."}]


class Answer(BaseModel):
    title: str
    count: int


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def test_plain_json_is_parsed() -> None:
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json("[1, 2]") == [1, 2]


def test_code_fences_are_stripped() -> None:
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('```\n{"a": 1}\n```') == {"a": 1}


def test_prose_around_the_first_json_value_is_ignored() -> None:
    assert parse_json('Here you go:\n{"a": {"b": [1, 2]}}\nHope that helps! {"c": 3}') == {"a": {"b": [1, 2]}}


def test_raw_newlines_inside_strings_are_tolerated() -> None:
    assert parse_json('{"text": "line one\nline two\ttabbed"}') == {"text": "line one\nline two\ttabbed"}


@pytest.mark.parametrize("bad", ["", "Sure! Here are your posts.", '{"a": ', '{"a": 1,}'])
def test_text_without_a_json_value_raises(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_json(bad)


def test_chat_json_returns_the_parsed_value_and_counts_usage(fake_llm: FakeLLM) -> None:
    fake_llm.replies["plan"] = {"title": "T", "count": 2}
    usage = Usage()
    assert run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=usage)) == {"title": "T", "count": 2}
    assert (usage.llm_calls, usage.prompt_tokens, usage.completion_tokens) == (1, 100, 50)
    assert fake_llm.calls[0].step == "plan"


def test_chat_json_validates_against_a_schema(fake_llm: FakeLLM) -> None:
    fake_llm.replies["plan"] = {"title": "T", "count": 2}
    answer = run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=Usage(), schema=Answer))
    assert isinstance(answer, Answer) and answer.count == 2


def test_invalid_json_gets_exactly_one_repair_call_with_the_error_appended(fake_llm: FakeLLM) -> None:
    fake_llm.replies["plan"] = {"title": "T", "count": 2}
    fake_llm.bad_json_once = True
    usage = Usage()
    assert run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=usage)) == {"title": "T", "count": 2}
    assert usage.llm_calls == 2
    repair = fake_llm.calls[1]
    assert repair.repair is True and repair.temperature == 0.2
    assert repair.messages[-2] == {"role": "assistant", "content": "Sure! Here is what you asked for."}
    assert "not valid JSON" in repair.last_user


def test_a_schema_error_is_repaired_with_the_field_named(fake_llm: FakeLLM) -> None:
    fake_llm.replies["plan"] = [{"title": "T"}, {"title": "T", "count": 3}]
    answer = run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=Usage(), schema=Answer))
    assert answer.count == 3
    assert "count" in fake_llm.calls[1].last_user


def test_output_that_stays_invalid_after_the_repair_raises_invalid_output(fake_llm: FakeLLM) -> None:
    fake_llm.replies["plan"] = "still not json"
    usage = Usage()
    with pytest.raises(LLMInvalidOutput) as error:
        run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=usage))
    assert error.value.code == "llm_invalid_output"
    assert usage.llm_calls == 2
    assert len(fake_llm.calls) == 2


def test_a_truncated_reply_raises_truncated_without_a_repair_attempt(fake_llm: FakeLLM) -> None:
    fake_llm.truncate_multi = True
    fake_llm.multi_steps = {"plan"}
    messages = [{"role": "user", "content": "<step:plan>\n1. first\n2. second"}]
    with pytest.raises(LLMTruncated) as error:
        run(chat_json(fake_llm, messages, ctx=CTX, usage=Usage()))
    assert error.value.code == "llm_truncated"
    assert len(fake_llm.calls) == 1


def test_the_raw_reply_of_a_failed_parse_is_kept_in_the_tenants_file_store(fake_llm: FakeLLM, alpha, deps) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from content0.db.models import AssetFile
    from content0.db.session import tenant_session

    fake_llm.replies["plan"] = "still not json"
    with pytest.raises(LLMInvalidOutput):
        run(chat_json(fake_llm, MESSAGES, ctx=CTX, usage=Usage()))
    with tenant_session(alpha) as session:
        kept = session.scalars(select(AssetFile).where(AssetFile.kind == "llm_failure")).all()
    assert len(kept) == 2
    assert deps.files.read(alpha, kept[0].id) == b"still not json"
    assert all(row.storage_key.startswith("alpha/llm_failure/") for row in kept)


def test_fake_llm_answers_by_step_tag_and_records_calls(fake_llm: FakeLLM) -> None:
    fake_llm.replies["draft"] = lambda call: {"echo": call.user.splitlines()[1]}
    messages = [{"role": "system", "content": "<step:system>"}, {"role": "user", "content": "<step:draft>\nhello"}]
    reply = run(fake_llm.chat(messages, ctx=CallContext(tenant="alpha", purpose="draft")))
    assert parse_json(reply.text) == {"echo": "hello"}
    assert fake_llm.calls_for("draft")[0].ctx.tenant == "alpha"
    assert fake_llm.prompts("draft") == ["<step:draft>\nhello"]
    assert run(fake_llm.chat([{"role": "user", "content": "<step:other>"}], ctx=CTX)).text == "{}"


def test_fake_llm_review_broken_answers_prose(fake_llm: FakeLLM) -> None:
    fake_llm.review_broken = True
    reply = run(fake_llm.chat([{"role": "user", "content": "<step:review>"}], ctx=CTX))
    with pytest.raises(ValueError):
        parse_json(reply.text)
