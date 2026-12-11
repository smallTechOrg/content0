"""Turning URLs and uploaded files into plain text the agent can read."""
import html
import io
import re

import httpx

MAX_SOURCE_CHARS = 8000
MAX_DOC_CHARS = 200_000


def html_to_text(raw: str, limit: int = MAX_SOURCE_CHARS) -> tuple[str, str]:
    """Returns (title, text)."""
    title_m = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""
    raw = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form|aside)\b.*?</\1>", " ", raw)
    main = re.search(r"(?is)<(article|main)\b.*?</\1>", raw)
    if main and len(main.group(0)) > 500:
        raw = main.group(0)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|br|tr)>|<br\s*/?>", "\n", raw)
    text = re.sub(r"(?s)<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return title, text[:limit]


async def fetch_url(url: str, limit: int = MAX_SOURCE_CHARS) -> dict:
    async with httpx.AsyncClient(timeout=15, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; content0/0.2)"}) as client:
        r = await client.get(url)
        r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        text = pdf_to_text(r.content)[:limit]
        title = url.rsplit("/", 1)[-1]
    else:
        title, text = html_to_text(r.text, limit)
    if len(text) < 80:
        raise ValueError("page had almost no readable text (it may need JavaScript or a login)")
    return {"url": url, "title": title or url, "text": text}


async def fetch_sources(urls: list[str]) -> tuple[list[dict], list[str]]:
    sources, warnings = [], []
    for url in urls:
        try:
            sources.append(await fetch_url(url))
        except httpx.HTTPStatusError as e:
            warnings.append(f"{url} — returned HTTP {e.response.status_code}")
        except Exception as e:  # noqa: BLE001 — a bad source is a warning, never fatal
            warnings.append(f"{url} — {e if isinstance(e, ValueError) else type(e).__name__}")
    return sources, warnings


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join((p.extract_text() or "") for p in reader.pages).strip()


def file_to_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        text = pdf_to_text(data)
    elif name.endswith((".html", ".htm")):
        text = html_to_text(data.decode("utf-8", "replace"), MAX_DOC_CHARS)[1]
    elif name.endswith((".txt", ".md", ".markdown", ".csv", ".json")):
        text = data.decode("utf-8", "replace")
    else:
        raise ValueError("Unsupported file type — use PDF, TXT, MD, HTML or CSV")
    text = text.strip()
    if not text:
        raise ValueError("No readable text found in the file (scanned PDFs aren't supported yet)")
    return text[:MAX_DOC_CHARS]
