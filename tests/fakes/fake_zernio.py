"""A fake Zernio v1 API that records exact request shapes (A222). Shapes follow the live answers recorded in
``spec/integrations/zernio.md`` (accounts with ``metadata.accountType`` / ``organizationInfo``, ``/analytics`` page
posts with ``isExternal`` and an ``analytics`` block, the flat error envelope).

Two ways to use it:
- pytest: ``install(fake)`` puts it behind ``content0.providers.posting.zernio.HTTP_FACTORY`` (``httpx.ASGITransport``),
  base ``http://zernio.test/api/v1``. ``fake.timeout_after.add(("POST", "/api/v1/posts"))`` makes the next such
  request be applied and then lose its answer (an ``httpx.ReadTimeout``): the "timeout after the post was made" case.
- e2e: ``python -m tests.fakes.fake_zernio --port 8765`` serves it; ``/_fake/*`` drives it (publish what is due and
  fire signed webhooks, list recorded requests).

Seeded: key ``zk_test_key``; a LinkedIn personal profile, the LinkedIn page "Acme Robotics" (organization), an X
account and an Instagram account; three posts already on the page, made outside Zernio, with numbers.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import hmac
import itertools
import json
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

API_KEY = "zk_test_key"
BASE = "http://zernio.test/api/v1"
ORG_URN = "urn:li:organization:90001"
PERSONAL_ID = "6a00000000000000000000a1"
PAGE_ID = "6a00000000000000000000a2"
X_ID = "6a00000000000000000000a3"
IG_ID = "6a00000000000000000000a4"
PROFILE_ID = "6a00000000000000000000f0"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def _parse(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(dt.UTC)


def _err(status: int, code: str, message: str, kind: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse({"error": message, "type": kind, "code": code, "docUrl": "https://docs.zernio.com"},
                        status_code=status)


@dataclass
class FakeZernio:
    key: str = API_KEY
    public_base: str = "http://zernio.test"
    accounts: list[dict[str, Any]] = field(default_factory=list)
    posts: dict[str, dict[str, Any]] = field(default_factory=dict)
    external: list[dict[str, Any]] = field(default_factory=list)
    uploads: dict[str, bytes] = field(default_factory=dict)
    webhooks: list[dict[str, Any]] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)
    idempotency: dict[str, str] = field(default_factory=dict)
    timeout_after: set[tuple[str, str]] = field(default_factory=set)
    timeout_before: set[tuple[str, str]] = field(default_factory=set)
    fail_next: dict[tuple[str, str], int] = field(default_factory=dict)     # (method, path) -> HTTP status once
    in_flight: set[str] = field(default_factory=set)                       # idempotency keys "still processing"
    deleted_live: set[str] = field(default_factory=set)                    # links of posts deleted on the platform

    def __post_init__(self) -> None:
        self._ids = itertools.count(1)
        if not self.accounts:
            self.accounts = seeded_accounts()
        if not self.external:
            self.external = seeded_page_posts()
        self.app = self._build()

    # --- helpers --------------------------------------------------------------------------------------------

    def new_id(self) -> str:
        return f"6b{next(self._ids):022x}"

    def calls(self, method: str, path: str) -> list[dict[str, Any]]:
        return [item for item in self.requests if item["method"] == method and item["path"] == path]

    def account(self, account_id: str) -> dict[str, Any] | None:
        return next((item for item in self.accounts if item["_id"] == account_id), None)

    def set_needs_reconnect(self, account_id: str, value: bool = True) -> None:
        account = self.account(account_id)
        if account is not None:
            account["needsReconnection"] = value

    def publish(self, post_id: str, *, fail: str | None = None) -> dict[str, Any]:
        """Publish (or fail) a stored post as Zernio's worker would."""
        post = self.posts[post_id]
        for target in post["platforms"]:
            if fail:
                target.update(status="failed", errorMessage=fail, errorCategory="platform_rejected",
                              errorSource="platform")
                continue
            native = f"urn:li:share:{7300000000000000000 + next(self._ids)}" if target["platform"] == "linkedin" \
                else str(1870000000000000000 + next(self._ids))
            url = {"linkedin": f"https://www.linkedin.com/feed/update/{native}",
                   "twitter": f"https://x.com/acme/status/{native}",
                   "instagram": f"https://www.instagram.com/p/C{next(self._ids):08d}/"}[target["platform"]]
            target.update(status="published", platformPostId=native, platformPostUrl=url, publishedAt=_iso(_now()))
        post["status"] = "failed" if fail else "published"
        post["publishedAt"] = None if fail else _iso(_now())
        post["updatedAt"] = _iso(_now())
        return post

    def schedule_external(self, text: str, when: dt.datetime, account_id: str = PAGE_ID) -> str:
        """A post scheduled in Zernio's own screens (no externalId, no content0 metadata), as a person would."""
        account = self.account(account_id) or {}
        pid = self.new_id()
        now = _now()
        self.posts[pid] = {"_id": pid, "title": None, "content": text, "mediaItems": [], "externalId": None,
                           "metadata": {}, "scheduledFor": _iso(when), "timezone": "UTC", "status": "scheduled",
                           "createdAt": _iso(now), "updatedAt": _iso(now),
                           "platforms": [{"platform": account.get("platform", "linkedin"), "accountId": account_id,
                                          "status": "pending", "platformSpecificData": {}, "platformPostId": None,
                                          "platformPostUrl": None, "errorMessage": None}]}
        return pid

    def publish_due(self, now: dt.datetime | None = None) -> list[str]:
        now = now or _now()
        due = [pid for pid, post in self.posts.items()
               if post["status"] == "scheduled" and post.get("scheduledFor") and _parse(post["scheduledFor"]) <= now]
        for pid in due:
            self.publish(pid)
        return due

    def webhook_payload(self, post_id: str, event: str | None = None) -> dict[str, Any]:
        post = self.posts[post_id]
        event = event or ("post.published" if post["status"] == "published" else "post.failed")
        return {
            "id": f"evt_{self.new_id()}", "event": event, "timestamp": _iso(_now()),
            "post": {"id": post["_id"], "status": post["status"], "scheduledFor": post.get("scheduledFor"),
                     "publishedAt": post.get("publishedAt"),
                     "platforms": [{"platform": t["platform"], "status": t["status"], "accountId": t["accountId"],
                                    "platformPostId": t.get("platformPostId"),
                                    "publishedUrl": t.get("platformPostUrl"), "error": t.get("errorMessage"),
                                    "errorCategory": t.get("errorCategory")} for t in post["platforms"]],
                     "metadata": post.get("metadata") or {}},
        }

    @staticmethod
    def sign(body: bytes, secret: str) -> str:
        return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    def fire(self, post_id: str, url: str, secret: str, event: str | None = None) -> httpx.Response:
        payload = self.webhook_payload(post_id, event)
        body = json.dumps(payload).encode("utf-8")
        return httpx.post(url, content=body, timeout=10, headers={
            "Content-Type": "application/json", "User-Agent": "Zernio-Webhooks/1.0",
            "X-Zernio-Event": payload["event"], "X-Zernio-Event-Id": payload["id"],
            "X-Zernio-Signature": self.sign(body, secret)})

    def _external_rows(self, account_id: str) -> list[dict[str, Any]]:
        rows = [row for row in self.external if row["platforms"][0]["accountId"] == account_id]
        for post in self.posts.values():
            target = post["platforms"][0]
            if target["accountId"] == account_id and target.get("status") == "published":
                rows.append(_analytics_row(post["_id"], post["_id"], post.get("content") or "",
                                           target["publishedAt"], target["platformPostUrl"], target["platform"],
                                           account_id, "image" if post.get("mediaItems") else "text",
                                           {"impressions": 120, "likes": 9, "comments": 2, "shares": 1, "clicks": 7,
                                            "follows": 1}, external=False))
        return sorted(rows, key=lambda row: row["publishedAt"], reverse=True)

    # --- the app --------------------------------------------------------------------------------------------

    def _build(self) -> FastAPI:  # noqa: C901 - one route table
        app = FastAPI()
        fake = self

        @app.middleware("http")
        async def record(request: Request, call_next):  # type: ignore[no-untyped-def]
            body = await request.body()
            path = request.url.path
            entry: dict[str, Any] = {"method": request.method, "path": path, "query": dict(request.query_params),
                                     "headers": {k.lower(): v for k, v in request.headers.items()
                                                 if k.lower() in ("idempotency-key", "content-type")}}
            if body and request.headers.get("content-type", "").startswith("application/json"):
                entry["json"] = json.loads(body)
            elif body:
                entry["bytes"] = len(body)
            if path.startswith("/api/v1/"):
                if request.headers.get("authorization") != f"Bearer {fake.key}":
                    fake.requests.append({**entry, "status": 401})
                    return _err(401, "invalid_credentials", "Invalid API key.", "authentication_error")
                status = fake.fail_next.pop((request.method, path), None)
                if status:
                    fake.requests.append({**entry, "status": status})
                    return _err(status, "temporarily_unavailable" if status >= 500 else "refused", "Injected failure.",
                                "api_error")
            response = await call_next(request)
            fake.requests.append({**entry, "status": response.status_code})
            return response

        @app.get("/api/v1/profiles")
        def profiles() -> dict[str, Any]:
            return {"profiles": [{"_id": PROFILE_ID, "name": "Default", "isDefault": True, "timezone": None,
                                  "accountCount": len(fake.accounts)}]}

        @app.get("/api/v1/accounts")
        def accounts() -> dict[str, Any]:
            return {"accounts": copy.deepcopy(fake.accounts), "hasAnalyticsAccess": True}

        @app.get("/api/v1/accounts/health")
        def health() -> dict[str, Any]:
            rows = [{"accountId": a["_id"], "platform": a["platform"], "username": a["username"],
                     "status": "error" if a.get("needsReconnection") else "healthy",
                     "canPost": not a.get("needsReconnection"), "needsReconnect": bool(a.get("needsReconnection")),
                     "tokenValid": not a.get("needsReconnection"), "issues": []} for a in fake.accounts]
            return {"summary": {"total": len(rows), "healthy": sum(r["status"] == "healthy" for r in rows),
                                "warning": 0, "error": sum(r["status"] == "error" for r in rows),
                                "needsReconnect": sum(r["needsReconnect"] for r in rows)}, "accounts": rows}

        @app.get("/api/v1/accounts/{account_id}/posts")
        def live_posts(account_id: str, request: Request) -> Any:
            limit = int(request.query_params.get("limit", "25"))
            rows = [row for row in fake._external_rows(account_id) if row["platformPostUrl"] not in fake.deleted_live]
            return {"status": "success", "lastUpdated": _iso(_now()),
                    "pagination": {"hasMore": len(rows) > limit, "nextCursor": None},
                    "posts": [{"id": row["platformPostUrl"].rsplit("/", 1)[-1], "message": row["content"],
                               "createdTime": row["publishedAt"], "permalink": row["platformPostUrl"],
                               "mediaType": row["mediaType"], "platform": "linkedin"} for row in rows[:limit]]}

        @app.get("/api/v1/connect/{platform}")
        def connect(platform: str, request: Request) -> Any:
            if platform not in ("linkedin", "twitter", "instagram"):
                return _err(400, "invalid_platform", "Unknown platform.")
            redirect = request.query_params.get("redirect_url", "")
            return {"authUrl": f"{fake.public_base}/fake-oauth/{platform}?redirect_url={redirect}",
                    "state": f"state-{platform}"}

        @app.get("/fake-oauth/{platform}")
        def oauth(platform: str) -> HTMLResponse:
            return HTMLResponse(f"<html><body><h1>Fake Zernio</h1><p>{platform} connected.</p></body></html>")

        @app.post("/api/v1/media/presign")
        async def presign(request: Request) -> Any:
            body = await request.json()
            if not body.get("filename") or not body.get("contentType"):
                return _err(400, "validation_error", "filename and contentType are required.")
            key = f"{fake.new_id()}-{body['filename']}"
            return {"uploadUrl": f"{fake.public_base}/fake-upload/{key}",
                    "publicUrl": f"{fake.public_base}/media/{key}",
                    "key": key, "expiresIn": 3600}

        @app.put("/fake-upload/{key}")
        async def upload(key: str, request: Request) -> Response:
            fake.uploads[key] = await request.body()
            return Response(status_code=200)

        @app.get("/media/{key}")
        def media(key: str) -> Response:
            return Response(fake.uploads.get(key, b""), media_type="application/octet-stream")

        @app.post("/api/v1/posts")
        async def create(request: Request) -> Any:
            body = await request.json()
            key = request.headers.get("idempotency-key")
            if key and key in fake.in_flight:
                return JSONResponse({"error": "Still processing.", "type": "invalid_request_error",
                                     "code": "idempotency_conflict"}, status_code=409, headers={"Retry-After": "2"})
            if key and key in fake.idempotency:
                original = fake.posts.get(fake.idempotency[key])
                if original is not None:
                    return JSONResponse({"message": "Post already exists (idempotent retry)",
                                         "post": copy.deepcopy(original)}, status_code=200)
            platforms = body.get("platforms") or []
            if not platforms:
                return _err(400, "validation_error", "platforms is required for a post that is not a draft.")
            for target in platforms:
                account = fake.account(str(target.get("accountId")))
                if account is None:
                    return _err(404, "account_not_found", "Account not found.", "not_found")
                if account.get("needsReconnection"):
                    return _err(403, "ACCOUNT_DISCONNECTED", "The account must be reconnected.", "permission_error")
            for item in body.get("mediaItems") or []:
                if not str(item.get("url", "")).startswith(("http://", "https://")):
                    return _err(400, "validation_error", "Media must be a public URL.")
            pid = fake.new_id()
            now = _now()
            when = body.get("scheduledFor")
            post = {"_id": pid, "title": body.get("title"), "content": body.get("content"),
                    "mediaItems": body.get("mediaItems") or [], "externalId": body.get("externalId"),
                    "metadata": body.get("metadata") or {}, "scheduledFor": when, "timezone": "UTC",
                    "status": "scheduled", "createdAt": _iso(now), "updatedAt": _iso(now),
                    "platforms": [{"platform": t["platform"], "accountId": t["accountId"], "status": "pending",
                                   "platformSpecificData": t.get("platformSpecificData") or {},
                                   "platformPostId": None, "platformPostUrl": None, "errorMessage": None}
                                  for t in platforms]}
            fake.posts[pid] = post
            if key:
                fake.idempotency[key] = pid
            if body.get("publishNow") or (when and _parse(when) <= now):
                fake.publish(pid)
            elif not when:
                post["status"] = "draft"
            return JSONResponse({"message": "Post created", "post": copy.deepcopy(post)}, status_code=201)

        @app.get("/api/v1/posts")
        def list_posts(request: Request) -> Any:
            allowed = {"externalId", "status", "limit", "page", "accountId", "fromDate", "toDate", "platform"}
            unknown = set(request.query_params) - allowed
            if unknown:
                return _err(400, "unknown_parameter", f"Unknown query parameter: {sorted(unknown)[0]}.")
            rows = list(fake.posts.values())
            if "externalId" in request.query_params:
                rows = [row for row in rows if row.get("externalId") == request.query_params["externalId"]]
            if "status" in request.query_params:
                wanted = set(request.query_params["status"].split(","))
                rows = [row for row in rows if row["status"] in wanted]
            if "accountId" in request.query_params:
                rows = [row for row in rows
                        if any(t["accountId"] == request.query_params["accountId"] for t in row["platforms"])]
            return {"posts": copy.deepcopy(rows), "pagination": {"page": 1, "limit": 50, "total": len(rows),
                                                                 "pages": 1 if rows else 0, "nextCursor": None}}

        @app.get("/api/v1/posts/{post_id}")
        def get_post(post_id: str) -> Any:
            post = fake.posts.get(post_id)
            if post is None:
                return _err(404, "post_not_found", "Post not found.", "not_found")
            return {"post": copy.deepcopy(post)}

        @app.put("/api/v1/posts/{post_id}")
        async def update(post_id: str, request: Request) -> Any:
            post = fake.posts.get(post_id)
            if post is None:
                return _err(404, "post_not_found", "Post not found.", "not_found")
            if post["status"] == "published":
                return _err(400, "invalid_resource_state", "A published post cannot be changed.")
            body = await request.json()
            if "scheduledFor" in body:
                post["scheduledFor"] = body["scheduledFor"]
                post["status"] = "scheduled"
            post["updatedAt"] = _iso(_now())
            return {"message": "Post updated", "post": copy.deepcopy(post)}

        @app.delete("/api/v1/posts/{post_id}")
        def delete(post_id: str) -> Any:
            post = fake.posts.get(post_id)
            if post is None:
                return _err(404, "post_not_found", "Post not found.", "not_found")
            if post["status"] == "published":
                return _err(400, "invalid_resource_state", "Cannot delete published posts.")
            del fake.posts[post_id]
            return {"message": "Post deleted"}

        @app.get("/api/v1/analytics")
        def analytics(request: Request) -> Any:
            account_id = request.query_params.get("accountId", "")
            limit = int(request.query_params.get("limit", "50"))
            page = int(request.query_params.get("page", "1"))
            rows = fake._external_rows(account_id)
            pages = max(1, -(-len(rows) // limit)) if rows else 0
            chunk = rows[(page - 1) * limit: page * limit]
            return {"overview": {"totalPosts": len(rows), "publishedPosts": len(rows), "scheduledPosts": 0,
                                 "lastSync": _iso(_now())},
                    "posts": copy.deepcopy(chunk),
                    "pagination": {"page": page, "limit": limit, "total": len(rows), "pages": pages},
                    "accounts": [], "hasAnalyticsAccess": True}

        @app.post("/api/v1/webhooks/settings")
        async def webhook(request: Request) -> Any:
            body = await request.json()
            hook = {"_id": fake.new_id(), **body}
            fake.webhooks.append(hook)
            return {"success": True, "webhook": {k: v for k, v in hook.items() if k != "secret"}}

        @app.get("/api/v1/webhooks/settings")
        def webhooks() -> dict[str, Any]:
            return {"webhooks": [{k: v for k, v in hook.items() if k != "secret"} for hook in fake.webhooks]}

        # --- control (e2e) ---------------------------------------------------------------------------------
        @app.post("/_fake/publish-due")
        async def publish_due(request: Request) -> dict[str, Any]:
            body = await request.json() if await request.body() else {}
            due = fake.publish_due(_now() + dt.timedelta(days=int(body.get("ahead_days", 0))))
            fired = []
            if body.get("hook_url") and body.get("secret"):
                for pid in due:
                    response = fake.fire(pid, body["hook_url"], body["secret"])
                    fired.append(response.status_code)
            return {"published": due, "webhook_status": fired}

        @app.post("/_fake/schedule-external")
        async def schedule_external(request: Request) -> dict[str, Any]:
            body = await request.json()
            when = _now() + dt.timedelta(days=float(body.get("days_ahead", 2)))
            return {"id": fake.schedule_external(str(body.get("text") or "Scheduled in Zernio"), when,
                                                 str(body.get("account_id") or PAGE_ID))}

        @app.post("/_fake/delete-live")
        async def delete_live(request: Request) -> dict[str, Any]:
            fake.deleted_live.add((await request.json())["url"].rstrip("/"))
            return {"deleted": sorted(fake.deleted_live)}

        @app.post("/_fake/fail-next")
        async def fail_next(request: Request) -> dict[str, Any]:
            body = await request.json()
            for pid in list(fake.posts):
                fake.fail_next[(str(body["method"]), f"/api/v1/posts/{pid}")] = int(body.get("status", 503))
            return {"posts": len(fake.posts)}

        @app.get("/_fake/requests")
        def recorded() -> dict[str, Any]:
            return {"requests": fake.requests, "posts": list(fake.posts.values())}

        return app


class _Flaky(httpx.AsyncBaseTransport):
    """Applies the request, then loses the answer (``timeout_after``), or fails before sending (``timeout_before``)."""

    def __init__(self, fake: FakeZernio) -> None:
        self.fake = fake
        self.inner = httpx.ASGITransport(app=fake.app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = (request.method, request.url.path)
        if key in self.fake.timeout_before:
            self.fake.timeout_before.discard(key)
            raise httpx.ConnectTimeout("injected: no connection", request=request)
        response = await self.inner.handle_async_request(request)
        if key in self.fake.timeout_after:
            self.fake.timeout_after.discard(key)
            await response.aclose()
            raise httpx.ReadTimeout("injected: the answer was lost", request=request)
        return response


def install(fake: FakeZernio) -> None:
    from content0.providers.posting import zernio

    zernio.HTTP_FACTORY = lambda timeout: httpx.AsyncClient(transport=_Flaky(fake), timeout=timeout)


def uninstall() -> None:
    from content0.providers.posting import zernio

    zernio.HTTP_FACTORY = None


# --- seeds ------------------------------------------------------------------------------------------------------

def seeded_accounts() -> list[dict[str, Any]]:
    def account(_id: str, platform: str, username: str, url: str, metadata: dict[str, Any]) -> dict[str, Any]:
        return {"_id": _id, "profileId": {"_id": PROFILE_ID, "name": "Default", "externalId": None},
                "platform": platform, "platformUserId": f"u-{_id[-2:]}", "username": username, "displayName": username,
                "profileUrl": url, "isActive": True, "metadata": metadata, "platformStatus": "active",
                "platformStatusReason": None, "needsReconnection": False, "enabled": True, "followersCount": 68}

    return [
        account(PERSONAL_ID, "linkedin", "Ada Founder", "https://www.linkedin.com/in/ada-founder/",
                {"accountType": "personal", "profileData": {"username": "Ada Founder"}}),
        account(PAGE_ID, "linkedin", "Acme Robotics", "https://www.linkedin.com/company/acme-robotics/",
                {"accountType": "organization", "organizationInfo": {"id": "90001", "urn": ORG_URN,
                                                                     "name": "Acme Robotics",
                                                                     "vanityName": "acme-robotics"}}),
        account(X_ID, "twitter", "acmerobotics", "https://x.com/acmerobotics", {}),
        account(IG_ID, "instagram", "acme.robotics", "https://www.instagram.com/acme.robotics/", {}),
    ]


def _analytics_row(_id: str, late_id: str | None, content: str, published: str, url: str, platform: str,
                   account_id: str, media: str, numbers: dict[str, int], *, external: bool = True) -> dict[str, Any]:
    analytics = {"impressions": 0, "reach": 0, "likes": 0, "comments": 0, "shares": 0, "saves": 0, "clicks": 0,
                 "views": 0, "follows": 0, "reposts": 0, "engagementRate": 0, "lastUpdated": _iso(_now()), **numbers}
    return {"_id": _id, "latePostId": None if external else late_id, "content": content, "publishedAt": published,
            "scheduledFor": published, "status": "published", "analytics": analytics,
            "platforms": [{"platform": platform, "status": "published", "platformPostId": url.rsplit("/", 1)[-1],
                           "accountId": account_id, "accountUsername": "Acme Robotics", "analytics": analytics,
                           "syncStatus": "synced", "platformPostUrl": url}],
            "platform": platform, "platformPostUrl": url, "isExternal": external, "isAd": False,
            "profileId": PROFILE_ID, "thumbnailUrl": None, "mediaType": media, "mediaItems": []}


def seeded_page_posts() -> list[dict[str, Any]]:
    base = _now() - dt.timedelta(days=3)
    rows = [
        ("Robots that sort parcels cut our pick time by 40%. Here is how the pilot went.", 39, 3, 0, 2, "image"),
        ("We are hiring two field engineers in Pune. Apply through our careers page.", 27, 2, 1, 16, "text"),
        ("Five lessons from a year of running warehouse robots with small teams.", 13, 1, 0, 7, "carousel"),
    ]
    return [_analytics_row(f"6c00000000000000000000{index:02d}", None, text, _iso(base - dt.timedelta(days=index * 4)),
                           f"https://www.linkedin.com/feed/update/urn:li:share:72000000000000000{index:02d}",
                           "linkedin", PAGE_ID, media,
                           {"impressions": imp, "likes": likes, "comments": comments, "clicks": clicks,
                            "reach": imp // 2})
            for index, (text, imp, likes, comments, clicks, media) in enumerate(rows, start=1)]


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve the fake Zernio API (tests and e2e only).")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    fake = FakeZernio(public_base=f"http://127.0.0.1:{args.port}")
    uvicorn.run(fake.app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
