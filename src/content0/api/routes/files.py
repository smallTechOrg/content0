"""``GET /api/files/{file_id}``: the only route that serves stored bytes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response

from content0.deps import get_deps
from content0.storage.files import ADMIN_ONLY_KINDS
from content0.tenancy.context import TenantContext, require_role
from content0.tenancy.deps import require_viewer

router = APIRouter(tags=["service"])

_EXTENSIONS = {
    "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/svg+xml": "svg", "video/mp4": "mp4",
    "application/pdf": "pdf", "text/html": "html", "text/plain": "txt", "text/markdown": "md",
    "font/ttf": "ttf", "font/otf": "otf", "font/woff2": "woff2",
}


@router.get("/files/{file_id}", response_class=FileResponse)
def get_file(file_id: str, request: Request, download: int = 0,
             ctx: TenantContext = Depends(require_viewer)) -> Response:
    files = get_deps().files
    stored = files.info(ctx, file_id)                # FileNotFound (404) for other tenants
    if stored.kind in ADMIN_ONLY_KINDS:
        require_role(ctx, "admin")
    etag = f'"{stored.sha256}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
    }
    if stored.mime == "image/svg+xml" or stored.mime == "text/html":
        headers["Content-Security-Policy"] = "sandbox"
    if download:
        extension = _EXTENSIONS.get(stored.mime, "bin")
        headers["Content-Disposition"] = f'attachment; filename="{stored.id}.{extension}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    # FileResponse answers Range requests (video seeking) with 206.
    return FileResponse(files.open_path(ctx, file_id), media_type=stored.mime, headers=headers)
