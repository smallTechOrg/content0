"""Serve the built web app (``frontend/dist``) from the API process: one origin (A25)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from content0.api.envelope import error_body
from content0.auth import session as web_session
from content0.config import FRONTEND_DIST, get_settings

RESERVED_PREFIXES: tuple[str, ...] = ("api/", "health", "auth/", "mcp", "internal/", "assets/")
NOT_BUILT = (
    "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>content0</title></head><body>"
    "<h1>content0</h1><p>The web app has not been built yet. From the repo root run "
    "<code>ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci</code> and "
    "<code>ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build</code>, then reload.</p></body></html>"
)


def install_spa(app: FastAPI, dist: Path | None = None) -> None:
    """Mount ``/assets`` and answer every other non-API GET with ``index.html`` (client-side routes)."""
    root = (dist or FRONTEND_DIST).resolve()
    assets = root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request) -> Response:
        if path.startswith(RESERVED_PREFIXES) or path in ("api", "auth", "internal", "assets"):
            return JSONResponse(error_body("not_found", "Not found."), status_code=404)
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)   # favicon and other files at the root of the build
        settings = get_settings()
        if not settings.developer_mode:
            found = web_session.read(settings, request.cookies.get(web_session.COOKIE))
            if found is not None and found.due(settings):
                # a page load with a session Zer0 confirmed too long ago: re-check silently, then come back here
                here = "/" + path + (f"?{request.url.query}" if request.url.query else "")
                return RedirectResponse(f"/auth/zer0/start?silent=1&next={quote(here, safe='')}", status_code=303,
                                        headers={"Cache-Control": "no-store"})
        index = root / "index.html"
        if not index.is_file():
            return HTMLResponse(NOT_BUILT, status_code=503)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
