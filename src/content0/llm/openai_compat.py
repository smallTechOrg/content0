"""``OpenAICompatClient``: POST ``{base}/chat/completions`` with retries. No provider SDK."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

import anyio
import httpx

from content0.config import Settings
from content0.llm import ledger
from content0.llm.client import (
    CallContext,
    LLMAuthError,
    LLMError,
    LLMNotConfigured,
    LLMReply,
    LLMUnavailable,
)

BACKOFF_SECONDS = (1.0, 2.0, 4.0)
_RETRY_STATUSES = frozenset({408, 409, 425, 429})


class OpenAICompatClient:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None,
                 sleep: Callable[[float], Any] | None = None) -> None:
        self._settings = settings
        self._transport = transport
        self._sleep = sleep or asyncio.sleep
        self._max_tokens_unsupported = False   # set once the gateway rejects max_tokens (ported)

    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply:
        settings = self._settings
        if not settings.llm_configured:
            raise LLMNotConfigured()
        model = (settings.llm_fast_model if fast else settings.llm_model) or ""
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if not self._max_tokens_unsupported:
            body["max_tokens"] = max_tokens or settings.llm_max_tokens
        input_summary = ledger.summary(_last_user_text(messages))
        attempts = max(1, settings.llm_max_retries + 1)
        last_error: LLMError = LLMUnavailable("The LLM gateway did not answer.")

        async with httpx.AsyncClient(timeout=settings.llm_timeout_s, transport=self._transport) as http:
            for attempt in range(1, attempts + 1):
                started = time.monotonic()
                try:
                    response = await self._post(http, body)
                except httpx.TimeoutException:
                    last_error = LLMUnavailable("The LLM gateway timed out.")
                    await self._failed(ctx, model, attempt, started, input_summary, "timeout")
                except httpx.HTTPError as exc:
                    last_error = LLMUnavailable(f"Could not reach the LLM gateway ({type(exc).__name__}).")
                    await self._failed(ctx, model, attempt, started, input_summary, "unreachable")
                else:
                    status = response.status_code
                    if status in (401, 403):
                        await self._failed(ctx, model, attempt, started, input_summary, "llm_auth")
                        raise LLMAuthError()
                    if status == 200:
                        return await self._reply(ctx, response, model, attempt, started, input_summary)
                    if status in _RETRY_STATUSES or status >= 500:
                        last_error = LLMUnavailable(f"The LLM gateway answered {status}.")
                        await self._failed(ctx, model, attempt, started, input_summary, f"http_{status}")
                    else:
                        await self._failed(ctx, model, attempt, started, input_summary, f"http_{status}")
                        raise LLMError(f"The LLM gateway refused the request ({status}).")
                if attempt < attempts:
                    await self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)])
        raise last_error

    async def _post(self, http: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
        settings = self._settings
        url = f"{settings.llm_base_url}/chat/completions"
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        headers = {"Authorization": f"Bearer {key}"}
        response = await http.post(url, headers=headers, json=body)
        if response.status_code == 400 and "max_tokens" in body and "max_tokens" in response.text:
            # The gateway or model rejects our max_tokens: use its default for the rest of the process.
            self._max_tokens_unsupported = True
            body.pop("max_tokens")
            response = await http.post(url, headers=headers, json=body)
        return response

    async def _reply(self, ctx: CallContext, response: httpx.Response, model: str, attempt: int,
                     started: float, input_summary: str) -> LLMReply:
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
            usage = data.get("usage") or {}
            reply = LLMReply(
                text=text, finish_reason=str(choice.get("finish_reason") or ""),
                model=str(data.get("model") or model), prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0), latency_ms=latency_ms,
            )
        except (ValueError, KeyError, IndexError, TypeError):
            await self._failed(ctx, model, attempt, started, input_summary, "bad_shape")
            raise LLMError("The LLM gateway answered in an unexpected shape.") from None
        await anyio.to_thread.run_sync(lambda: ledger.record_call(
            ctx, model=reply.model, attempt=attempt, prompt_tokens=reply.prompt_tokens,
            completion_tokens=reply.completion_tokens, latency_ms=latency_ms,
            finish_reason=reply.finish_reason, input_summary=input_summary,
            output_summary=ledger.summary(reply.text),
        ))
        return reply

    async def _failed(self, ctx: CallContext, model: str, attempt: int, started: float,
                      input_summary: str, error_code: str) -> None:
        latency_ms = int((time.monotonic() - started) * 1000)
        await anyio.to_thread.run_sync(lambda: ledger.record_call(
            ctx, model=model, attempt=attempt, latency_ms=latency_ms, input_summary=input_summary,
            error_code=error_code,
        ))


def _last_user_text(messages: list[dict]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""
