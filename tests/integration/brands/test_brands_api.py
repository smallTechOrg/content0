"""Brands, versions, validate and knowledge search over HTTP."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import FAMILY, design_dict
from tests.unit.brands.helpers import SVG_LOGO, bundled_design, bundled_family, png_bytes

ClientAs = Callable[[TenantContext], TestClient]


def create(client: TestClient, name: str = "Acme") -> str:
    response = client.post("/api/brands", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def add_logos(client: TestClient, brand: str) -> None:
    assert client.put(f"/api/brands/{brand}/logos/light", files={"file": ("l.svg", SVG_LOGO)}).status_code == 200
    assert client.put(f"/api/brands/{brand}/logos/dark", files={"file": ("d.png", png_bytes())}).status_code == 200


def save_body(design: dict | None = None, **extra: object) -> dict:
    return {"profile": {"name": "Acme"}, "design_system": design or bundled_design(), **extra}


def test_create_list_rename_and_archive_a_brand(client: TestClient) -> None:
    assert client.get("/api/brands").json() == {"data": {"items": [], "total": 0}}
    created = client.post("/api/brands", json={"name": "Acme"})
    detail = created.json()["data"]
    assert created.status_code == 201 and detail["status"] == "draft" and detail["version"] is None
    assert detail["version_id"] is None and detail["profile"] is None and detail["design_system"] is None
    assert detail["pending_proposal_id"] is None and detail["fonts"] == [] and detail["logos"] == []
    assert detail["readiness"]["ready"] is False and detail["updated_at"].endswith("Z")
    brand = detail["id"]

    duplicate = client.post("/api/brands", json={"name": "acme"})
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "conflict"
    create(client, "Zeta")
    listing = client.get("/api/brands", params={"limit": 1, "offset": 1}).json()["data"]
    assert listing["total"] == 2 and [item["name"] for item in listing["items"]] == ["Zeta"]

    renamed = client.patch(f"/api/brands/{brand}", json={"name": "Acme Labs"})
    assert renamed.status_code == 200 and renamed.json()["data"]["name"] == "Acme Labs"
    assert client.get(f"/api/brands/{brand}").json()["data"]["name"] == "Acme Labs"
    archived = client.delete(f"/api/brands/{brand}")
    assert archived.status_code == 200 and archived.json() == {"data": {"archived": True}}
    assert client.get(f"/api/brands/{brand}").status_code == 404
    assert [item["name"] for item in client.get("/api/brands").json()["data"]["items"]] == ["Zeta"]


def test_brand_requests_are_validated(client: TestClient) -> None:
    for body in ({"name": ""}, {"name": "x" * 81}, {}, {"name": "ok", "tenant": "other"}):
        response = client.post("/api/brands", json=body)
        assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error", body
    assert "tenant" in client.post("/api/brands", json={"name": "ok", "tenant": "x"}).json()["error"]["message"]
    assert client.get("/api/brands", params={"limit": 51}).status_code == 422
    missing = client.get("/api/brands/br_nope")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_save_list_read_and_restore_versions(client: TestClient) -> None:
    brand = create(client)
    add_logos(client, brand)
    saved = client.post(f"/api/brands/{brand}/versions", json=save_body(note="first"))
    first = saved.json()["data"]
    assert saved.status_code == 201 and (first["status"], first["version"]) == ("active", 1)
    assert first["readiness"]["ready"] is True
    assert {font["family"] for font in first["fonts"]} == {bundled_family().family}         # attached by the save
    assert all(font["source"] == "bundled" and font["file"]["url"].startswith("/api/files/") for font in first["fonts"])
    assert first["provenance"]["/design_system/palette/0"]["status"] == "manual"

    edited = bundled_design()
    edited["margins"]["safe_px"] = 64
    second = client.post(f"/api/brands/{brand}/versions", json=save_body(edited)).json()["data"]
    assert second["version"] == 2 and second["design_system"]["margins"]["safe_px"] == 64

    versions = client.get(f"/api/brands/{brand}/versions").json()["data"]
    assert versions["total"] == 2
    assert [(v["number"], v["note"], v["current"], v["created_by"]) for v in versions["items"]] == [
        (2, "", True, "dev"), (1, "first", False, "dev")]
    one = client.get(f"/api/brands/{brand}/versions/{first['version_id']}").json()["data"]
    assert set(one) == {"profile", "design_system", "provenance", "number", "note"} and one["number"] == 1
    assert one["design_system"]["margins"]["safe_px"] == first["design_system"]["margins"]["safe_px"]

    restored = client.post(f"/api/brands/{brand}/versions/{first['version_id']}/restore")
    assert restored.status_code == 201 and restored.json()["data"]["version"] == 3
    assert restored.json()["data"]["design_system"] == first["design_system"]
    assert client.get(f"/api/brands/{brand}/versions").json()["data"]["total"] == 3
    assert client.post(f"/api/brands/{brand}/versions/bv_nope/restore").status_code == 404
    assert client.get(f"/api/brands/{brand}/versions/bv_nope").status_code == 404


def test_saving_is_blocked_by_errors_with_the_issues_in_the_details(client: TestClient) -> None:
    brand = create(client)
    no_font = client.post(f"/api/brands/{brand}/versions", json=save_body(design_dict()))
    assert no_font.status_code == 422 and no_font.json()["error"]["code"] == "validation_error"
    issues = no_font.json()["error"]["details"]["issues"]
    assert {"path", "code", "severity", "message"} == set(issues[0])
    assert {issue["code"] for issue in issues if issue["severity"] == "error"} == {"font_missing"}
    assert any(issue["code"] == "font_missing" and FAMILY in issue["message"] for issue in issues)
    # no logo yet is a warning, never an error (A132)
    assert {issue["severity"] for issue in issues if issue["code"] == "logo_missing"} == {"warning"}
    unknown = client.post(f"/api/brands/{brand}/versions", json=save_body(surprise=1))
    assert unknown.status_code == 422 and "surprise" in unknown.json()["error"]["message"]
    bad_schema = bundled_design()
    bad_schema["palette"][0]["hex"] = "not-a-colour"
    assert client.post(f"/api/brands/{brand}/versions", json=save_body(bad_schema)).status_code == 422
    assert client.get(f"/api/brands/{brand}").json()["data"]["version"] is None
    no_logo = client.post(f"/api/brands/{brand}/versions", json=save_body())
    assert no_logo.status_code == 201, no_logo.text                       # saved without a logo
    readiness = no_logo.json()["data"]["readiness"]
    assert readiness["ready"] is True and readiness["logos_missing"] == ["light", "dark"]
    assert {issue["code"]: issue["severity"] for issue in readiness["issues"]} == {"logo_missing": "warning"}


def test_validate_answers_issues_and_readiness_and_never_saves(client: TestClient) -> None:
    brand = create(client)
    response = client.post("/api/design-system/validate", json={"brand_id": brand, "design_system": design_dict()})
    data = response.json()["data"]
    assert response.status_code == 200 and set(data) == {"issues", "readiness"}
    assert data["readiness"]["fonts_missing"] == [FAMILY] and data["readiness"]["logos_missing"] == ["light", "dark"]
    assert data["readiness"]["ready"] is False and data["readiness"]["issues"] == data["issues"]
    add_logos(client, brand)
    clean = client.post("/api/design-system/validate",
                        json={"brand_id": brand, "design_system": bundled_design()}).json()["data"]
    assert [issue for issue in clean["issues"] if issue["severity"] == "error"] == []
    assert clean["readiness"]["has_version"] is False
    assert client.get(f"/api/brands/{brand}").json()["data"]["version"] is None
    assert client.post("/api/design-system/validate",
                       json={"brand_id": "br_nope", "design_system": bundled_design()}).status_code == 404


def test_knowledge_search_over_http(client: TestClient) -> None:
    brand = create(client)
    client.post(f"/api/brands/{brand}/sources", json={"kind": "paste", "title": "Pricing <b>",
                                                      "text": "Pricing is forty euros a seat. <script>x</script>"})
    client.post(f"/api/brands/{brand}/sources", json={"kind": "paste", "title": "Voice", "text": "Calm and practical."})
    found = client.get(f"/api/brands/{brand}/knowledge/search", params={"q": "pricing seat"}).json()["data"]
    assert found["total"] == 1 and set(found["items"][0]) == {"source_id", "title", "text", "score"}
    assert found["items"][0]["title"] == "Pricing <b>" and "<script>x</script>" in found["items"][0]["text"]
    assert client.get(f"/api/brands/{brand}/knowledge/search", params={"q": "zebra"}).json()["data"] == {
        "items": [], "total": 0}
    assert client.get(f"/api/brands/{brand}/knowledge/search").json()["data"]["total"] == 0
    assert client.get(f"/api/brands/{brand}/knowledge/search", params={"q": "x", "k": 0}).status_code == 422
    assert client.get("/api/brands/br_nope/knowledge/search", params={"q": "pricing"}).status_code == 404


def test_roles_viewers_read_editors_create_and_only_admins_save(client_as: ClientAs,
                                                              make_ctx: Callable[..., TenantContext]) -> None:
    admin, editor, viewer = make_ctx("alpha", "admin"), make_ctx("alpha", "editor"), make_ctx("alpha", "viewer")
    client = client_as(admin)
    brand = create(client)
    add_logos(client, brand)
    version = client.post(f"/api/brands/{brand}/versions", json=save_body()).json()["data"]["version_id"]

    client = client_as(viewer)
    assert client.get("/api/brands").status_code == 200 and client.get(f"/api/brands/{brand}").status_code == 200
    assert client.get(f"/api/brands/{brand}/versions").status_code == 200
    assert client.get(f"/api/brands/{brand}/knowledge/search", params={"q": "x"}).status_code == 200
    for method, path, body in (
            ("post", "/api/brands", {"name": "Mine"}),
            ("post", "/api/design-system/validate", {"brand_id": brand, "design_system": bundled_design()}),
            ("post", f"/api/brands/{brand}/preview", {"visual_type": "hero_number", "mode": "dark",
                                                      "size_key": "linkedin_portrait"})):
        response = getattr(client, method)(path, json=body)
        assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden", path

    client = client_as(editor)
    assert client.post("/api/brands", json={"name": "Editor made"}).status_code == 201
    assert client.post("/api/design-system/validate",
                       json={"brand_id": brand, "design_system": bundled_design()}).status_code == 200
    for method, path, body in (
            ("patch", f"/api/brands/{brand}", {"name": "Renamed"}),
            ("delete", f"/api/brands/{brand}", None),
            ("post", f"/api/brands/{brand}/versions", save_body()),
            ("post", f"/api/brands/{brand}/versions/{version}/restore", None)):
        response = client.request(method.upper(), path, json=body)
        assert response.status_code == 403, path
    assert client_as(admin).get(f"/api/brands/{brand}").json()["data"]["name"] == "Acme"


def test_a_brand_of_alpha_is_not_listed_readable_searchable_or_usable_by_beta(
        client_as: ClientAs, alpha: TenantContext, beta: TenantContext) -> None:
    client = client_as(alpha)
    brand = create(client)
    add_logos(client, brand)
    version = client.post(f"/api/brands/{brand}/versions", json=save_body()).json()["data"]["version_id"]
    client.post(f"/api/brands/{brand}/sources", json={"kind": "paste", "title": "Secret", "text": "Alpha pricing."})

    client = client_as(beta)
    assert client.get("/api/brands").json()["data"] == {"items": [], "total": 0}
    calls = [
        ("GET", f"/api/brands/{brand}", None), ("PATCH", f"/api/brands/{brand}", {"name": "Taken"}),
        ("DELETE", f"/api/brands/{brand}", None), ("GET", f"/api/brands/{brand}/versions", None),
        ("GET", f"/api/brands/{brand}/versions/{version}", None),
        ("POST", f"/api/brands/{brand}/versions", save_body()),
        ("POST", f"/api/brands/{brand}/versions/{version}/restore", None),
        ("POST", "/api/design-system/validate", {"brand_id": brand, "design_system": bundled_design()}),
        ("POST", f"/api/brands/{brand}/preview", {"visual_type": "hero_number", "mode": "dark",
                                                  "size_key": "linkedin_portrait"}),
        ("GET", f"/api/brands/{brand}/knowledge/search?q=pricing", None),
    ]
    for method, path, body in calls:
        response = client.request(method, path, json=body)
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found", path
    assert client.post("/api/brands", json={"name": "Acme"}).status_code == 201       # the name is free for beta
    assert client_as(alpha).get(f"/api/brands/{brand}").json()["data"]["version"] == 1
