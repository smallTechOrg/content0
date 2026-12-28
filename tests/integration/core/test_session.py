from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from content0.db.models import AppUser, Tenant
from content0.db.session import tenant_session
from content0.figma.connection import NOT_CONNECTED as FIGMA_NOT_CONNECTED
from content0.publishing import posting
from content0.tenancy.context import TenantContext


def test_developer_mode_session_is_the_default_tenant_as_admin(client: TestClient) -> None:
    response = client.get("/api/session")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tenant"] == "local"
    assert data["user"] == {"sub": "dev", "email": "dev@localhost", "name": "Developer"}
    assert (data["role"], data["mode"]) == ("admin", "dev")
    assert data["llm_configured"] is False
    assert data["connections"] == {
        "google": {"state": "not_connected", "reason": "Connections come through Zer0 (phase 3)"},
        "figma": {"state": "not_connected", "reason": FIGMA_NOT_CONNECTED},                       # A232: a pasted token
        "publisher": {"state": "not_connected", "reason": posting.NOT_CONNECTED},       # A223: Zernio, no key
        "performance": {"state": "not_connected",
                        "reason": "No performance source is connected. Connect Zernio, or type the numbers in or "
                                  "import a CSV."},
    }
    assert data["channels"] == [
        {"key": "linkedin", "label": "LinkedIn company page", "caption_limit": 3000},
        {"key": "x", "label": "X", "caption_limit": 280},
        {"key": "instagram", "label": "Instagram", "caption_limit": 2200},
    ]
    assert isinstance(data["capabilities"]["video"]["available"], bool)
    assert set(data) == {"tenant", "user", "role", "mode", "llm_configured", "capabilities", "connections", "channels"}


def test_nothing_in_the_request_can_change_the_tenant(client: TestClient) -> None:
    response = client.get("/api/session?tenant=beta", headers={"X-Tenant": "beta", "X-Zer0-Tenant": "beta"})
    assert response.json()["data"]["tenant"] == "local"


def test_the_default_tenant_setting_is_the_developer_mode_tenant(monkeypatch: pytest.MonkeyPatch,
                                                                client: TestClient, settings) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "default_tenant", "acme")
    assert client.get("/api/session").json()["data"]["tenant"] == "acme"


def test_video_is_reported_unavailable_with_the_reason_when_ffmpeg_is_missing(
        monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    from content0.api.routes import session as session_route

    monkeypatch.setattr(session_route, "ffmpeg_path", lambda settings: None)
    video = client.get("/api/session").json()["data"]["capabilities"]["video"]
    assert video["available"] is False
    assert "ffmpeg" in video["reason"] and "CONTENT0_FFMPEG_PATH" in video["reason"]


def test_llm_configured_reflects_the_settings(monkeypatch: pytest.MonkeyPatch, client: TestClient, settings) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "llm_base_url", "https://gateway.example.test/v1")
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("sk-not-real"))
    monkeypatch.setattr(settings, "llm_model", "m")
    body = client.get("/api/session").text
    assert '"llm_configured":true' in body
    assert "sk-not-real" not in body


def test_first_use_creates_the_tenant_row_and_the_dev_user(client: TestClient, ctx: TenantContext) -> None:
    client.get("/api/session")
    client.get("/api/session")
    with tenant_session(ctx) as session:
        users = session.scalars(select(AppUser)).all()
        assert [(u.sub, u.role) for u in users] == [("dev", "admin")]
        assert users[0].last_seen_at is not None
    from content0.db.system import list_tenants

    assert list_tenants() == ["local"]
    assert Tenant.__tablename__ == "tenant"


def test_outside_developer_mode_the_api_answers_401_with_the_login_url(monkeypatch: pytest.MonkeyPatch,
                                                                       client: TestClient, settings) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "zer0_issuer", "https://zer0.example.test")
    response = client.get("/api/session")
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "unauthenticated"
    assert error["details"] == {"login_url": "/auth/zer0/start"}
    assert client.get("/health").status_code == 200          # health stays public


def test_roles_viewer_cannot_cancel_and_only_admin_reads_usage(
        client_as: Callable[[TenantContext], TestClient], make_ctx: Callable[..., TenantContext]) -> None:
    viewer, editor, admin = (make_ctx("alpha", role) for role in ("viewer", "editor", "admin"))
    assert client_as(viewer).get("/api/session").json()["data"]["role"] == "viewer"
    refused = client_as(viewer).get("/api/usage")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "forbidden"
    assert client_as(editor).get("/api/usage").status_code == 403
    usage = client_as(admin).get("/api/usage")
    assert usage.status_code == 200
    assert {"llm_calls", "prompt_tokens", "completion_tokens", "jobs", "since"} == set(usage.json()["data"])
    assert client_as(viewer).post("/api/jobs/job_x/cancel").status_code == 403
    assert client_as(editor).post("/api/jobs/job_x/cancel").status_code == 404


def test_usage_totals_count_this_tenants_calls_and_jobs(client_as: Callable[[TenantContext], TestClient],
                                                       alpha: TenantContext, beta: TenantContext) -> None:
    from content0.db.models import Job, LlmCall

    with tenant_session(alpha) as session:
        session.add_all([LlmCall(purpose="plan", model="m", prompt_tokens=10, completion_tokens=4),
                         LlmCall(purpose="draft", model="m", prompt_tokens=20, completion_tokens=6),
                         Job(kind="produce_post", status="succeeded")])
    with tenant_session(beta) as session:
        session.add(LlmCall(purpose="plan", model="m", prompt_tokens=999, completion_tokens=999))
    data = client_as(alpha).get("/api/usage").json()["data"]
    assert (data["llm_calls"], data["prompt_tokens"], data["completion_tokens"], data["jobs"]) == (2, 30, 10, 1)
    assert data["since"].endswith("Z")
    future = client_as(alpha).get("/api/usage", params={"from": "2999-01-01T00:00:00Z"}).json()["data"]
    assert (future["llm_calls"], future["jobs"]) == (0, 0)
    assert client_as(alpha).get("/api/usage", params={"from": "not-a-date"}).status_code == 422
