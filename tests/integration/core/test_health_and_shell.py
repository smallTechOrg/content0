from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from content0.db import system


def test_health_answers_ok_and_the_version(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "dev"}


def test_health_carries_the_deployed_version(monkeypatch: pytest.MonkeyPatch, client: TestClient, settings) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "version", "abc1234")
    assert client.get("/health").json() == {"status": "ok", "version": "abc1234"}


def test_health_is_503_when_the_database_is_down(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    from content0.api.routes import health

    monkeypatch.setattr(health, "ping", lambda: False)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "error", "version": "dev"}
    assert system.ping() is True


def test_every_response_carries_a_request_id(client: TestClient) -> None:
    first = client.get("/health").headers["X-Request-ID"]
    second = client.get("/health").headers["X-Request-ID"]
    assert first.startswith("req_") and first != second


def test_an_unknown_api_route_answers_404_in_the_envelope(client: TestClient) -> None:
    for method in ("get", "post", "put", "patch", "delete"):
        response = getattr(client, method)("/api/no-such-thing")
        assert response.status_code == 404, method
        assert response.json() == {"error": {"code": "not_found", "message": "Not found."}}


def test_every_router_is_mounted(app) -> None:  # type: ignore[no-untyped-def]
    from content0.api.app import API_ROUTERS

    names = {module.__name__.rsplit(".", 1)[-1] for module in API_ROUTERS}
    assert names == {"session", "jobs", "files", "usage", "brands", "sources", "brand_assets", "extraction",
                     "posts", "references", "calendar", "ideas", "weekly_batches", "review", "notifications",
                     "properties", "memory", "video", "publications", "performance", "uploads", "posting", "figma"}
    paths = set(app.openapi()["paths"])
    assert {"/health", "/api/session", "/api/jobs/{job_id}", "/api/jobs/{job_id}/cancel", "/api/files/{file_id}",
            "/api/usage"} <= paths


def test_the_web_app_is_served_for_client_side_routes(client: TestClient) -> None:
    from content0.config import FRONTEND_DIST

    for path in ("/", "/library", "/posts/po_123", "/calendar"):
        response = client.get(path)
        if (FRONTEND_DIST / "index.html").is_file():
            assert response.status_code == 200
            assert "text/html" in response.headers["content-type"]
            assert '<div id="root">' in response.text
        else:
            assert response.status_code == 503
            assert "has not been built" in response.text


def test_an_unhandled_error_becomes_internal_error_without_details(app) -> None:  # type: ignore[no-untyped-def]
    @app.get("/api/_boom")
    def boom() -> None:
        raise RuntimeError("secret internals")

    app.router.routes.insert(0, app.router.routes.pop())      # ahead of the catch-all routes
    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/api/_boom")
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "internal_error", "message": "Something went wrong on our side."}}
