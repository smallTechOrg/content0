from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from sqlalchemy import select

from content0.config import Settings
from content0.db.models import LlmCall
from content0.db.session import tenant_session
from content0.llm.client import CallContext, LLMAuthError, LLMError, LLMNotConfigured, LLMUnavailable, Usage
from content0.llm.openai_compat import OpenAICompatClient
from content0.tenancy.context import TenantContext

CTX = CallContext(tenant="alpha", job_id="job_1", purpose="plan")
MESSAGES = [{"role": "user", "content": "<step:plan> say hi"}]
KEY = "sk-test-only-not-real"


def settings(**overrides) -> Settings:  # type: ignore[no-untyped-def]
    values = {"llm_base_url": "https://gateway.example.test/v1", "llm_api_key": KEY, "llm_model": "main-model",
              "llm_model_fast": "fast-model", **overrides}
    return Settings(_env_file=None, **values)


def completion(text: str = "hi", finish: str = "stop", model: str = "main-model") -> dict:
    return {"model": model, "choices": [{"message": {"content": text}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


class Gateway:
    """A scripted OpenAI-compatible gateway (httpx mock transport: no network)."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def client(self, **overrides) -> OpenAICompatClient:  # type: ignore[no-untyped-def]
        return OpenAICompatClient(settings(**overrides), transport=httpx.MockTransport(self.handler),
                                  sleep=self.sleep)

    def body(self, index: int = -1) -> dict:
        return json.loads(self.requests[index].content)


def ledger(ctx: TenantContext) -> list[LlmCall]:
    with tenant_session(ctx) as session:
        return list(session.scalars(select(LlmCall).order_by(LlmCall.created_at)))


def test_a_call_posts_model_messages_temperature_and_max_tokens_to_chat_completions(alpha: TenantContext) -> None:
    gateway = Gateway(httpx.Response(200, json=completion("hello")))
    reply = asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX, temperature=0.3))
    request = gateway.requests[0]
    assert str(request.url) == "https://gateway.example.test/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert gateway.body() == {"model": "main-model", "messages": MESSAGES, "temperature": 0.3, "max_tokens": 8000}
    assert (reply.text, reply.finish_reason, reply.prompt_tokens, reply.completion_tokens) == ("hello", "stop", 7, 3)
    usage = Usage()
    usage.add(reply)
    assert usage.as_dict() == {"llm_calls": 1, "prompt_tokens": 7, "completion_tokens": 3}
    rows = ledger(alpha)
    assert len(rows) == 1
    assert (rows[0].purpose, rows[0].job_id, rows[0].ok, rows[0].prompt_tokens) == ("plan", "job_1", True, 7)


def test_fast_calls_use_the_fast_model() -> None:
    gateway = Gateway(httpx.Response(200, json=completion(model="fast-model")))
    asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX, fast=True))
    assert gateway.body()["model"] == "fast-model"
    gateway = Gateway(httpx.Response(200, json=completion()))
    asyncio.run(gateway.client(llm_model_fast=None).chat(MESSAGES, ctx=CTX, fast=True))
    assert gateway.body()["model"] == "main-model"


def test_429_and_5xx_are_retried_with_backoff_one_two_four_seconds(alpha: TenantContext) -> None:
    gateway = Gateway(httpx.Response(429, text="slow down"), httpx.Response(503, text="busy"),
                      httpx.ReadTimeout("timed out"), httpx.Response(200, json=completion("finally")))
    reply = asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))
    assert reply.text == "finally"
    assert gateway.sleeps == [1.0, 2.0, 4.0]
    rows = ledger(alpha)
    assert [row.ok for row in rows] == [False, False, False, True]      # one ledger row per attempt
    assert [row.error_code for row in rows] == ["http_429", "http_503", "timeout", None]


def test_when_retries_run_out_the_gateway_is_unavailable() -> None:
    gateway = Gateway(httpx.Response(500, text="boom"))
    with pytest.raises(LLMUnavailable) as error:
        asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))
    assert error.value.code == "llm_unavailable"
    assert len(gateway.requests) == 4                                    # 1 + CONTENT0_LLM_MAX_RETRIES


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_is_an_auth_error_with_no_retry_and_no_key_in_the_message(status: int) -> None:
    gateway = Gateway(httpx.Response(status, text="bad key"))
    with pytest.raises(LLMAuthError) as error:
        asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))
    assert len(gateway.requests) == 1 and gateway.sleeps == []
    assert error.value.message == "The LLM gateway rejected the key. Check CONTENT0_LLM_API_KEY."
    assert KEY not in str(error.value.to_dict())


def test_max_tokens_is_dropped_for_the_rest_of_the_process_when_the_gateway_rejects_it() -> None:
    gateway = Gateway(httpx.Response(400, text='{"error": "unsupported parameter: max_tokens"}'),
                      httpx.Response(200, json=completion("ok")))
    client = gateway.client()
    assert asyncio.run(client.chat(MESSAGES, ctx=CTX)).text == "ok"
    assert "max_tokens" in gateway.body(0) and "max_tokens" not in gateway.body(1)
    asyncio.run(client.chat(MESSAGES, ctx=CTX))
    assert "max_tokens" not in gateway.body(2)


def test_another_4xx_is_an_error_without_retry() -> None:
    gateway = Gateway(httpx.Response(404, text="no such model"))
    with pytest.raises(LLMError) as error:
        asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))
    assert not isinstance(error.value, LLMUnavailable)
    assert len(gateway.requests) == 1


def test_an_unexpected_response_shape_is_an_error() -> None:
    gateway = Gateway(httpx.Response(200, json={"nothing": "useful"}))
    with pytest.raises(LLMError):
        asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))


def test_without_settings_the_call_fails_at_once_with_the_hint() -> None:
    client = OpenAICompatClient(Settings(_env_file=None))
    with pytest.raises(LLMNotConfigured) as error:
        asyncio.run(client.chat(MESSAGES, ctx=CTX))
    assert error.value.code == "llm_not_configured"
    assert error.value.hint == "Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env"


def test_the_ledger_of_one_tenant_is_invisible_to_another(alpha: TenantContext, beta: TenantContext) -> None:
    gateway = Gateway(httpx.Response(200, json=completion()))
    asyncio.run(gateway.client().chat(MESSAGES, ctx=CTX))
    assert len(ledger(alpha)) == 1
    assert ledger(beta) == []
