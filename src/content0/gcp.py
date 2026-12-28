"""Google Cloud access for the production runtime (A181): an access token from the metadata server of the Cloud
Run instance (the runtime service account), and one small retrying HTTP helper. No Google SDK: the two APIs
content0 calls (Cloud Storage, Cloud Tasks) are plain JSON over HTTPS, the same way scraper0 does it."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

METADATA_TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
ATTEMPTS = 3


class MetadataToken:
    """The runtime service account's access token, cached until a minute before it expires."""

    def __init__(self, url: str = METADATA_TOKEN_URL, client: httpx.Client | None = None) -> None:
        self._url = url
        self._client = client
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def __call__(self) -> str:
        with self._lock:
            if self._token is None or time.monotonic() >= self._expires_at:
                client = self._client or httpx.Client(timeout=5)
                try:
                    response = client.get(self._url, headers={"Metadata-Flavor": "Google"})
                    response.raise_for_status()
                    body = response.json()
                finally:
                    if self._client is None:
                        client.close()
                self._token = str(body["access_token"])
                self._expires_at = time.monotonic() + max(0, int(body.get("expires_in", 300)) - 60)
            return self._token


TokenProvider = Callable[[], str]


def request(client: httpx.Client, token: TokenProvider, method: str, url: str, *,
            headers: dict[str, str] | None = None, sleep: Callable[[float], None] = time.sleep,
            **kwargs: Any) -> httpx.Response:
    """One Google API call with the bearer token, retried on 408, 429, 5xx and connection errors (three
    attempts, short backoff). The last answer is returned as it is: the caller decides what a 404 or 409 means."""
    for attempt in range(ATTEMPTS):
        last = attempt == ATTEMPTS - 1
        try:
            response = client.request(method, url, headers={**(headers or {}), "Authorization": f"Bearer {token()}"},
                                      **kwargs)
        except httpx.TransportError:
            if last:
                raise
        else:
            if response.status_code not in RETRY_STATUSES or last:
                return response
        sleep(0.5 * 2**attempt)
    raise AssertionError("unreachable")  # pragma: no cover
