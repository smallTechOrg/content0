"""Tolerant JSON parsing and ``chat_json`` (one repair retry; truncation is never repaired)."""

from __future__ import annotations

import json
import re
from typing import Any

import anyio
from pydantic import BaseModel, ValidationError

from content0.llm.client import CallContext, LLMClient, LLMInvalidOutput, LLMReply, LLMTruncated, Usage
from content0.logging import get_logger

log = get_logger(__name__)

FAILURE_KEEP_CHARS = 20_000
_FENCE = re.compile(r"^```(?:json|JSON)?\s*\n(.*)\n```\s*$", re.S)
# strict=False tolerates raw newlines and tabs inside strings (common in multi-line captions).
_DECODER = json.JSONDecoder(strict=False)

REPAIR_JSON = ("That was not valid JSON ({error}). Reply again with ONLY the JSON value: no prose, no code "
               "fences, and escape line breaks inside strings as \\n.")
REPAIR_SCHEMA = ("That JSON does not have the required shape:\n{error}\nReply again with ONLY the corrected "
                 "JSON value: no prose, no code fences.")


def parse_json(text: str) -> Any:
    """Code fences stripped; the first JSON value in the text; raises ``ValueError`` when there is none."""
    text = text.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    starts = [index for index in (text.find("{"), text.find("[")) if index != -1]
    if not starts:
        raise ValueError("no JSON in the reply")
    try:
        value, _end = _DECODER.raw_decode(text, min(starts))   # stops at the end of the first JSON value
    except json.JSONDecodeError as exc:
        raise ValueError(str(exc)) from exc
    return value


def _check(reply: LLMReply, schema: type[BaseModel] | None) -> Any:
    value = parse_json(reply.text)
    if schema is not None:
        return schema.model_validate(value)
    return value


def _schema_error(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors()[:12]:
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        lines.append(f"- {location}: {error['msg']}")
    return "\n".join(lines)


async def chat_json(llm: LLMClient, messages: list[dict], *, ctx: CallContext, usage: Usage,
                    temperature: float = 0.7, fast: bool = False,
                    schema: type[BaseModel] | None = None) -> Any:
    """One call, parsed tolerantly. On invalid JSON or a ``schema`` error: one repair call with the error
    appended. A reply cut off at the output limit raises ``LLMTruncated`` with no repair (asking again for
    the same oversized reply cannot help). Returns the parsed value, or the ``schema`` instance."""
    reply = await llm.chat(messages, ctx=ctx, temperature=temperature, fast=fast)
    usage.add(reply)
    try:
        return _check(reply, schema)
    except (ValueError, ValidationError) as exc:
        if reply.finish_reason == "length":
            await _keep_failure(ctx, "truncated at the output limit", reply.text)
            raise LLMTruncated(f"The model's reply for {ctx.purpose} was cut off at its output limit.") from None
        if isinstance(exc, ValidationError):
            instruction = REPAIR_SCHEMA.format(error=_schema_error(exc))
        else:
            instruction = REPAIR_JSON.format(error=str(exc)[:200])
        await _keep_failure(ctx, "invalid output", reply.text)

    repair = [*messages, {"role": "assistant", "content": reply.text}, {"role": "user", "content": instruction}]
    reply = await llm.chat(repair, ctx=ctx, temperature=0.2, fast=fast)
    usage.add(reply)
    try:
        return _check(reply, schema)
    except (ValueError, ValidationError):
        await _keep_failure(ctx, "invalid output after repair", reply.text)
        if reply.finish_reason == "length":
            raise LLMTruncated(f"The model's reply for {ctx.purpose} was cut off at its output limit.") from None
        raise LLMInvalidOutput(f"The model did not return a usable answer for {ctx.purpose} after a retry.") from None


async def _keep_failure(ctx: CallContext, reason: str, text: str) -> None:
    """Keep the raw reply of a failed parse in the tenant's file store (kind ``llm_failure``), not in logs."""
    log.warning("llm_parse_failed", purpose=ctx.purpose, reason=reason, chars=len(text), tenant=ctx.tenant,
                job_id=ctx.job_id)

    def _store() -> None:
        from content0.deps import get_deps
        from content0.tenancy.context import system_context

        data = text[:FAILURE_KEEP_CHARS].encode("utf-8", errors="replace")
        get_deps().files.put(system_context(ctx.tenant), kind="llm_failure", data=data, ext="txt",
                             mime="text/plain", meta={"purpose": ctx.purpose, "reason": reason,
                                                      "job_id": ctx.job_id})

    try:
        await anyio.to_thread.run_sync(_store)
    except Exception as exc:  # never let bookkeeping hide the real failure
        log.warning("llm_failure_not_kept", error=type(exc).__name__)
