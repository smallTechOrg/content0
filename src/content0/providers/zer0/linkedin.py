"""The LinkedIn page publisher (P4-L): the tenant's own LinkedIn app, connected and held in Zer0, lent to content0.

Owner decision 2026-12-22 (A208, which narrows A52): a LinkedIn company page is posted through LinkedIn's
Community Management API with a token Zer0 lends (``audience=linkedin``, scopes ``linkedin:post`` and
``linkedin:read``; the answer names the page's ``organization_urn``). Nothing is stored: the token lives in memory
until shortly before its lease ends. The ready-to-post pack stays the fallback for every channel and every failure.

Calls (REST, ``LinkedIn-Version: <CONTENT0_LINKEDIN_VERSION>``, ``X-Restli-Protocol-Version: 2.0.0``):
- image: ``POST /rest/images?action=initializeUpload`` -> PUT the bytes to ``uploadUrl``;
- document (a carousel's PDF): ``POST /rest/documents?action=initializeUpload`` -> PUT;
- video: ``POST /rest/videos?action=initializeUpload`` -> PUT each part -> ``POST /rest/videos?action=finalizeUpload``
  with the parts' ETags;
- the post: ``POST /rest/posts`` (author = the page, commentary = the caption with its hashtags, little-text
  escaped) -> the post URN in ``x-restli-id`` -> ``https://www.linkedin.com/feed/update/<urn>``;
- the page's recent posts: ``GET /rest/posts?q=author&author=<urn>`` (for "already said").
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from content0.clock import utc_now
from content0.contracts.api import ChannelPack
from content0.contracts.base import ErrorInfo
from content0.logging import get_logger
from content0.providers.base import ConnectionState, PublishRequest, PublishResult, SourceError
from content0.providers.zer0 import http
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

TARGET = "linkedin"
POST_SCOPES = ["linkedin:post"]
READ_SCOPES = ["linkedin:read"]
FEED_URL = "https://www.linkedin.com/feed/update/"
NOT_CONNECTED = ("No LinkedIn page is connected. Connect your LinkedIn app and page in Zer0, or post from the "
                 "ready-to-post pack.")
RECONNECT = "The LinkedIn connection has expired or was revoked. Reconnect the LinkedIn page in Zer0, then retry."
RATE_LIMITED = "LinkedIn's rate limit was reached. content0 tries again later; you can also post from the pack."
UNAVAILABLE = "LinkedIn did not answer. content0 tries again later; you can also post from the pack."
# little text format: these characters must be escaped in commentary
_RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")
_HASHTAG = re.compile(r"(?<![\w&/])#(\w*[^\W\d]\w*)")


def commentary(caption: str) -> str:
    """The caption in LinkedIn's little text format: reserved characters escaped, each hashtag written as the
    hashtag template so it stays a hashtag (A209)."""
    parts: list[str] = []
    last = 0
    for found in _HASHTAG.finditer(caption):
        parts.append(_RESERVED.sub(r"\\\1", caption[last:found.start()]))
        parts.append("{hashtag|\\#|" + found.group(1) + "}")
        last = found.end()
    parts.append(_RESERVED.sub(r"\\\1", caption[last:]))
    return "".join(parts)


class LinkedInError(Exception):
    """A LinkedIn answer that is not a success, in plain words, with whether a retry can help."""

    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


@dataclass
class LinkedInApi:
    """The few REST calls content0 makes, with a borrowed token. ``base`` and ``version`` come from settings."""

    token: str
    base: str
    version: str

    def _headers(self, json_body: bool = True) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}", "LinkedIn-Version": self.version,
                   "X-Restli-Protocol-Version": "2.0.0"}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    @staticmethod
    def _check(response: httpx.Response, what: str) -> httpx.Response:
        if response.status_code < 300:
            return response
        try:
            detail = str(response.json().get("message") or "")[:300]
        except ValueError:
            detail = ""
        if response.status_code == 401:
            raise LinkedInError("linkedin_reconnect", RECONNECT, retryable=False)
        if response.status_code == 403:
            raise LinkedInError("linkedin_forbidden", "LinkedIn refused to " + what + ": the connected person must "
                                "be an admin of the page and the app needs the Community Management API. "
                                + detail, retryable=False)
        if response.status_code == 429:
            raise LinkedInError("linkedin_rate_limited", RATE_LIMITED, retryable=True)
        if response.status_code >= 500:
            raise LinkedInError("linkedin_unavailable", UNAVAILABLE, retryable=True)
        raise LinkedInError("linkedin_refused", f"LinkedIn refused to {what}: {detail or response.status_code}.",
                            retryable=False)

    async def _initialize(self, client: httpx.AsyncClient, kind: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await client.post(f"{self.base}/rest/{kind}?action=initializeUpload", headers=self._headers(),
                                     json={"initializeUploadRequest": body})
        return self._check(response, f"start the {kind[:-1]} upload").json().get("value") or {}

    async def _put(self, client: httpx.AsyncClient, url: str, data: bytes, what: str) -> httpx.Response:
        response = await client.put(url, content=data, headers={"Authorization": f"Bearer {self.token}",
                                                                "Content-Type": "application/octet-stream"})
        return self._check(response, f"upload the {what}")

    async def upload_image(self, client: httpx.AsyncClient, owner: str, data: bytes) -> str:
        value = await self._initialize(client, "images", {"owner": owner})
        await self._put(client, value["uploadUrl"], data, "image")
        return str(value["image"])

    async def upload_document(self, client: httpx.AsyncClient, owner: str, data: bytes) -> str:
        value = await self._initialize(client, "documents", {"owner": owner})
        await self._put(client, value["uploadUrl"], data, "document")
        return str(value["document"])

    async def upload_video(self, client: httpx.AsyncClient, owner: str, data: bytes) -> str:
        value = await self._initialize(client, "videos", {"owner": owner, "fileSizeBytes": len(data),
                                                          "uploadCaptions": False, "uploadThumbnail": False})
        etags: list[str] = []
        for part in value.get("uploadInstructions") or []:
            first, last = int(part["firstByte"]), int(part["lastByte"])
            response = await self._put(client, part["uploadUrl"], data[first:last + 1], "video")
            etags.append(response.headers.get("etag", ""))
        response = await client.post(f"{self.base}/rest/videos?action=finalizeUpload", headers=self._headers(),
                                     json={"finalizeUploadRequest": {"video": value["video"],
                                                                     "uploadToken": value.get("uploadToken", ""),
                                                                     "uploadedPartIds": etags}})
        self._check(response, "finish the video upload")
        return str(value["video"])

    async def create_post(self, client: httpx.AsyncClient, author: str, text: str,
                          content: dict[str, Any] | None) -> str:
        body: dict[str, Any] = {
            "author": author, "commentary": text, "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False,
        }
        if content:
            body["content"] = content
        response = self._check(await client.post(f"{self.base}/rest/posts", headers=self._headers(), json=body),
                               "create the post")
        urn = response.headers.get("x-restli-id") or response.headers.get("x-linkedin-id") or ""
        if not urn:
            raise LinkedInError("linkedin_no_id", "LinkedIn accepted the post but gave no id; check the page before "
                                "posting again.", retryable=False)
        return urn

    async def recent_posts(self, client: httpx.AsyncClient, author: str, count: int = 50) -> list[dict[str, Any]]:
        response = await client.get(f"{self.base}/rest/posts?q=author&author={quote(author, safe='')}"
                                    f"&count={count}&sortBy=LAST_MODIFIED", headers=self._headers(False))
        return list(self._check(response, "read the page's posts").json().get("elements") or [])


def _files_of(pack: ChannelPack, role: str) -> list[str]:
    return [item.file.id for item in pack.files if item.role == role]


class LinkedInPagePublisher:
    """``Publisher`` for LinkedIn company pages through the tenant's own app lent by Zer0 (A208)."""

    key = "linkedin"
    channels: frozenset[str] = frozenset({"linkedin"})

    def __init__(self, settings: Any) -> None:
        self.settings = settings

    def _connections(self):  # noqa: ANN202
        from content0.deps import get_deps

        return get_deps().providers.connections

    def state(self, ctx: TenantContext) -> ConnectionState:
        found = self._connections().state(ctx, TARGET)
        if found.state == "connected":
            return found
        reason = found.reason if found.reason and "LinkedIn" in found.reason else NOT_CONNECTED
        return ConnectionState(state=found.state, reason=reason, action_url=found.action_url)

    def state_for(self, ctx: TenantContext, on_behalf_of: str | None) -> ConnectionState:
        """The state for the person a scheduled hand-off acts for."""
        connections = self._connections()
        if not hasattr(connections, "state_for"):
            return self.state(ctx)
        found = connections.state_for(ctx, TARGET, on_behalf_of)
        return found if found.state == "connected" else ConnectionState(
            state=found.state, reason=NOT_CONNECTED, action_url=found.action_url)

    def api(self, token: str) -> LinkedInApi:
        return LinkedInApi(token=token, base=self.settings.linkedin_api_base.rstrip("/"),
                           version=self.settings.linkedin_version)

    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult:
        from content0.deps import get_deps

        def failed(code: str, message: str, retryable: bool) -> PublishResult:
            return PublishResult(status="failed", retryable=retryable, error=ErrorInfo(code=code, message=message))

        if request.pack.channel not in self.channels:
            return failed("publisher_channel", "This publisher posts to LinkedIn pages only.", False)
        try:
            token = await self._connections().access_token(ctx, TARGET, POST_SCOPES,
                                                           on_behalf_of=request.on_behalf_of)
        except SourceError as exc:
            retry = exc.code == "connection_unavailable"
            return failed("linkedin_not_connected" if not retry else "connection_unavailable",
                          exc.message if "LinkedIn" in exc.message else NOT_CONNECTED, retry)
        author = token.organization_urn
        if not author:
            return failed("linkedin_no_page", "Zer0 lent the LinkedIn connection without a page. Pick the page in "
                          "Zer0's connections.", False)
        files = get_deps().files
        api = self.api(token.access_token)
        try:
            async with http.client() as client:
                content: dict[str, Any] | None = None
                videos, documents, images = (_files_of(request.pack, role) for role in ("video", "document", "image"))
                if videos:
                    urn = await api.upload_video(client, author, files.read(ctx, videos[0]))
                    content = {"media": {"id": urn, "title": request.title or ""}}
                elif documents:
                    urn = await api.upload_document(client, author, files.read(ctx, documents[0]))
                    content = {"media": {"id": urn, "title": (request.title or "Document")[:200]}}
                elif images:
                    urn = await api.upload_image(client, author, files.read(ctx, images[0]))
                    content = {"media": {"id": urn, "altText": (request.title or "")[:300]}}
                post_urn = await api.create_post(client, author, commentary(request.pack.caption), content)
        except LinkedInError as exc:
            log.info("linkedin_publish_failed", code=exc.code, retryable=exc.retryable)
            return failed(exc.code, exc.message, exc.retryable)
        except httpx.HTTPError:
            return failed("linkedin_unavailable", UNAVAILABLE, True)
        return PublishResult(status="published", url=FEED_URL + post_urn, external_id=post_urn,
                             published_at=utc_now())


