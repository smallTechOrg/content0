"""``uv run python -m content0.llm.check``: one minimal real call per configured model.

Prints ``LLM OK model=<slug> latency_ms=<n>`` per model. Never prints the key.
"""

from __future__ import annotations

import asyncio
import sys

from content0.config import ConfigError, Settings, get_settings
from content0.llm.client import LLM_HINT, CallContext, LLMError
from content0.llm.openai_compat import OpenAICompatClient
from content0.logging import configure_logging


async def check_models(settings: Settings) -> list[tuple[str, int]]:
    """(model, latency_ms) per configured model. Raises ``LLMError`` on the first failure."""
    client = OpenAICompatClient(settings)
    results: list[tuple[str, int]] = []
    for model in settings.llm_models:
        fast = model != settings.llm_model
        reply = await client.chat(
            [{"role": "user", "content": "Reply with the single word: ok"}],
            ctx=CallContext(tenant=settings.default_tenant, job_id=None, purpose="check"),
            temperature=0, max_tokens=64, fast=fast,
        )
        if not reply.text.strip() and reply.finish_reason != "length":
            raise LLMError(f"Model {model} answered with an empty reply.")
        results.append((model, reply.latency_ms))
    return results


def main() -> int:
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"LLM CHECK FAILED: {exc}")
        return 2
    configure_logging(settings.resolved_log_format, "WARNING")
    if not settings.llm_configured:
        print(f"LLM NOT CONFIGURED: {LLM_HINT}")
        return 2
    try:
        from content0.db.revision import is_at_head, upgrade_to_head

        if settings.auto_migrate and not is_at_head():
            upgrade_to_head()   # the usage ledger records the check
        results = asyncio.run(check_models(settings))
    except LLMError as exc:
        print(f"LLM CHECK FAILED: code={exc.code} {exc.message}")
        return 1
    for model, latency_ms in results:
        print(f"LLM OK model={model} latency_ms={latency_ms}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
