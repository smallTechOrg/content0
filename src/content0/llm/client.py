"""``LLMClient`` port, its value types and the error hierarchy."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel

from content0.errors import AppError

LLM_HINT = "Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env"


class CallContext(BaseModel):
    tenant: str
    job_id: str | None = None
    purpose: str            # the step tag, e.g. "plan"


class LLMReply(BaseModel):
    text: str
    finish_reason: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


class Usage:
    """Running totals of one job (or one request)."""

    def __init__(self) -> None:
        self.llm_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def add(self, reply: LLMReply) -> None:
        self.llm_calls += 1
        self.prompt_tokens += reply.prompt_tokens
        self.completion_tokens += reply.completion_tokens

    def as_dict(self) -> dict[str, int]:
        return {"llm_calls": self.llm_calls, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens}


class LLMError(AppError):
    code = "llm_error"
    status = 502

    def __init__(self, message: str = "The language model call failed.", *, hint: str | None = None) -> None:
        super().__init__(None, message, hint)


class LLMNotConfigured(LLMError):
    code = "llm_not_configured"
    status = 409

    def __init__(self) -> None:
        super().__init__("The LLM gateway is not configured.", hint=LLM_HINT)


class LLMAuthError(LLMError):
    """401 / 403. Never retried."""

    code = "llm_auth"

    def __init__(self) -> None:
        super().__init__("The LLM gateway rejected the key. Check CONTENT0_LLM_API_KEY.")


class LLMUnavailable(LLMError):
    """Timeout, 429 or 5xx after the retries."""

    code = "llm_unavailable"
    status = 503


class LLMTruncated(LLMError):
    """finish_reason == "length": the reply was cut off. The caller must split the work."""

    code = "llm_truncated"


class LLMInvalidOutput(LLMError):
    """Not valid JSON, or the wrong shape, after one repair."""

    code = "llm_invalid_output"


class LLMClient(Protocol):
    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply: ...
