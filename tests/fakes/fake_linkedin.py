"""A fake of the few LinkedIn REST calls content0 makes (P4-L). It records every request (method, path, query,
headers, JSON body, uploaded bytes) so tests assert the exact shapes. No live LinkedIn call is ever made."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

API = "api.linkedin.com"
UPLOADS = "uploads.linkedin.example"


@dataclass
class FakeLinkedIn:
    hosts: tuple[str, ...] = (API, UPLOADS)
    requests: list[dict[str, Any]] = field(default_factory=list)
    uploaded: dict[str, bytes] = field(default_factory=dict)        # upload url -> bytes
    posts: list[dict[str, Any]] = field(default_factory=list)
    status_for_posts: int | None = None                             # force a failure on POST /rest/posts
    video_part_size: int = 4 * 1024 * 1024
    page_posts: list[dict[str, Any]] = field(default_factory=list)  # what GET /rest/posts answers
    counter: int = 0

    def _record(self, request: httpx.Request) -> dict[str, Any]:
        body: Any = None
        if request.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(request.content or b"null")
        entry = {"method": request.method, "host": request.url.host, "path": request.url.path,
                 "query": dict(request.url.params), "headers": dict(request.headers), "json": body}
        self.requests.append(entry)
        return entry

    def handler(self, request: httpx.Request) -> httpx.Response:
        entry = self._record(request)
        path, query = entry["path"], entry["query"]
        if request.url.host == UPLOADS:
            self.uploaded[str(request.url)] = request.content
            return httpx.Response(201, headers={"etag": f"etag-{len(self.uploaded)}"})
        self.counter += 1
        n = self.counter
        if path == "/rest/images" and query.get("action") == "initializeUpload":
            return httpx.Response(200, json={"value": {"uploadUrl": f"https://{UPLOADS}/image/{n}",
                                                       "image": f"urn:li:image:I{n}"}})
        if path == "/rest/documents" and query.get("action") == "initializeUpload":
            return httpx.Response(200, json={"value": {"uploadUrl": f"https://{UPLOADS}/document/{n}",
                                                       "document": f"urn:li:document:D{n}"}})
        if path == "/rest/videos" and query.get("action") == "initializeUpload":
            size = int(entry["json"]["initializeUploadRequest"]["fileSizeBytes"])
            parts = [{"uploadUrl": f"https://{UPLOADS}/video/{n}/{i}", "firstByte": start,
                      "lastByte": min(size, start + self.video_part_size) - 1}
                     for i, start in enumerate(range(0, size, self.video_part_size))]
            return httpx.Response(200, json={"value": {"video": f"urn:li:video:V{n}", "uploadToken": "tok",
                                                       "uploadInstructions": parts}})
        if path == "/rest/videos" and query.get("action") == "finalizeUpload":
            return httpx.Response(200)
        if path == "/rest/posts" and request.method == "POST":
            if self.status_for_posts is not None:
                return httpx.Response(self.status_for_posts, json={"message": "Scripted failure."})
            self.posts.append(entry["json"])
            return httpx.Response(201, headers={"x-restli-id": f"urn:li:share:7{n:05d}"})
        if path == "/rest/posts" and request.method == "GET":
            return httpx.Response(200, json={"elements": self.page_posts})
        return httpx.Response(404, json={"message": "no such fake route"})

    def calls(self, path: str) -> list[dict[str, Any]]:
        return [entry for entry in self.requests if entry["path"] == path]
