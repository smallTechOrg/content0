"""Fonts and logos over HTTP."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.unit.brands.helpers import SVG_LOGO, bundled_family, font_bytes, png_bytes

ClientAs = Callable[[TenantContext], TestClient]


def create(client: TestClient, name: str = "Acme") -> str:
    return client.post("/api/brands", json={"name": name}).json()["data"]["id"]


def test_the_bundled_catalogue_lists_every_family_with_its_licence(client: TestClient) -> None:
    data = client.get("/api/fonts/bundled").json()["data"]
    assert data["total"] == len(bundled_catalog()) == 6
    first = data["items"][0]
    assert set(first) == {"key", "family", "styles", "weight_min", "weight_max", "licence"}
    assert all(item["licence"] and item["weight_min"] <= item["weight_max"] and item["styles"]
               for item in data["items"])


def test_attach_upload_list_and_delete_fonts(client: TestClient) -> None:
    brand = create(client)
    family = bundled_family()
    attached = client.post(f"/api/brands/{brand}/fonts/bundled", json={"key": family.key})
    assert attached.status_code == 201 and len(attached.json()["data"]["items"]) == len(family.files)
    assert client.post(f"/api/brands/{brand}/fonts/bundled", json={"key": "nope"}).status_code == 404
    assert client.post(f"/api/brands/{brand}/fonts/bundled", json={}).status_code == 422

    other = create(client, "Other")
    uploaded = client.post(f"/api/brands/{other}/fonts/upload", files={"file": ("Face.ttf", font_bytes(), "font/ttf")})
    font = uploaded.json()["data"]
    assert uploaded.status_code == 201 and (font["family"], font["source"]) == (family.family, "upload")
    assert font["weight_min"] <= font["weight_max"] and font["style"] in ("normal", "italic")
    served = client.get(font["file"]["url"])
    assert served.status_code == 200 and served.content == font_bytes() and served.headers["content-type"] == "font/ttf"

    bad = client.post(f"/api/brands/{other}/fonts/upload", files={"file": ("Face.ttf", b"definitely not a font")})
    assert bad.status_code == 415 and bad.json()["error"]["code"] == "unsupported_file"
    assert client.post(f"/api/brands/{other}/fonts/upload", files={"file": ("Face.zip", b"PK")}).status_code == 415

    listing = client.get(f"/api/brands/{other}/fonts").json()["data"]
    assert listing["total"] == 1 and listing["items"][0]["id"] == font["id"]
    assert client.delete(f"/api/brands/{brand}/fonts/{font['id']}").status_code == 404   # a font of another brand
    deleted = client.delete(f"/api/brands/{other}/fonts/{font['id']}")
    assert deleted.status_code == 200 and deleted.json() == {"data": {"deleted": True}}
    assert client.get(f"/api/brands/{other}/fonts").json()["data"]["total"] == 0
    assert client.get(font["file"]["url"]).status_code == 404


def test_logos_are_stored_sanitised_served_sandboxed_and_replaced(client: TestClient) -> None:
    brand = create(client)
    hostile = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 60" onload="alert(1)">'
               b'<script>alert(2)</script><a href="javascript:alert(3)"><rect width="300" height="60"/></a></svg>')
    put = client.put(f"/api/brands/{brand}/logos/dark", files={"file": ("logo.svg", hostile, "image/svg+xml")})
    logo = put.json()["data"]
    assert put.status_code == 200 and (logo["ground"], logo["format"], logo["width"], logo["height"]) == (
        "dark", "svg", 300, 60)
    served = client.get(logo["file"]["url"])
    assert served.headers["content-type"].startswith("image/svg+xml")
    assert served.headers["content-security-policy"] == "sandbox"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert b"script" not in served.content and b"onload" not in served.content and b"<rect" in served.content

    png = client.put(f"/api/brands/{brand}/logos/light", files={"file": ("logo.png", png_bytes(200, 50), "image/png")})
    stored = png.json()["data"]
    assert (stored["format"], stored["width"], stored["height"]) == ("png", 200, 50)
    detail = client.get(f"/api/brands/{brand}").json()["data"]
    assert [item["ground"] for item in detail["logos"]] == ["light", "dark"]
    assert detail["readiness"]["logos"] == {"light": True, "dark": True}

    replaced = client.put(f"/api/brands/{brand}/logos/dark", files={"file": ("new.svg", SVG_LOGO)})
    assert replaced.json()["data"]["width"] == 400 and client.get(logo["file"]["url"]).status_code == 404
    assert len(client.get(f"/api/brands/{brand}").json()["data"]["logos"]) == 2

    assert client.put(f"/api/brands/{brand}/logos/sideways", files={"file": ("l.svg", SVG_LOGO)}).status_code == 422
    for name, data in (("l.jpg", b"\xff\xd8\xff\xe0jpeg"), ("l.svg", b"<svg><broken"), ("l.svg", b"<html/>")):
        response = client.put(f"/api/brands/{brand}/logos/light", files={"file": (name, data)})
        assert response.status_code == 415 and response.json()["error"]["code"] == "unsupported_file", name
    deleted = client.delete(f"/api/brands/{brand}/logos/dark")
    assert deleted.status_code == 200 and deleted.json() == {"data": {"deleted": True}}
    assert client.delete(f"/api/brands/{brand}/logos/dark").status_code == 404
    assert client.get(f"/api/brands/{brand}").json()["data"]["readiness"]["logos"] == {"light": True, "dark": False}


def test_only_admins_change_fonts_and_logos_and_other_tenants_see_nothing(
        client_as: ClientAs, make_ctx: Callable[..., TenantContext], beta: TenantContext) -> None:
    admin, editor = make_ctx("alpha", "admin"), make_ctx("alpha", "editor")
    client = client_as(admin)
    brand = create(client)
    font = client.post(f"/api/brands/{brand}/fonts/upload", files={"file": ("f.ttf", font_bytes())}).json()["data"]
    logo = client.put(f"/api/brands/{brand}/logos/light", files={"file": ("l.svg", SVG_LOGO)}).json()["data"]
    key = bundled_family().key

    client = client_as(editor)
    assert client.get(f"/api/brands/{brand}/fonts").status_code == 200
    assert client.get("/api/fonts/bundled").status_code == 200
    for method, path, kwargs in (
            ("POST", f"/api/brands/{brand}/fonts/bundled", {"json": {"key": key}}),
            ("POST", f"/api/brands/{brand}/fonts/upload", {"files": {"file": ("f.ttf", font_bytes())}}),
            ("DELETE", f"/api/brands/{brand}/fonts/{font['id']}", {}),
            ("PUT", f"/api/brands/{brand}/logos/dark", {"files": {"file": ("l.svg", SVG_LOGO)}}),
            ("DELETE", f"/api/brands/{brand}/logos/light", {})):
        response = client.request(method, path, **kwargs)
        assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden", path

    client = client_as(beta)
    for method, path, kwargs in (
            ("GET", f"/api/brands/{brand}/fonts", {}),
            ("POST", f"/api/brands/{brand}/fonts/bundled", {"json": {"key": key}}),
            ("POST", f"/api/brands/{brand}/fonts/upload", {"files": {"file": ("f.ttf", font_bytes())}}),
            ("DELETE", f"/api/brands/{brand}/fonts/{font['id']}", {}),
            ("PUT", f"/api/brands/{brand}/logos/light", {"files": {"file": ("l.svg", SVG_LOGO)}}),
            ("DELETE", f"/api/brands/{brand}/logos/light", {}),
            ("GET", logo["file"]["url"], {}), ("GET", font["file"]["url"], {})):
        response = client.request(method, path, **kwargs)
        assert response.status_code == 404, path
    detail = client_as(admin).get(f"/api/brands/{brand}").json()["data"]
    assert len(detail["fonts"]) == 1 and len(detail["logos"]) == 1
