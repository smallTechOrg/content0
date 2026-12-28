"""Brand sources over HTTP."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from content0.brands import sources
from content0.deps import get_deps
from content0.figma.connection import NOT_CONNECTED as FIGMA_NOT_CONNECTED
from content0.tenancy.context import TenantContext
from tests.unit.brands.helpers import FakeWeb, long_text, make_pdf

ClientAs = Callable[[TenantContext], TestClient]


def create(client: TestClient, name: str = "Acme") -> str:
    return client.post("/api/brands", json={"name": name}).json()["data"]["id"]


def test_paste_upload_list_refresh_and_delete(client: TestClient) -> None:
    brand = create(client)
    pasted = client.post(f"/api/brands/{brand}/sources",
                         json={"kind": "paste", "title": "Voice", "text": "<b>Calm</b> & practical."})
    source = pasted.json()["data"]
    assert pasted.status_code == 201 and source["status"] == "ready" and source["preview"] == "<b>Calm</b> & practical."
    assert "locator" not in source and "error" not in source and "connection" not in source
    assert source["created_at"].endswith("Z") and source["fetched_at"].endswith("Z") and source["chars"] == 24

    uploaded = client.post(f"/api/brands/{brand}/sources/upload",
                           files={"file": ("Guide.pdf", make_pdf("Safe margin is 48 px"), "application/pdf")},
                           data={"title": "Guidelines"})
    upload = uploaded.json()["data"]
    assert uploaded.status_code == 201 and (upload["kind"], upload["status"], upload["title"]) == (
        "upload", "ready", "Guidelines")
    assert "48 px" in upload["preview"]
    markdown = client.post(f"/api/brands/{brand}/sources/upload", files={"file": ("notes.md", b"# Notes")})
    assert markdown.json()["data"]["title"] == "notes.md"

    listing = client.get(f"/api/brands/{brand}/sources").json()["data"]
    assert listing["total"] == 3 and [item["kind"] for item in listing["items"]] == ["paste", "upload", "upload"]
    assert client.get(f"/api/brands/{brand}").json()["data"]["source_count"] == 3

    refreshed = client.post(f"/api/brands/{brand}/sources/{upload['id']}/refresh")
    assert refreshed.status_code == 200 and refreshed.json()["data"]["status"] == "ready"   # re-read at once
    deleted = client.delete(f"/api/brands/{brand}/sources/{source['id']}")
    assert deleted.status_code == 200 and deleted.json() == {"data": {"deleted": True}}
    assert client.delete(f"/api/brands/{brand}/sources/{source['id']}").status_code == 404
    assert client.get(f"/api/brands/{brand}/sources").json()["data"]["total"] == 2


def test_upload_errors_415_413_and_a_failed_parse(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    brand = create(client)
    wrong = client.post(f"/api/brands/{brand}/sources/upload", files={"file": ("deck.pptx", b"PK\x03\x04")})
    assert wrong.status_code == 415 and wrong.json()["error"]["code"] == "unsupported_file"
    assert client.post(f"/api/brands/{brand}/sources/upload", data={"title": "x"}).status_code == 422
    broken = client.post(f"/api/brands/{brand}/sources/upload", files={"file": ("scan.pdf", b"%PDF-1.4 junk")})
    assert broken.status_code == 201 and broken.json()["data"]["status"] == "failed"
    assert "could not be read" in broken.json()["data"]["error"]

    monkeypatch.setenv("CONTENT0_MAX_UPLOAD_MB", "1")
    from content0.config import reset_settings
    from content0.deps import reset_deps
    reset_settings()
    reset_deps()
    big = client.post(f"/api/brands/{brand}/sources/upload", files={"file": ("big.txt", b"a" * (1024 * 1024 + 5))})
    assert big.status_code == 413 and big.json()["error"]["code"] == "file_too_large"
    assert client.get(f"/api/brands/{brand}/sources").json()["data"]["total"] == 1


def test_links_are_pending_until_ingested_and_unsafe_or_malformed_ones_are_refused(client: TestClient,
                                                                                  ctx: TenantContext,
                                                                                  web: FakeWeb) -> None:
    brand = create(client)
    web.html("https://acme.example.com/", "<title>Acme</title><main><p>" + long_text("home") + "</p></main>")
    site = client.post(f"/api/brands/{brand}/sources", json={"kind": "website", "url": "https://acme.example.com"})
    assert site.status_code == 201 and site.json()["data"]["status"] == "pending"
    assert site.json()["data"]["locator"] == "https://acme.example.com/"
    dead = client.post(f"/api/brands/{brand}/sources",
                       json={"kind": "website", "url": "https://unreachable.example.org", "title": "Old site"})
    assert dead.json()["data"]["status"] == "pending" and web.requests == []         # nothing fetched in the request

    blocked = client.post(f"/api/brands/{brand}/sources", json={"kind": "url", "url": "http://127.0.0.1:8010/api"})
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "source_blocked"
    for body in ({"kind": "url", "url": "notaurl"}, {"kind": "url"}, {"kind": "paste", "title": "t"},
                 {"kind": "paste", "title": "t", "text": ""}, {"kind": "rss", "url": "https://example.com"},
                 {"kind": "url", "url": "https://example.com", "text": "extra"}):
        response = client.post(f"/api/brands/{brand}/sources", json=body)
        assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error", body

    # what the extraction job does in its gather step
    dev = TenantContext(tenant=ctx.tenant, actor=ctx.actor, role="admin", source="dev")
    asyncio.run(sources.ingest_pending(dev, brand, get_deps().providers))
    after = {item["id"]: item for item in client.get(f"/api/brands/{brand}/sources").json()["data"]["items"]}
    assert after[site.json()["data"]["id"]]["status"] == "ready"
    failed = after[dead.json()["data"]["id"]]
    assert failed["status"] == "failed" and "could not be found" in failed["error"]   # a reason, and the rest went on
    again = client.post(f"/api/brands/{brand}/sources/{failed['id']}/refresh").json()["data"]
    assert again["status"] == "pending" and "error" not in again


@pytest.mark.parametrize("kind,target,url,reason", [
    ("google_doc", "google", "https://docs.example.com/document/d/1", "Connections come through Zer0 (phase 3)"),
    ("figma", "figma", "https://figma.example.com/file/1", FIGMA_NOT_CONNECTED)])
def test_a_google_doc_or_figma_link_without_a_connection_is_a_201_with_an_alternative(
        client: TestClient, kind: str, target: str, url: str, reason: str) -> None:
    brand = create(client)
    response = client.post(f"/api/brands/{brand}/sources", json={"kind": kind, "url": url, "title": "Guidelines"})
    source = response.json()["data"]
    assert response.status_code == 201 and source["status"] == "needs_connection" and "error" not in source
    assert source["connection"]["target"] == target
    assert source["connection"]["state"] == {"state": "not_connected", "reason": reason}
    assert "upload" in source["connection"]["alternatives"]
    listed = client.get(f"/api/brands/{brand}/sources").json()["data"]["items"][0]
    assert listed["status"] == "needs_connection" and listed["connection"]["target"] == target
    refreshed = client.post(f"/api/brands/{brand}/sources/{source['id']}/refresh").json()["data"]
    assert refreshed["status"] == "needs_connection"


def test_source_roles_and_tenant_isolation(client_as: ClientAs, make_ctx: Callable[..., TenantContext],
                                           beta: TenantContext) -> None:
    editor, viewer = make_ctx("alpha", "editor"), make_ctx("alpha", "viewer")
    client = client_as(editor)
    brand = create(client)
    source = client.post(f"/api/brands/{brand}/sources",
                         json={"kind": "paste", "title": "Secret", "text": "Alpha only."}).json()["data"]["id"]

    client = client_as(viewer)
    assert client.get(f"/api/brands/{brand}/sources").status_code == 200
    paste = {"kind": "paste", "title": "t", "text": "x"}
    assert client.post(f"/api/brands/{brand}/sources", json=paste).status_code == 403
    assert client.post(f"/api/brands/{brand}/sources/upload", files={"file": ("a.txt", b"x")}).status_code == 403
    assert client.post(f"/api/brands/{brand}/sources/{source}/refresh").status_code == 403
    assert client.delete(f"/api/brands/{brand}/sources/{source}").status_code == 403

    client = client_as(beta)
    other = create(client, "Beta Co")
    for method, path, kwargs in (
            ("GET", f"/api/brands/{brand}/sources", {}),
            ("POST", f"/api/brands/{brand}/sources", {"json": {"kind": "paste", "title": "t", "text": "x"}}),
            ("POST", f"/api/brands/{brand}/sources/upload", {"files": {"file": ("a.txt", b"x")}}),
            ("POST", f"/api/brands/{brand}/sources/{source}/refresh", {}),
            ("DELETE", f"/api/brands/{brand}/sources/{source}", {}),
            ("POST", f"/api/brands/{other}/sources/{source}/refresh", {}),
            ("DELETE", f"/api/brands/{other}/sources/{source}", {})):
        response = client.request(method, path, **kwargs)
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found", path
    assert client_as(editor).get(f"/api/brands/{brand}/sources").json()["data"]["total"] == 1
