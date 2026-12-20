"""The real LLM through ``.env``. Run with ``uv run pytest -q -m live``.

These tests fail (they do not skip) when ``CONTENT0_LLM_*`` are missing. The key is checked by presence only.
"""

from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from content0.config import Settings
from content0.db.models import LlmCall
from content0.db.session import tenant_session
from content0.llm.check import check_models
from content0.llm.client import CallContext, Usage
from content0.llm.json_tools import chat_json
from content0.llm.openai_compat import OpenAICompatClient
from content0.tenancy.context import TenantContext

pytestmark = pytest.mark.live


class Capital(BaseModel):
    country: str
    capital: str
    letters: int


def test_the_gateway_settings_are_present(settings: Settings) -> None:
    missing = [name for name, value in (("CONTENT0_LLM_BASE_URL", settings.llm_base_url),
                                        ("CONTENT0_LLM_API_KEY", settings.llm_api_key),
                                        ("CONTENT0_LLM_MODEL", settings.llm_model)) if not value]
    assert missing == [], f"Set these in .env to run the live tests: {', '.join(missing)}"
    assert settings.llm_configured


def test_every_configured_model_answers_a_minimal_call(settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    results = asyncio.run(check_models(settings))
    assert [model for model, _ in results] == settings.llm_models
    assert all(latency_ms > 0 for _, latency_ms in results)


def test_a_real_structured_answer_is_parsed_validated_and_recorded(settings: Settings, alpha: TenantContext) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    client = OpenAICompatClient(settings)
    usage = Usage()
    messages = [
        {"role": "system", "content": "You answer with JSON only."},
        {"role": "user", "content": '<step:check>\nReturn a JSON object with the keys "country" (the string '
                                    '"France"), "capital" (its capital city) and "letters" (the number of letters '
                                    "in the capital's name, as an integer)."},
    ]
    answer = asyncio.run(chat_json(client, messages, ctx=CallContext(tenant="alpha", job_id=None, purpose="check"),
                                   usage=usage, temperature=0, schema=Capital))
    assert isinstance(answer, Capital)
    assert answer.country == "France" and answer.capital == "Paris" and answer.letters == 5
    assert usage.llm_calls >= 1 and usage.prompt_tokens > 0 and usage.completion_tokens > 0
    with tenant_session(alpha) as session:
        rows = session.scalars(select(LlmCall)).all()
    assert len(rows) == usage.llm_calls
    assert all(row.ok and row.purpose == "check" and row.model for row in rows)
