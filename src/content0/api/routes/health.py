"""``GET /health``: public, cheap, no envelope."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from content0.config import get_settings
from content0.db.system import ping

router = APIRouter(tags=["service"])


@router.get("/health")
def health() -> JSONResponse:
    version = get_settings().version or "dev"
    if ping():
        return JSONResponse({"status": "ok", "version": version})
    return JSONResponse({"status": "error", "version": version}, status_code=503)
