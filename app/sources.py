import html
import re

import httpx

MAX_CHARS = 6000


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header).*?</\1>", " ", raw)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    text = re.sub(r"(?s)<[^>]+>", " ", raw)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    if title:
        text = f"TITLE: {html.unescape(title.group(1).strip())}\n{text}"
    return text[:MAX_CHARS]


async def fetch_sources(urls: list[str]) -> tuple[list[dict], list[str]]:
    sources, warnings = [], []
    async with httpx.AsyncClient(timeout=10, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (content0 agent)"}) as client:
        for url in urls:
            try:
                r = await client.get(url)
                r.raise_for_status()
                text = html_to_text(r.text)
                if len(text) < 50:
                    warnings.append(f"{url}: page had almost no readable text")
                    continue
                sources.append({"url": url, "text": text})
            except Exception as e:  # noqa: BLE001 — any fetch failure is a warning, not fatal
                warnings.append(f"{url}: could not fetch ({type(e).__name__})")
    return sources, warnings
