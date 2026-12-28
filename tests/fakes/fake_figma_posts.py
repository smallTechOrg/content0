"""A fake Figma REST API for premade posts (A232-A235): one file whose pages are "1. Guidelines" and "2. Social media".

"2. Social media" holds loose frames (two posts side by side, a landscape one, a small icon that is no post) and a
section "January" with three carousel slides and a nested section "Ideas" with one square post. The frames are listed
in stacking order, not in reading order, like Figma does. Exports are drawn at ``scale`` in the frame's own size.

Served to the app through ``content0.providers.zer0.http.HTTP_FACTORY`` (tests) or on a port (``python -m
tests.fakes.fake_figma_posts --port N``, e2e). ``limited`` answers 429 as Figma does for a View seat; ``low_scope``
makes ``/v1/me`` answer 403 for a missing scope; ``undrawable`` frames export as null.
"""

from __future__ import annotations

import argparse
import io
import re
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageDraw

FILE_KEY = "FgSocialPosts0123456789"
FILE_URL = f"https://www.figma.com/design/{FILE_KEY}/Brand-Guidelines?node-id=0-1&t=abc"
TOKEN = "figd_test_token_abcd1234"
BASE = "https://api.figma.com/v1"
COLORS = ("#14213D", "#C9903C", "#2A6F6B", "#7A3E9D", "#B23A48", "#1F5AA6", "#3B7A3B", "#8A5A00")


def frame(node_id: str, name: str, x: int, y: int, width: int, height: int, kind: str = "FRAME",
          **more: Any) -> dict[str, Any]:
    return {"id": node_id, "name": name, "type": kind,
            "absoluteBoundingBox": {"x": x, "y": y, "width": width, "height": height}, **more}


def seeded_file() -> dict[str, Any]:
    ideas = frame("2:60", "Ideas", 0, 3400, 1300, 1300, "SECTION", children=[
        frame("2:61", "Hiring: field engineers", 60, 3500, 1080, 1080)])
    january = frame("2:50", "January", 0, 1600, 3700, 3200, "SECTION", children=[
        frame("2:53", "Lessons 3", 2400, 1700, 1080, 1350), frame("2:51", "Lessons 1", 60, 1700, 1080, 1350),
        frame("2:52", "Lessons 2", 1230, 1700, 1080, 1350), ideas])
    return {"name": "Acme Brand Guidelines", "version": "100", "lastModified": "2026-12-28T08:00:00Z", "document": {
        "id": "0:0", "type": "DOCUMENT", "children": [
            {"id": "0:1", "name": "1. Guidelines", "type": "CANVAS", "children": [
                frame("1:1", "Cover", 0, 0, 1920, 1080), frame("1:2", "Colours", 2000, 0, 1920, 1080)]},
            {"id": "2:0", "name": "2. Social media", "type": "CANVAS", "children": [
                january,
                frame("2:4", "Icon", 5000, 0, 64, 64),
                frame("2:3", "Launch day banner", 2400, 0, 1200, 627),
                frame("2:2", "Pilot results: option B", 1200, 0, 1080, 1350),
                frame("2:1", "Pilot results: option A", 0, 0, 1080, 1350),
                frame("2:5", "Old draft", 0, 9000, 1080, 1350, visible=False),
                {"id": "2:6", "name": "A note", "type": "TEXT",
                 "absoluteBoundingBox": {"x": 0, "y": -200, "width": 900, "height": 900}}]},
        ]}}


