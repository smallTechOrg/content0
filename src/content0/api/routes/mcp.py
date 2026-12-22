"""``POST /mcp`` (P3-C): the MCP server for Zer0 (Slack, Claude). Mounted at the root (not under ``/api``).

Streamable HTTP, stateless, JSON responses only (shape of sales0's ``web/routes/mcp.py``). EVERY request is
authenticated with ``Authorization: Bearer <token>`` against ``CONTENT0_MCP_TOKEN`` (comma-separated allowed;
constant-time compare). With no token configured the endpoint answers 401: MCP is off, never open.

Methods: ``initialize``, ``ping``, ``tools/list``, ``tools/call``; notifications are accepted with 202. Every
``tools/call`` carries ``X-Zer0-Identity`` and runs as that person (``content0.mcp.server``). The tools are in
``content0.mcp.tools``. Tokens are never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from content0 import __version__
from content0.config import Settings, get_settings
from content0.logging import get_logger
from content0.mcp.server import annotations, call_tool
from content0.mcp.tools import TOOLS

router = APIRouter(tags=["mcp"])
log = get_logger("content0.mcp")

SUPPORTED_VERSIONS = ("2025-06-18", "2025-03-26")
IDENTITY_HEADER = "x-zer0-identity"
_HEADERS = {"Cache-Control": "no-store"}


def mcp_tokens(settings: Settings) -> list[str]:
    secret = settings.mcp_token.get_secret_value() if settings.mcp_token else ""
    return [token.strip() for token in secret.split(",") if token.strip()]


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def authorized(header: str, tokens: list[str]) -> bool:
    scheme, _, supplied = header.partition(" ")
    if scheme.lower() != "bearer" or not supplied.strip():
        return False
    given = _digest(supplied.strip())
    ok = False
    for token in tokens:  # no early exit: constant work per configured token
        ok |= hmac.compare_digest(given, _digest(token))
    return ok


def _rpc_error(id_: Any, code: int, message: str, status: int = 200,
               headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}},
                        status_code=status, headers={**_HEADERS, **(headers or {})})


def _result(id_: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": result}, headers=_HEADERS)


@router.get("/mcp", include_in_schema=False)
def mcp_get() -> Response:
    return Response(status_code=405, headers={"Allow": "POST", **_HEADERS})


@router.post("/mcp", include_in_schema=False)
async def mcp_post(request: Request) -> Response:
    tokens = mcp_tokens(get_settings())
    if not tokens or not authorized(request.headers.get("authorization", ""), tokens):
        if tokens:
            log.warning("mcp_auth_rejected", client=request.client.host if request.client else "unknown")
        return _rpc_error(None, -32001, "Unauthorized: a valid bearer token is required.", 401,
                          {"WWW-Authenticate": "Bearer"})
    try:
        msg = json.loads(await request.body())
    except ValueError:
        return _rpc_error(None, -32700, "Parse error", 400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_error(None, -32600, "Invalid request (batches are not supported)", 400)
    method, id_ = msg["method"], msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if "id" not in msg:  # a notification (notifications/initialized, ...): accepted, no body
        return Response(status_code=202, headers=_HEADERS)
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _result(id_, {
            "protocolVersion": asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "content0", "version": __version__},
        })
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": [
            {"name": t.name, "description": t.description, "inputSchema": t.input_schema, "annotations": annotations(t)}
            for t in TOOLS
        ]})
    if method == "tools/call":
        header = request.headers.get(IDENTITY_HEADER)
        return _result(id_, await run_in_threadpool(call_tool, params, header))
    return _rpc_error(id_, -32601, f"Method not found: {method}")
