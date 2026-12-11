"""OpenAI-compatible gateway client with JSON parsing, one repair retry and usage tracking."""
import json
import os
import re
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class LLMError(Exception):
    pass


class LLMTruncated(LLMError):
    """The model hit its output-token limit; the reply is incomplete."""


DEFAULT_MAX_TOKENS = 8000
FAIL_LOG = Path(__file__).resolve().parent.parent / "data" / "llm_failures.log"


def log_failure(reason: str, content: str):
    """Keep the raw reply of failed calls so problems can be diagnosed (never logs the key)."""
    try:
        FAIL_LOG.parent.mkdir(parents=True, exist_ok=True)
        with FAIL_LOG.open("a") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · {reason} · {len(content)} chars\n{content[:20000]}\n")
    except OSError:
        pass


def config() -> dict:
    load_dotenv(ENV_FILE, override=True)  # pick up .env edits without a restart
    return {
        "base_url": os.getenv("CONTENT0_LLM_BASE_URL", "").rstrip("/"),
        "api_key": os.getenv("CONTENT0_LLM_API_KEY", ""),
        "model": os.getenv("CONTENT0_LLM_MODEL", ""),
        "max_tokens": int(os.getenv("CONTENT0_LLM_MAX_TOKENS") or DEFAULT_MAX_TOKENS),
    }


def configured() -> bool:
    c = config()
    return bool(c["base_url"] and c["api_key"] and c["model"])


class Usage:
    def __init__(self):
        self.prompt_tokens = self.completion_tokens = self.total_tokens = self.llm_calls = 0

    def add(self, u: dict):
        self.llm_calls += 1
        p, c = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        self.prompt_tokens += p
        self.completion_tokens += c
        self.total_tokens += int(u.get("total_tokens") or (p + c))

    def as_dict(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens, "llm_calls": self.llm_calls}


_max_tokens_unsupported = False


async def chat(messages: list[dict], temperature: float = 0.7) -> tuple[str, dict]:
    """Returns (content, usage). usage also carries 'finish_reason' when the gateway reports it."""
    global _max_tokens_unsupported
    cfg = config()
    if not (cfg["base_url"] and cfg["api_key"] and cfg["model"]):
        raise LLMError("LLM gateway not configured — set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and "
                       "CONTENT0_LLM_MODEL in .env")
    body = {"model": cfg["model"], "messages": messages, "temperature": temperature}
    if not _max_tokens_unsupported:
        body["max_tokens"] = cfg["max_tokens"]
    try:
        async with httpx.AsyncClient(timeout=240) as client:
            r = await client.post(f"{cfg['base_url']}/chat/completions",
                                  headers={"Authorization": f"Bearer {cfg['api_key']}"}, json=body)
            if r.status_code == 400 and "max_tokens" in body and "max_tokens" in r.text:
                # gateway/model rejects our max_tokens: fall back to its default from now on
                _max_tokens_unsupported = True
                body.pop("max_tokens")
                r = await client.post(f"{cfg['base_url']}/chat/completions",
                                      headers={"Authorization": f"Bearer {cfg['api_key']}"}, json=body)
    except httpx.TimeoutException as e:
        raise LLMError("The LLM gateway timed out — try again, or ask for fewer variants") from e
    except httpx.HTTPError as e:
        raise LLMError(f"Could not reach the LLM gateway ({type(e).__name__})") from e
    if r.status_code == 401:
        raise LLMError("The LLM gateway rejected the API key (401) — check CONTENT0_LLM_API_KEY")
    if r.status_code == 429:
        raise LLMError("The LLM gateway is rate-limiting us (429) — wait a moment and try again")
    if r.status_code != 200:
        raise LLMError(f"LLM gateway returned {r.status_code}: {r.text[:300]}")
    try:
        data = r.json()
        choice = data["choices"][0]
        content = choice["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LLMError("Unexpected response shape from the LLM gateway") from e
    usage = dict(data.get("usage") or {})
    usage["finish_reason"] = choice.get("finish_reason") or ""
    return content, usage


_decoder = json.JSONDecoder(strict=False)  # tolerate raw newlines/tabs inside strings (common in multi-line posts)


def parse_json(text: str):
    text = text.strip()
    m = re.match(r"^```(?:json)?\s*\n(.*)\n```\s*$", text, re.S)
    if m:
        text = m.group(1).strip()
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON in response")
    try:
        obj, _ = _decoder.raw_decode(text, min(starts))  # stops at the end of the first JSON value
        return obj
    except json.JSONDecodeError as e:
        raise ValueError(str(e)) from e


async def chat_json(messages: list[dict], usage: Usage, temperature: float = 0.7, label: str = "call"):
    content, u = await chat(messages, temperature)
    usage.add(u)
    try:
        return parse_json(content)
    except ValueError as e:
        if u.get("finish_reason") == "length":
            # asking again for the same oversized reply can't help; the caller should split the work
            log_failure(f"{label}: truncated at output limit", content)
            raise LLMTruncated(f"The model's reply for {label} was cut off at its output limit") from e
        log_failure(f"{label}: invalid JSON ({e})", content)
    repair = messages + [
        {"role": "assistant", "content": content},
        {"role": "user", "content": "That was not valid JSON. Reply again with ONLY the JSON object — no prose, "
                                    "no code fences, and escape line breaks inside strings as \\n."},
    ]
    content, u = await chat(repair, 0.2)
    usage.add(u)
    try:
        return parse_json(content)
    except ValueError as e:
        log_failure(f"{label}: invalid JSON after repair ({e})", content)
        if u.get("finish_reason") == "length":
            raise LLMTruncated(f"The model's reply for {label} was cut off at its output limit") from e
        raise LLMError(f"The model did not return valid JSON for {label} after a retry") from e