async def recent_page_posts(ctx: TenantContext, settings: Any, on_behalf_of: str | None = None,
                            count: int = 50) -> list[dict[str, Any]]:
    """The connected page's recent posts as ``{text, url, published_at}`` (newest first), for "already said"."""
    from content0.deps import get_deps

    token = await get_deps().providers.connections.access_token(ctx, TARGET, READ_SCOPES, on_behalf_of=on_behalf_of)
    if not token.organization_urn:
        raise SourceError("needs_connection", "Pick the LinkedIn page in Zer0's connections.", status=409)
    api = LinkedInPagePublisher(settings).api(token.access_token)
    try:
        async with http.client() as client:
            elements = await api.recent_posts(client, token.organization_urn, count)
    except LinkedInError as exc:
        raise SourceError("fetch_failed", exc.message, status=409 if not exc.retryable else 503) from exc
    found = []
    for element in elements:
        text = str(element.get("commentary") or "").strip()
        urn = str(element.get("id") or "")
        if not text or not urn:
            continue
        found.append({"text": _unescape(text), "url": FEED_URL + urn,
                      "published_at": element.get("publishedAt") or element.get("createdAt")})
    return found


def _unescape(text: str) -> str:
    text = re.sub(r"\{hashtag\|\\#\|([^}]*)\}", r"#\1", text)
    return re.sub(r"\\([\\|{}@\[\]()<>#*_~])", r"\1", text)
