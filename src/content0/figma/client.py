"""Figma's REST API for premade posts: a file's pages and top-level frames, and frames as PNG.

Figma limits these calls hard for people with a View or Collab seat (about 20 a month; 10 to 20 a minute for a Dev or
Full seat), so callers ask for everything in as few calls as they can and content0 keeps what it read (A234).
Errors are ``AppError`` in plain words. Nothing here logs a token or a body.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from content0.errors import AppError, Conflict, NotFound
from content0.figma.connection import token_refused
from content0.logging import get_logger
from content0.providers.base import BorrowedToken
from content0.providers.zer0 import http

log = get_logger(__name__)

TIMEOUT_S = 90.0                 # Figma renders the frames before it answers
IDS_PER_CALL = 60
SMALLEST_SPLIT = 8               # a batch Figma cannot render in time is halved down to this many
DOWNLOADS = 6
_LOCAL = ("127.0.0.1", "localhost", "::1")


def _wait_words(seconds: float) -> str:
    if seconds < 90:
        return "in a minute"
    if seconds < 5400:
        return f"in about {round(seconds / 60)} minutes"
    if seconds < 172_800:
        return f"in about {round(seconds / 3600)} hours"
    return f"in about {round(seconds / 86_400)} days"


def rate_limited(headers: httpx.Headers) -> AppError:
    try:
        seconds = float(headers.get("retry-after") or 60)
    except ValueError:
        seconds = 60
    when = _wait_words(seconds)
    if (headers.get("x-figma-rate-limit-type") or "").lower() == "low":
        return AppError("figma_limit", f"Figma's monthly limit for this account is used up. It frees up {when}.",
                        hint="This Figma account has a View or Collab seat, which may read only a few files a month. A "
                             "token from an account with a Dev or Full seat has no such limit.", status=503)
    return AppError("figma_limit", f"Figma is limiting requests. Try again {when}.", status=503)


class FigmaClient:
    def __init__(self, http_client: httpx.AsyncClient, token: BorrowedToken, base: str) -> None:
        self.http = http_client
        self.token = token
        self.base = base.rstrip("/")

    async def _json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        try:
            answer = await http.get(self.http, f"{self.base}{path}", headers=self.token.headers(), params=params)
        except http.TooLarge as exc:
            raise Conflict("figma_too_large", "This Figma file is too large to read whole.",
                           hint="Keep the finished posts in a file of their own and add that one.") from exc
        except httpx.TimeoutException as exc:
            raise AppError("figma_unavailable", "Figma took too long to answer. Try again, with fewer posts at a time.",
                           status=503) from exc
        except httpx.HTTPError as exc:
            raise AppError("figma_unavailable", "Figma could not be reached. Try again shortly.", status=503) from exc
        if answer.status_code != 200:
            raise self._problem(answer)
        try:
            data = answer.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise AppError("figma_unavailable", "Figma gave an answer content0 cannot read. Try again shortly.",
                           status=503)
        return data

    def _problem(self, answer: httpx.Response) -> AppError:
        status, body = answer.status_code, answer.text[:2000]
        log.info("figma_refused", status=status)
        if status == 429:
            return rate_limited(answer.headers)
        if token_refused(status, body):
            return Conflict("figma_token", "Figma no longer accepts the token content0 has.",
                            hint="Paste a new Figma token.")
        if status in (401, 403) and "scope" in body.lower():
            return Conflict("figma_token", "The Figma token may not read files.",
                            hint="Make a new token and tick \"File content: read\".")
        who = f" ({self.token.account})" if self.token.account else ""
        if status in (401, 403, 404):
            return NotFound(f"The connected Figma account{who} cannot open this file.", code="figma_no_access",
                            hint="Check the link, and share the file with that Figma account (view access is enough).")
        if status == 400:
            return AppError("figma_render", "Figma could not prepare these frames. Try fewer at a time.", status=502)
        return AppError("figma_unavailable", f"Figma answered with an error ({status}). Try again shortly.", status=503)

    async def file(self, key: str) -> dict[str, Any]:
        """The file's name, version, pages and their top-level objects (no layers)."""
        return await self._json(f"/files/{key}", {"depth": "2"})

    async def children(self, key: str, ids: list[str]) -> dict[str, dict[str, Any]]:
        """The nodes with their direct children (for sections)."""
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), IDS_PER_CALL):
            data = await self._json(f"/files/{key}/nodes", {"ids": ",".join(ids[start:start + IDS_PER_CALL]),
                                                            "depth": "1"})
            for node_id, entry in (data.get("nodes") or {}).items():
                if isinstance(entry, dict) and isinstance(entry.get("document"), dict):
                    found[node_id] = entry["document"]
        return found

    async def images(self, key: str, ids: Iterable[str], scale: float) -> dict[str, bytes]:
        """PNG bytes per node id; a frame Figma could not draw is left out."""
        wanted = list(dict.fromkeys(ids))
        urls: dict[str, str] = {}
        for start in range(0, len(wanted), IDS_PER_CALL):
            urls.update(await self._image_urls(key, wanted[start:start + IDS_PER_CALL], scale))
        gate = asyncio.Semaphore(DOWNLOADS)

        async def fetch(node_id: str, url: str) -> tuple[str, bytes | None]:
            async with gate:
                try:
                    answer = await http.get(self.http, url)          # a signed link: no token goes with it
                except (httpx.HTTPError, http.TooLarge) as exc:
                    log.info("figma_image_failed", error=type(exc).__name__)
                    return node_id, None
            good = answer.status_code == 200 and answer.content.startswith(b"\x89PNG")
            return node_id, answer.content if good else None

        done = await asyncio.gather(*(fetch(node_id, url) for node_id, url in urls.items()))
        return {node_id: data for node_id, data in done if data}

    async def _image_urls(self, key: str, ids: list[str], scale: float) -> dict[str, str]:
        params = {"ids": ",".join(ids), "format": "png", "scale": f"{scale:g}", "use_absolute_bounds": "false"}
        try:
            data = await self._json(f"/images/{key}", params)
        except AppError as exc:
            if exc.code != "figma_render" or len(ids) <= SMALLEST_SPLIT:
                raise
            half = len(ids) // 2
            return {**await self._image_urls(key, ids[:half], scale), **await self._image_urls(key, ids[half:], scale)}
        found = {}
        for node_id, url in (data.get("images") or {}).items():
            if isinstance(url, str) and (url.startswith("https://") or self._local(url)):
                found[node_id] = url
        return found

    def _local(self, url: str) -> bool:
        """A plain-http download link only from a fake Figma on this machine."""
        return urlsplit(url).hostname in _LOCAL and urlsplit(self.base).hostname in _LOCAL
