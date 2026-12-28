"""``POST /hooks/zernio/{tenant}/{connection_id}``: Zernio's signed webhook (A226). No session: the connection's
secret is the proof (HMAC-SHA256 of the raw body in ``X-Zernio-Signature``). Unknown tenant or connection: 404."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from content0.publishing import handoff

router = APIRouter(prefix="/hooks", tags=["hooks"], include_in_schema=False)
MAX_BODY = 512 * 1024


@router.post("/zernio/{tenant}/{connection_id}")
async def zernio(tenant: str, connection_id: str, request: Request) -> JSONResponse:
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too_large"}, status_code=413)
    status, result = handoff.receive_webhook(tenant[:40], connection_id[:40], body, dict(request.headers))
    return JSONResponse({"ok": status == 200, "result": result}, status_code=status)