class FakeFigmaPosts:
    def __init__(self, image_base: str = "https://figma-exports.test") -> None:
        self.files: dict[str, dict[str, Any]] = {FILE_KEY: seeded_file()}
        self.image_base = image_base
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.limited: dict[str, str] | None = None       # headers of the 429 answer
        self.low_scope = False
        self.undrawable: set[str] = set()
        self.max_ids: int | None = None                  # more ids than this in one export: "Render timeout"
        self.revision = 0                                # changes the drawing, as an edit in Figma would
        self.app = self._app()

    def calls(self, prefix: str = "") -> list[tuple[str, dict[str, str]]]:
        return [item for item in self.requests if item[0].startswith(prefix)]

    # --- the file ------------------------------------------------------------------------------------------------
    def _nodes(self, key: str) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        stack = [self.files[key]["document"]]
        while stack:
            node = stack.pop()
            found[node["id"]] = node
            stack.extend(node.get("children") or [])
        return found

    @classmethod
    def _cut(cls, node: dict[str, Any], depth: int) -> dict[str, Any]:
        """The node with ``depth`` levels of children; below that Figma leaves ``children`` out."""
        plain = {key: value for key, value in node.items() if key != "children"}
        if depth > 0 and "children" in node:
            plain["children"] = [cls._cut(child, depth - 1) for child in node["children"]]
        return plain

    def draw(self, node: dict[str, Any], scale: float) -> bytes:
        box = node["absoluteBoundingBox"]
        size = (round(box["width"] * scale), round(box["height"] * scale))
        color = COLORS[(sum(map(ord, node["id"])) + self.revision) % len(COLORS)]
        picture = Image.new("RGB", size, color)
        pen = ImageDraw.Draw(picture)
        pen.text((size[0] // 2, size[1] // 2), node["name"], fill="white", anchor="mm",
                 font_size=max(8, size[0] // 18))
        out = io.BytesIO()
        picture.save(out, format="PNG")
        return out.getvalue()

    # --- HTTP ----------------------------------------------------------------------------------------------------
    def _app(self) -> FastAPI:  # noqa: C901
        app = FastAPI()
        fake = self

        def refuse(request: Request, key: str | None = None) -> JSONResponse | None:
            fake.requests.append((request.url.path, dict(request.query_params)))
            if request.headers.get("x-figma-token") != TOKEN:
                return JSONResponse({"status": 403, "err": "Invalid token"}, 403)
            if fake.limited is not None:
                return JSONResponse({"status": 429, "err": "Rate limit exceeded"}, 429, headers=fake.limited)
            if key is not None and key not in fake.files:
                return JSONResponse({"status": 404, "err": "Not found"}, 404)
            return None

        @app.get("/v1/me")
        def me(request: Request) -> Any:
            refused = refuse(request)
            if refused is not None:
                return refused
            if fake.low_scope:
                return JSONResponse({"status": 403, "err": "Invalid scope(s): file_content:read. This endpoint "
                                                           "requires the current_user:read scope"}, 403)
            return {"id": "1", "handle": "Dana Designer", "email": "dana@acme.test", "img_url": ""}

        @app.get("/v1/files/{key}")
        def file(key: str, request: Request) -> Any:
            refused = refuse(request, key)
            if refused is not None:
                return refused
            data = fake.files[key]
            depth = int(request.query_params.get("depth", "99"))
            return {**data, "document": fake._cut(data["document"], depth)}

        @app.get("/v1/files/{key}/nodes")
        def nodes(key: str, request: Request) -> Any:
            refused = refuse(request, key)
            if refused is not None:
                return refused
            known, depth = fake._nodes(key), int(request.query_params.get("depth", "99"))
            return {"nodes": {item: ({"document": fake._cut(known[item], depth)} if item in known else None)
                              for item in request.query_params["ids"].split(",")}}

        @app.get("/v1/images/{key}")
        def images(key: str, request: Request) -> Any:
            refused = refuse(request, key)
            if refused is not None:
                return refused
            ids = request.query_params["ids"].split(",")
            if fake.max_ids is not None and len(ids) > fake.max_ids:
                return JSONResponse({"status": 400, "err": "Render timeout, try requesting fewer or smaller images"},
                                    400)
            known, scale = fake._nodes(key), request.query_params.get("scale", "1")
            return {"err": None, "images": {
                item: None if item not in known or item in fake.undrawable
                else f"{fake.image_base}/exports/{key}/{item.replace(':', '-')}/{scale}.png" for item in ids}}

        @app.get("/exports/{key}/{node}/{name}")
        def export(key: str, node: str, name: str, request: Request) -> Any:
            assert "x-figma-token" not in request.headers, "the token must not go to the download host"
            found = re.fullmatch(r"([0-9.]+)\.png", name)
            return Response(fake.draw(fake._nodes(key)[node.replace("-", ":")], float(found.group(1))),  # type: ignore[union-attr]
                            media_type="image/png")

        @app.post("/_fake")
        async def control(request: Request) -> dict[str, Any]:
            for name, value in (await request.json()).items():
                setattr(fake, name, value)
            return {"ok": True}

        return app


def install(fake: FakeFigmaPosts) -> None:
    from content0.providers.zer0 import http

    http.HTTP_FACTORY = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app))


def uninstall() -> None:
    from content0.providers.zer0 import http

    http.HTTP_FACTORY = None


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve the fake Figma API (tests and e2e only).")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    fake = FakeFigmaPosts(image_base=f"http://127.0.0.1:{args.port}")
    uvicorn.run(fake.app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
