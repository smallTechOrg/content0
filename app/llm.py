"""OpenAI-compatible gateway client with JSON parsing, one repair retry and usage tracking."""
import json
import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class LLMError(Exception):
    pass


def config() -> dict:
    load_dotenv(ENV_FILE, override=True)  # pick up .env edits without a restart
    return {
        "base_url": os.getenv("CONTENT0_LLM_BASE_URL", "").rstrip("/"),
        "api_key": os.getenv("CONTENT0_LLM_API_KEY", ""),
        "model": os.getenv("CONTENT0_LLM_MODEL", ""),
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


async def chat(messages: list[dict], temperature: float = 0.7) -> tuple[str, dict]:
    cfg = config()
    if not (cfg["base_url"] and cfg["api_key"] and cfg["model"]):
        raise LLMError("LLM gateway not configured — set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and "
                       "CONTENT0_LLM_MODEL in .env")
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            r = await client.post(
                f"{cfg['base_url']}/chat/completions",
                headers={"Authorization": f"Bearer {cfg['api_key']}"},
                json={"model": cfg["model"], "messages": messages, "temperature": temperature},
            )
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
        content = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LLMError("Unexpected response shape from the LLM gateway") from e
    return content, data.get("usage") or {}


def parse_json(text: str):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise ValueError("no JSON in response")
    end = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[start:end + 1])


async def chat_json(messages: list[dict], usage: Usage, temperature: float = 0.7):
    content, u = await chat(messages, temperature)
    usage.add(u)
    try:
        return parse_json(content)
    except ValueError:
        repair = messages + [
            {"role": "assistant", "content": content},
            {"role": "user", "content": "That was not valid JSON. Reply with ONLY the JSON, no prose, no code fences."},
        ]
        content, u = await chat(repair, 0.2)
        usage.add(u)
        try:
            return parse_json(content)
        except ValueError as e:
            raise LLMError("The model did not return valid JSON after a retry") from e
