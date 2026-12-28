"""POST /api/references and /api/references/upload."""

from __future__ import annotations

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from tests.unit.posts.helpers import make_brand, png

PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
       b"trailer<</Root 1 0 R>>\n%%EOF")


def _rows(ctx) -> list[models.Reference]:
    with tenant_session(ctx) as session:
        return list(session.scalars(select(models.Reference)).all())


def _upload(api, brand_id: str, name: str, data: bytes, mime: str = "application/octet-stream"):
    return api.post("/api/references/upload", data={"brand_id": brand_id}, files={"file": (name, data, mime)})


def test_a_pasted_text_reference_is_stored_and_readable(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    text = 'Survey 2026: <script>alert(1)</script> 42% of teams "ship faster".'

    response = client_as(alpha).post("/api/references", json={"brand_id": brand_id, "kind": "text",
                                                              "title": "  Survey   2026 ", "text": text})

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data == {"id": data["id"], "kind": "text", "title": "Survey 2026", "chars": len(text), "readable": True}
    assert data["id"].startswith("ref_")
    row = _rows(alpha)[0]
    assert (row.brand_id, row.kind, row.text, row.file_id) == (brand_id, "text", text, None)


def test_a_link_reference_is_stored_for_the_agent_to_read_later(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)

    response = client_as(alpha).post("/api/references", json={"brand_id": brand_id, "kind": "url",
                                                              "url": " https://example.com/report?year=2026 "})

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["kind"], data["locator"], data["chars"], data["readable"]) == (
        "url", "https://example.com/report?year=2026", 0, True)
    assert data["title"] == "https://example.com/report?year=2026" and "file" not in data


def test_links_that_are_not_public_web_addresses_are_refused(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    expected = {"ftp://example.com/file": "validation_error", "javascript:alert(1)": "validation_error",
                "http://localhost:8010/api/session": "source_blocked", "http://127.0.0.1/": "source_blocked",
                "http://169.254.169.254/latest/meta-data": "source_blocked",
                "https://user:pass@example.com/": "source_blocked"}
    for url, code in expected.items():
        response = api.post("/api/references", json={"brand_id": brand_id, "kind": "url", "url": url})
        assert response.status_code == 422, url
        assert response.json()["error"]["code"] == code, url
    assert _rows(alpha) == []


def test_malformed_reference_bodies_are_refused(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    bad = [
        {"brand_id": brand_id, "kind": "text", "title": "", "text": "x"},
        {"brand_id": brand_id, "kind": "text", "title": "t", "text": ""},
        {"brand_id": brand_id, "kind": "text", "title": "   ", "text": "x"},
        {"brand_id": brand_id, "kind": "text", "title": "t"},
        {"brand_id": brand_id, "kind": "file", "title": "t", "text": "x"},
        {"brand_id": brand_id, "kind": "url", "url": "https://example.com", "text": "x"},
        {"kind": "text", "title": "t", "text": "x"},
    ]
    for body in bad:
        response = api.post("/api/references", json=body)
        assert response.status_code == 422, body
        assert response.json()["error"]["code"] == "validation_error"
    missing = api.post("/api/references", json={"brand_id": "br_missing", "kind": "text", "title": "t", "text": "x"})
    assert missing.status_code == 404
    assert _rows(alpha) == []


def test_an_uploaded_text_file_is_read_and_stored(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    content = b"# Notes\n\n42% of teams ship faster.\n"
    api = client_as(alpha)

    response = _upload(api, brand_id, "../../field notes.md", content, "text/markdown")

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["kind"], data["title"], data["locator"], data["readable"]) == (
        "file", "field notes.md", "field notes.md", True)
    assert data["chars"] == len("# Notes\n\n42% of teams ship faster.")
    assert data["file"]["mime"] == "text/markdown" and data["file"]["bytes"] == len(content)
    assert api.get(data["file"]["url"]).content == content
    assert _rows(alpha)[0].text == "# Notes\n\n42% of teams ship faster."
    with tenant_session(alpha) as session:
        stored = session.get(models.AssetFile, data["file"]["id"])
        assert (stored.kind, stored.brand_id) == ("reference", brand_id)


def test_an_uploaded_image_is_stored_and_shown_but_not_read(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    image = png((200, 10, 10), size=(32, 20))
    api = client_as(alpha)

    response = _upload(api, brand_id, "Mood.PNG", image, "image/png")

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["kind"], data["title"], data["chars"], data["readable"]) == ("file", "Mood.PNG", 0, False)
    assert (data["file"]["mime"], data["file"]["width"], data["file"]["height"]) == ("image/png", 32, 20)
    assert api.get(data["file"]["url"]).content == image
    assert _rows(alpha)[0].text == ""


def test_unsupported_unreadable_empty_and_oversized_uploads_are_refused(alpha, wiring, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    wiring.settings = wiring.settings.model_copy(update={"max_upload_mb": 1})

    cases = [
        ("tool.exe", b"MZ\x00\x00", 415, "unsupported_file"),
        ("drawing.svg", b"<svg onload='alert(1)'/>", 415, "unsupported_file"),
        ("no-extension", b"hello", 415, "unsupported_file"),
        ("fake.png", b"<script>alert(1)</script>", 415, "unsupported_file"),
        ("really-a-png.jpg", png((1, 2, 3)), 415, "unsupported_file"),
        ("fake.pdf", b"not a pdf at all", 415, "unsupported_file"),
        ("empty.pdf", PDF, 422, "validation_error"),
        ("blank.txt", b"   \n", 422, "validation_error"),
        ("zero.txt", b"", 422, "validation_error"),
        ("big.txt", b"a" * (1024 * 1024 + 1), 413, "file_too_large"),
    ]
    for name, data, status_code, code in cases:
        response = _upload(api, brand_id, name, data)
        assert response.status_code == status_code, (name, response.text)
        assert response.json()["error"]["code"] == code, name
    assert api.post("/api/references/upload", data={"brand_id": brand_id}).status_code == 422
    assert _upload(api, "br_missing", "note.txt", b"hello").status_code == 404
    assert _rows(alpha) == []
    with tenant_session(alpha) as session:
        kinds = [row.kind for row in session.scalars(select(models.AssetFile)).all()]
        assert "reference" not in kinds
