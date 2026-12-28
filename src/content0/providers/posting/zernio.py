"""Zernio (formerly Late) v1 API client: the only module that knows Zernio's URLs and field names (A228).

Facts and sources: ``spec/integrations/zernio.md``. Base ``CONTENT0_ZERNIO_API_BASE`` (``https://zernio.com/api/v1``),
``Authorization: Bearer <key>``. The key is never logged; nothing here logs a body.

``HTTP_FACTORY`` is the test seam: tests put the fake Zernio (``tests/fakes/zernio.py``) behind it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import httpx

from content0.clock import ensure_utc
from content0.logging import get_logger
from content0.providers.posting.base import (
    AccountState,
    LivePosts,
    MediaRef,
    Numbers,
    PagePost,
    ServiceAccount,
    ServiceError,
    ServicePost,
    ServicePostRequest,
)

log = get_logger(__name__)

TIMEOUT_S = 30.0
UPLOAD_TIMEOUT_S = 180.0
PAGE_LIMIT = 50
LIVE_LIMIT = 100
MAX_PAGES = 40
PLATFORM_OF: dict[str, str] = {"linkedin": "linkedin", "x": "twitter", "instagram": "instagram"}
CHANNEL_OF: dict[str, str] = {platform: channel for channel, platform in PLATFORM_OF.items()}
WEBHOOK_EVENTS = ["post.published", "post.failed", "post.partial", "post.cancelled", "post.platform.published",
                  "post.platform.failed", "account.disconnected"]
RECONNECT_CODES = frozenset({"ACCOUNT_DISCONNECTED", "account_not_found", "account_restricted", "auth_expired"})

HTTP_FACTORY: Callable[[float], httpx.AsyncClient] | None = None


def _client(timeout: float = TIMEOUT_S) -> httpx.AsyncClient:
    if HTTP_FACTORY is not None:
        return HTTP_FACTORY(timeout)
    return httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "content0"})


def parse_time(value: Any) -> dt.datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return ensure_utc(dt.datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def iso(value: dt.datetime) -> str:
    return ensure_utc(value).isoformat().replace("+00:00", "Z")


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def numbers_of(analytics: dict[str, Any] | None) -> Numbers:
    """Zernio's analytics block as content0's numbers (likes are reactions)."""
    data = analytics or {}
    return Numbers(impressions=_int(data.get("impressions")), reactions=_int(data.get("likes")),
                   comments=_int(data.get("comments")), shares=_int(data.get("shares")),
                   clicks=_int(data.get("clicks")), saves=_int(data.get("saves")), follows=_int(data.get("follows")))


def account_of(raw: dict[str, Any], health: dict[str, Any] | None = None) -> ServiceAccount:
    metadata = raw.get("metadata") or {}
    org = metadata.get("organizationInfo") or {}
    platform = str(raw.get("platform") or "")
    kind = str(metadata.get("accountType") or ("organization" if org else
                                                ("personal" if platform == "linkedin" else "profile")))
    state: AccountState = "connected"
    reason = None
    if raw.get("needsReconnection") or (health or {}).get("needsReconnect"):
        state, reason = "needs_reconnect", "The login expired or was revoked. Reconnect this account in Zernio."
    elif raw.get("isActive") is False or raw.get("enabled") is False or raw.get("platformStatus") == "restricted":
        state = "error"
        reason = str(raw.get("platformStatusReason") or "Zernio says this account cannot post right now.")
    elif health and health.get("status") == "error":
        state = "error"
        issues = health.get("issues") or []
        reason = "; ".join(str(issue.get("message", issue) if isinstance(issue, dict) else issue)
                           for issue in issues)[:300] or "Zernio reports a problem with this account."
    return ServiceAccount(
        id=str(raw.get("_id") or raw.get("id")), channel=CHANNEL_OF.get(platform), platform=platform,
        name=str(raw.get("displayName") or raw.get("username") or ""), handle=str(raw.get("username") or ""),
        url=str(raw.get("profileUrl") or ""), kind=kind, urn=org.get("urn"), state=state, reason=reason,
        followers=_int(raw.get("followersCount")))


def post_of(raw: dict[str, Any]) -> ServicePost:
    """A Zernio post (v1 ``Post``) as a ``ServicePost``: the first platform entry carries the link and errors."""
    platforms = raw.get("platforms") or []
    first = platforms[0] if platforms else {}
    account = first.get("accountId")
    account_id = account.get("_id") if isinstance(account, dict) else account
    error_message = first.get("errorMessage") or first.get("error")
    status = str(raw.get("status") or "")
    if first.get("status") == "failed" and status not in ("failed", "partial"):
        status = "failed"
    return ServicePost(
        id=str(raw.get("_id") or raw.get("id")), status=status, key=raw.get("externalId"),
        scheduled_for=parse_time(raw.get("scheduledFor")),
        url=first.get("platformPostUrl") or first.get("publishedUrl") or None,
        platform_post_id=first.get("platformPostId") or None,
        published_at=parse_time(first.get("publishedAt") or raw.get("publishedAt")),
        error_code=first.get("errorCategory") or None, error_message=str(error_message) if error_message else None,
        account_id=str(account_id) if account_id else None, text=str(raw.get("content") or ""))


class ZernioService:
    """``PostingService`` for Zernio's v1 API."""

    name = "zernio"

    def __init__(self, api_key: str, base: str, *, profile_id: str | None = None) -> None:
        self._key = api_key
        self.base = base.rstrip("/")
        self.profile_id = profile_id

    def __repr__(self) -> str:                      # never shows the key
        return f"ZernioService(base={self.base!r})"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Accept": "application/json", **(extra or {})}

    @staticmethod
    def _error(response: httpx.Response, what: str, *, write: bool) -> ServiceError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        code = str(body.get("code") or body.get("type") or response.status_code) if isinstance(body, dict) else \
            str(response.status_code)
        detail = str(body.get("error") or body.get("message") or "")[:300] if isinstance(body, dict) else ""
        status = response.status_code
        retry_after = int(response.headers["retry-after"]) if response.headers.get("retry-after", "").isdigit() \
            else None
        if status == 401:
            return ServiceError("invalid_key", "Zernio refused the API key. Paste a valid key on Connections.",
                                status=status)
        if status == 409 and code == "idempotency_conflict":
            return ServiceError(code, "Zernio is still working on the first request.", retryable=True, unclear=True,
                                status=status, retry_after=retry_after)
        if status == 429:
            return ServiceError("rate_limited", "Zernio's rate limit was reached; content0 tries again later.",
                                retryable=True, status=status, retry_after=retry_after)
        if status >= 500:
            return ServiceError("service_unavailable", f"Zernio did not manage to {what}; content0 tries again.",
                                retryable=True, unclear=write, status=status, retry_after=retry_after)
        if code in RECONNECT_CODES:
            return ServiceError("needs_reconnect", detail or "The account must be reconnected in Zernio.",
                                status=status)
        return ServiceError(code, f"Zernio refused to {what}: {detail or status}.", status=status)

    async def _call(self, method: str, path: str, *, what: str, json: Any = None,
                    params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
                    ok: tuple[int, ...] = (200, 201), missing_ok: bool = False) -> dict[str, Any] | None:
        write = method != "GET"
        try:
            async with _client() as http:
                response = await http.request(method, f"{self.base}{path}", json=json, params=params,
                                              headers=self._headers(headers))
        except httpx.TimeoutException as exc:
            raise ServiceError("timeout", f"Zernio did not answer in time while trying to {what}.", retryable=True,
                               unclear=write) from exc
        except httpx.HTTPError as exc:
            raise ServiceError("unreachable", f"Zernio could not be reached to {what}.", retryable=True,
                               unclear=write and not isinstance(exc, httpx.ConnectError)) from exc
        if missing_ok and response.status_code == 404:
            return None
        if response.status_code not in ok:
            raise self._error(response, what, write=write)
        try:
            data = response.json()
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {"data": data}

    # --- accounts and connecting ----------------------------------------------------------------------------

    async def list_accounts(self) -> list[ServiceAccount]:
        params = {"profileId": self.profile_id} if self.profile_id else None
        data = await self._call("GET", "/accounts", what="list the connected accounts", params=params) or {}
        try:
            health = await self._call("GET", "/accounts/health", what="read the accounts' health") or {}
        except ServiceError:
            health = {}
        by_id = {str(item.get("accountId")): item for item in health.get("accounts") or []}
        return [account_of(raw, by_id.get(str(raw.get("_id")))) for raw in data.get("accounts") or []]

    async def default_profile(self) -> str | None:
        data = await self._call("GET", "/profiles", what="list the profiles") or {}
        profiles = data.get("profiles") or []
        chosen = next((item for item in profiles if item.get("isDefault")), profiles[0] if profiles else None)
        return str(chosen["_id"]) if chosen else None

    async def connect_url(self, channel: str, redirect_url: str | None,
                          reconnect_account_id: str | None = None) -> str:
        platform = PLATFORM_OF[channel]
        profile = self.profile_id or await self.default_profile()
        params: dict[str, Any] = {}
        if profile:
            params["profileId"] = profile
        if redirect_url:
            params["redirect_url"] = redirect_url
        if reconnect_account_id:
            params["reconnectAccountId"] = reconnect_account_id
        data = await self._call("GET", f"/connect/{platform}", what="start the connection", params=params) or {}
        url = data.get("authUrl")
        if not url:
            raise ServiceError("no_auth_url", "Zernio gave no connection link.")
        return str(url)

    # --- media and posts ------------------------------------------------------------------------------------

    async def upload(self, filename: str, mime: str, data: bytes) -> str:
        presign = await self._call("POST", "/media/presign", what="prepare the upload",
                                   json={"filename": filename, "contentType": mime, "size": len(data)}) or {}
        upload_url, public_url = presign.get("uploadUrl"), presign.get("publicUrl")
        if not upload_url or not public_url:
            raise ServiceError("upload_failed", "Zernio gave no upload address.")
        try:
            async with _client(UPLOAD_TIMEOUT_S) as http:
                response = await http.put(str(upload_url), content=data, headers={"Content-Type": mime})
        except httpx.HTTPError as exc:
            raise ServiceError("upload_failed", f"Uploading {filename} to Zernio failed.", retryable=True) from exc
        if response.status_code >= 300:
            raise ServiceError("upload_failed", f"Uploading {filename} to Zernio failed ({response.status_code}).",
                               retryable=response.status_code >= 500)
        return str(public_url)

    @staticmethod
    def post_body(request: ServicePostRequest) -> dict[str, Any]:
        """The exact ``POST /v1/posts`` body for one channel (tests compare it field by field)."""
        specific: dict[str, Any] = {}
        if request.channel == "linkedin":
            if request.account_urn:
                specific["organizationUrn"] = request.account_urn
            if any(item.type == "document" for item in request.media):
                specific["documentTitle"] = (request.document_title or request.title or "Carousel")[:200]
        platform: dict[str, Any] = {"platform": PLATFORM_OF[request.channel], "accountId": request.account_id}
        if specific:
            platform["platformSpecificData"] = specific
        body: dict[str, Any] = {
            "content": request.caption,
            "mediaItems": [_media(item) for item in request.media],
            "platforms": [platform],
            "externalId": request.key,
            "metadata": dict(request.metadata),
        }
        if request.title:
            body["title"] = request.title[:300]
        if request.publish_now:
            body["publishNow"] = True
        elif request.scheduled_for is not None:
            body["scheduledFor"] = iso(request.scheduled_for)
        return body

    async def create_post(self, request: ServicePostRequest) -> ServicePost:
        data = await self._call("POST", "/posts", what="create the post", json=self.post_body(request),
                                headers={"Idempotency-Key": request.key}, ok=(200, 201, 202, 207)) or {}
        raw = data.get("post")
        if not isinstance(raw, dict):
            raise ServiceError("bad_answer", "Zernio's answer named no post.", retryable=True, unclear=True)
        return post_of(raw)

    async def get_post(self, post_id: str) -> ServicePost | None:
        data = await self._call("GET", f"/posts/{post_id}", what="read the post", missing_ok=True)
        if data is None or not isinstance(data.get("post"), dict):
            return None
        return post_of(data["post"])

    async def find_by_key(self, key: str) -> ServicePost | None:
        """The post made with this idempotency key (``externalId``), if any: the reconcile step before a retry."""
        data = await self._call("GET", "/posts", what="look the post up", params={"externalId": key, "limit": 10}) \
            or {}
        posts = [post_of(raw) for raw in data.get("posts") or [] if isinstance(raw, dict)]
        live = [post for post in posts if post.status != "cancelled"]
        return (live or posts or [None])[0]

    async def reschedule(self, post_id: str, at: dt.datetime) -> ServicePost:
        data = await self._call("PUT", f"/posts/{post_id}", what="move the post", json={"scheduledFor": iso(at)},
                                ok=(200, 202, 207)) or {}
        raw = data.get("post")
        return post_of(raw) if isinstance(raw, dict) else ServicePost(id=post_id, status="scheduled",
                                                                       scheduled_for=at)

    async def delete_post(self, post_id: str) -> bool:
        return await self._call("DELETE", f"/posts/{post_id}", what="cancel the post", missing_ok=True) is not None

    # --- reading the page ------------------------------------------------------------------------------------

    async def page_posts(self, account_id: str, since: dt.datetime) -> list[PagePost]:
        """Every post on the account since ``since`` (at most 366 days), with numbers: ``GET /v1/analytics``."""
        found: list[PagePost] = []
        page = 1
        while page <= MAX_PAGES:
            data = await self._call("GET", "/analytics", what="read the page's posts", ok=(200, 202), params={
                "accountId": account_id, "fromDate": since.date().isoformat(), "limit": PAGE_LIMIT, "page": page,
                "sortBy": "date", "order": "desc"}) or {}
            for raw in data.get("posts") or []:
                url = raw.get("platformPostUrl") or next(
                    (item.get("platformPostUrl") for item in raw.get("platforms") or [] if item.get("platformPostUrl")),
                    None)
                if not url:
                    continue
                found.append(PagePost(
                    id=str(raw.get("_id")), url=str(url), text=str(raw.get("content") or ""),
                    published_at=parse_time(raw.get("publishedAt")), media_type=raw.get("mediaType"),
                    service_post_id=raw.get("latePostId") or None, numbers=numbers_of(raw.get("analytics")),
                    captured_at=parse_time((raw.get("analytics") or {}).get("lastUpdated"))))
            pages = int((data.get("pagination") or {}).get("pages") or 0)
            if page >= pages:
                break
            page += 1
        return found

    async def live_posts(self, account_id: str) -> LivePosts:
        """The page's newest posts as LinkedIn lists them now: ``GET /v1/accounts/{id}/posts`` (A236)."""
        data = await self._call("GET", f"/accounts/{account_id}/posts", what="read what is live on the page",
                                params={"limit": LIVE_LIMIT}) or {}
        posts = [(str(raw.get("permalink") or raw.get("id") or ""), str(raw.get("message") or ""),
                  parse_time(raw.get("createdTime"))) for raw in data.get("posts") or [] if isinstance(raw, dict)]
        return LivePosts(posts=[item for item in posts if item[0]],
                         complete=not (data.get("pagination") or {}).get("hasMore"))

    async def scheduled_posts(self, account_id: str) -> list[ServicePost]:
        """The account's posts still waiting to go out (``GET /v1/posts?status=scheduled&accountId=``), whoever
        scheduled them: in content0 or in Zernio's own screens."""
        found: list[ServicePost] = []
        page = 1
        while page <= MAX_PAGES:
            data = await self._call("GET", "/posts", what="read the scheduled posts", params={
                "status": "scheduled", "accountId": account_id, "limit": PAGE_LIMIT, "page": page}) or {}
            found += [post_of(raw) for raw in data.get("posts") or [] if isinstance(raw, dict)]
            pages = int((data.get("pagination") or {}).get("pages") or 0)
            if page >= pages:
                break
            page += 1
        return [post for post in found if post.status == "scheduled"
                and (post.account_id is None or post.account_id == account_id)]

    async def register_webhook(self, url: str, secret: str, events: list[str]) -> str:
        data = await self._call("POST", "/webhooks/settings", what="register the webhook", json={
            "name": "content0", "url": url, "secret": secret, "events": events, "isActive": True}) or {}
        hook = data.get("webhook") or {}
        return str(hook.get("_id") or "")


def _media(item: MediaRef) -> dict[str, Any]:
    out: dict[str, Any] = {"type": item.type, "url": item.url}
    if item.title:
        out["title"] = item.title
    return out
