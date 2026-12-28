"""Helpers of the MCP tests: a JSON-RPC client over the test app, result checks, seeding contexts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from fastapi.testclient import TestClient

from content0.deps import Deps
from content0.tenancy.context import Actor, TenantContext
from tests.fakes.fake_zer0 import FakeZer0
from tests.unit.posts.helpers import SubmittedJobs

TOKEN = "mcp-token-one"
OTHER_TOKEN = "mcp-token-two"
PUBLIC = "https://content0.test"


@dataclass
class Mcp:
    client: TestClient
    zer0: FakeZer0
    wiring: Deps
    jobs: SubmittedJobs

    def rpc(self, method: str, params: dict[str, Any] | None = None, *, identity: str | None = None,
            token: str | None = TOKEN, id_: Any = 1) -> Any:
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if identity is not None:
            headers["X-Zer0-Identity"] = identity
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if id_ is not None:
            body["id"] = id_
        return self.client.post("/mcp", json=body, headers=headers)

    def call(self, tool: str, arguments: dict[str, Any] | None = None, *, role: str = "viewer",
             identity: str | None = "", **claims: Any) -> dict[str, Any]:
        """A ``tools/call`` as a person of ``smalltech`` with ``role`` (or the given identity token)."""
        token = self.zer0.mint(roles=[role], **claims) if identity == "" else identity
        response = self.rpc("tools/call", {"name": tool, "arguments": arguments or {}}, identity=token)
        assert response.status_code == 200, response.text
        return response.json()["result"]


def ok(result: dict[str, Any]) -> dict[str, Any]:
    assert result["isError"] is False, result
    return result["structuredContent"]


def refused(result: dict[str, Any]) -> str:
    assert result["isError"] is True, result
    assert "structuredContent" not in result
    return json.loads(result["content"][0]["text"])["error"]


def admin_of(tenant: str) -> TenantContext:
    return TenantContext(tenant=tenant, actor=Actor(sub=f"{tenant}-admin", email=f"admin@{tenant}.test",
                                                    name="Seed Admin"), role="admin", source="web")
