import json
import os
import re
import time

import httpx
from dotenv import load_dotenv

ENV_FILE = __import__("pathlib").Path(__file__).resolve().parent.parent / ".env"

PLATFORM_RULES = {
    "linkedin": "LinkedIn: 80-220 words, strong hook in the first line, short paragraphs, 0-3 hashtags at the end, professional but human.",
    "x": "X/Twitter: HARD LIMIT 280 characters including hashtags, punchy, 0-2 hashtags.",
}


class LLMError(Exception):
    pass


def config() -> dict:
    load_dotenv(ENV_FILE, override=True)  # pick up .env edits without a restart
    return {
        "base_url": os.getenv("CONTENT0_LLM_BASE_URL", "").rstrip("/"),
        "api_key": os.getenv("CONTENT0_LLM_API_KEY", ""),
        "model": os.getenv("CONTENT0_LLM_MODEL", ""),
    }


def build_messages(profile: dict, brief: str, platforms: list[str], variants: int,
                   sources: list[dict]) -> list[dict]:
    rules = "\n".join(f"- {PLATFORM_RULES[p]}" for p in platforms)
    system = (
        "You are the in-house social media writer for a company. Write posts that sound exactly like "
        "the brand voice guide, use ONLY facts from the company facts or the provided sources, and never "
        "invent numbers, customers or features. Respond with a single JSON object and nothing else."
    )
    src = "\n\n".join(f"[Source {i+1}] {s['url']}\n{s['text']}" for i, s in enumerate(sources)) or "(none)"
    user = f"""COMPANY: {profile.get('company') or '(unnamed)'}

BRAND VOICE & STYLE GUIDE:
{profile.get('voice') or '(none provided — use a clear, friendly, professional tone)'}

COMPANY & PRODUCT FACTS:
{profile.get('facts') or '(none provided)'}

SOURCES TO DRAW ON / REACT TO:
{src}

BRIEF:
{brief}

Write {variants} distinct variant(s) for EACH platform: {', '.join(platforms)}.
Each variant should take a different angle (e.g. story, insight, contrarian, data/proof, question).
Platform rules:
{rules}

Return JSON exactly in this shape:
{{"posts": [{{"platform": "linkedin|x", "angle": "short label", "text": "full post text incl. hashtags", "why": "one sentence on why this works"}}],
 "voice_check": {{"score": 1-10, "notes": "how well the set matches the brand voice"}},
 "unsupported_claims": ["any claim in the posts not backed by the facts/sources, or empty"],
 "followups": ["3 suggested next briefs"]}}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in response")
    return json.loads(text[start:end + 1])


async def chat(messages: list[dict], client: httpx.AsyncClient | None = None) -> tuple[str, dict]:
    cfg = config()
    if not (cfg["base_url"] and cfg["api_key"] and cfg["model"]):
        raise LLMError("LLM gateway not configured: set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY, CONTENT0_LLM_MODEL in .env")
    own = client is None
    client = client or httpx.AsyncClient(timeout=120)
    try:
        r = await client.post(
            f"{cfg['base_url']}/chat/completions",
            headers={"Authorization": f"Bearer {cfg['api_key']}"},
            json={"model": cfg["model"], "messages": messages, "temperature": 0.8},
        )
    except httpx.HTTPError as e:
        raise LLMError(f"Could not reach LLM gateway ({type(e).__name__})") from e
    finally:
        if own:
            await client.aclose()
    if r.status_code != 200:
        raise LLMError(f"LLM gateway returned {r.status_code}: {r.text[:300]}")
    data = r.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError("Unexpected response shape from LLM gateway") from e
    return content, data.get("usage") or {}


def _add_usage(a: dict, b: dict) -> dict:
    keys = set(a) | set(b)
    return {k: (a.get(k) or 0) + (b.get(k) or 0) for k in keys if isinstance(a.get(k, 0), int) and isinstance(b.get(k, 0), int)}


async def generate(profile: dict, brief: str, platforms: list[str], variants: int,
                   sources: list[dict]) -> dict:
    t0 = time.monotonic()
    messages = build_messages(profile, brief, platforms, variants, sources)
    content, usage = await chat(messages)
    try:
        result = parse_json(content)
    except ValueError:
        repair = messages + [
            {"role": "assistant", "content": content},
            {"role": "user", "content": "That was not valid JSON. Return ONLY the JSON object in the requested shape."},
        ]
        content, usage2 = await chat(repair)
        usage = _add_usage(usage, usage2)
        try:
            result = parse_json(content)
        except ValueError as e:
            raise LLMError("Model did not return valid JSON after a retry") from e

    posts = []
    for p in result.get("posts") or []:
        if not isinstance(p, dict) or not p.get("text"):
            continue
        platform = str(p.get("platform", "")).lower().replace("twitter", "x")
        post = {"platform": platform, "angle": p.get("angle", ""), "text": p["text"].strip(),
                "why": p.get("why", ""), "chars": len(p["text"].strip()), "warnings": []}
        if platform == "x" and post["chars"] > 280:
            post["warnings"].append(f"Over X's 280-character limit ({post['chars']})")
        posts.append(post)
    if not posts:
        raise LLMError("Model returned no posts")
    return {
        "posts": posts,
        "voice_check": result.get("voice_check") or {},
        "unsupported_claims": [c for c in (result.get("unsupported_claims") or []) if c],
        "followups": result.get("followups") or [],
        "usage": usage,
        "latency_s": round(time.monotonic() - t0, 2),
        "model": config()["model"],
    }
