"""The HTTP client the borrowed-connection providers use to call Google and Figma.

``HTTP_FACTORY`` is the test seam: tests put an ``httpx.MockTransport`` (fake Drive, fake Figma) behind it. Requests
carry a borrowed token; nothing here logs a header or a body.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

TIMEOUT_S = 20.0
MAX_BYTES = 20 * 1024 * 1024          # one API answer or one downloaded file

# httpx drops ``Authorization`` when a redirect leads to another host, but not a header of the service's own
OWN_TOKEN_HEADERS = frozenset({"x-figma-token"})

HTTP_FACTORY: Callable[[], httpx.AsyncClient] | None = None


def client(timeout_s: float = TIMEOUT_S) -> httpx.AsyncClient:
    if HTTP_FACTORY is not None:
        return HTTP_FACTORY()
    return httpx.AsyncClient(timeout=timeout_s, follow_redirects=True,
                             headers={"User-Agent": "content0 (brand import)"})


class TooLarge(Exception):
    """An answer bigger than ``MAX_BYTES``."""


async def get(http: httpx.AsyncClient, url: str, *, headers: dict[str, str] | None = None,
              params: dict[str, str] | None = None) -> httpx.Response:
    """GET with a size bound. Raises ``httpx.HTTPError`` for transport failures and ``TooLarge``. A request that
    carries a service's own token header follows no redirect, so the token never reaches another host."""
    follow = False if OWN_TOKEN_HEADERS & {name.lower() for name in headers or {}} else httpx.USE_CLIENT_DEFAULT
    async with http.stream("GET", url, headers=headers, params=params, follow_redirects=follow) as response:
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise TooLarge(url)
            chunks.append(chunk)
        return httpx.Response(response.status_code, headers=response.headers, content=b"".join(chunks),
                              request=response.request)
