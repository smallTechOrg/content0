"""``POST /mcp``: the bearer check, JSON-RPC methods and the tool list."""

from __future__ import annotations

import pytest

from content0.config import reset_settings
from tests.integration.mcp.support import OTHER_TOKEN, Mcp, refused

READ_TOOLS = {"list_brands", "list_calendar", "list_review_queue", "get_ready_to_post_pack"}
WRITE_TOOLS = {"create_post", "propose_week", "review_post", "submit_post", "attach_asset", "publish_post"}


def test_bearer_missing_or_wrong_is_401(mcp: Mcp) -> None:
    for token in (None, "wrong-token", ""):
        response = mcp.rpc("ping", token=token)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == -32001
    response = mcp.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                               headers={"Authorization": "Basic mcp-token-one"})
    assert response.status_code == 401


def test_every_configured_token_works(mcp: Mcp) -> None:
    assert mcp.rpc("ping").json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert mcp.rpc("ping", token=OTHER_TOKEN).status_code == 200


def test_no_token_configured_is_always_401(mcp: Mcp, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONTENT0_MCP_TOKEN")
    reset_settings()
    for token in (None, "", "mcp-token-one"):
        assert mcp.rpc("ping", token=token).status_code == 401


def test_get_is_405(mcp: Mcp) -> None:
    response = mcp.client.get("/mcp")
    assert response.status_code == 405
    assert response.headers["Allow"] == "POST"


def test_initialize_ping_notification_and_unknown_method(mcp: Mcp) -> None:
    result = mcp.rpc("initialize", {"protocolVersion": "2025-03-26"}).json()["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"]["name"] == "content0"
    assert result["capabilities"] == {"tools": {}}
    assert mcp.rpc("initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-06-18"
    note = mcp.rpc("notifications/initialized", id_=None)
    assert note.status_code == 202 and note.content == b""
    assert mcp.rpc("resources/list").json()["error"]["code"] == -32601
    bad = mcp.client.post("/mcp", content=b"{not json", headers={"Authorization": "Bearer mcp-token-one"})
    assert bad.status_code == 400


def test_tools_list(mcp: Mcp) -> None:
    tools = mcp.rpc("tools/list").json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == READ_TOOLS | WRITE_TOOLS
    for tool in tools:
        assert tool["description"] and len(tool["description"]) > 40
        schema = tool["inputSchema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        if tool["name"] in READ_TOOLS:
            assert tool["annotations"] == {"readOnlyHint": True}
        else:
            assert tool["annotations"] == {"destructiveHint": False}
            assert "readOnlyHint" not in tool["annotations"]


def test_unknown_tool_and_unknown_argument(mcp: Mcp) -> None:
    assert "Unknown tool" in refused(mcp.call("delete_everything"))
    assert "list_brands does not take: date_from" in refused(mcp.call("list_brands", {"date_from": "2027-01-01"}))
