from __future__ import annotations

import io
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from content0.deps import Deps
from content0.storage.files import FileNotFound, file_refs, to_file_ref
from content0.tenancy.context import TenantContext

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><rect width="40" height="10"/></svg>'


def png(width: int = 12, height: int = 8) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_a_stored_file_lives_under_tenant_kind_id_ext_and_reads_back(deps: Deps, alpha: TenantContext, workdir) -> None:  # type: ignore[no-untyped-def]
    data = png()
    stored = deps.files.put(alpha, kind="render_png", data=data, ext="png", mime="image/png", brand_id="br_1")
    assert stored.id.startswith("f_") and (stored.width, stored.height, stored.bytes) == (12, 8, len(data))
    path = deps.files.open_path(alpha, stored.id)
    assert path == workdir / "files" / "alpha" / "render_png" / f"{stored.id}.png"
    assert deps.files.read(alpha, stored.id) == data
    assert deps.files.info(alpha, stored.id) == stored
    ref = to_file_ref(stored)
    assert (ref.url, ref.mime, ref.width) == (f"/api/files/{stored.id}", "image/png", 12)
    assert file_refs(alpha, [stored.id, "f_missing"]) == {stored.id: ref}


def test_size_can_be_given_for_files_whose_bytes_do_not_say(deps: Deps, alpha: TenantContext) -> None:
    stored = deps.files.put(alpha, kind="logo", data=SVG, ext=".SVG", mime="image/svg+xml",
                            meta={"width": 40, "height": 10, "original_name": "logo.svg"})
    assert (stored.width, stored.height) == (40, 10)
    assert deps.files.open_path(alpha, stored.id).suffix == ".svg"


def test_deleting_a_file_removes_the_row_and_the_bytes(deps: Deps, alpha: TenantContext) -> None:
    stored = deps.files.put(alpha, kind="preview", data=b"x", ext="png", mime="image/png")
    path = deps.files.open_path(alpha, stored.id)
    deps.files.delete(alpha, stored.id)
    assert not path.exists()
    with pytest.raises(FileNotFound):
        deps.files.read(alpha, stored.id)
    with pytest.raises(FileNotFound):
        deps.files.delete(alpha, stored.id)


def test_the_file_route_serves_bytes_with_type_etag_and_cache_headers(
        client_as: Callable[[TenantContext], TestClient], deps: Deps, alpha: TenantContext) -> None:
    data = png()
    stored = deps.files.put(alpha, kind="render_png", data=data, ext="png", mime="image/png")
    response = client_as(alpha).get(f"/api/files/{stored.id}")
    assert response.status_code == 200 and response.content == data
    assert response.headers["content-type"] == "image/png"
    assert response.headers["etag"] == f'"{stored.sha256}"'
    assert response.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in response.headers
    again = client_as(alpha).get(f"/api/files/{stored.id}", headers={"If-None-Match": f'"{stored.sha256}"'})
    assert again.status_code == 304


def test_download_adds_an_attachment_header(client_as: Callable[[TenantContext], TestClient], deps: Deps,
                                            alpha: TenantContext) -> None:
    stored = deps.files.put(alpha, kind="render_png", data=png(), ext="png", mime="image/png")
    response = client_as(alpha).get(f"/api/files/{stored.id}?download=1")
    assert response.headers["content-disposition"] == f'attachment; filename="{stored.id}.png"'


def test_range_requests_are_answered_for_video_seeking(client_as: Callable[[TenantContext], TestClient], deps: Deps,
                                                       alpha: TenantContext) -> None:
    data = bytes(range(256)) * 4
    stored = deps.files.put(alpha, kind="render_mp4", data=data, ext="mp4", mime="video/mp4",
                            meta={"width": 1080, "height": 1350})
    response = client_as(alpha).get(f"/api/files/{stored.id}", headers={"Range": "bytes=10-19"})
    assert response.status_code == 206
    assert response.content == data[10:20]
    assert response.headers["content-range"] == f"bytes 10-19/{len(data)}"


def test_svg_is_served_sandboxed(client_as: Callable[[TenantContext], TestClient], deps: Deps,
                                 alpha: TenantContext) -> None:
    stored = deps.files.put(alpha, kind="logo", data=SVG, ext="svg", mime="image/svg+xml")
    response = client_as(alpha).get(f"/api/files/{stored.id}")
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["content-type"].startswith("image/svg+xml")


@pytest.mark.parametrize("kind", ["source_upload", "llm_failure"])
def test_source_uploads_and_llm_failures_need_admin(client_as: Callable[[TenantContext], TestClient], deps: Deps,
                                                    make_ctx: Callable[..., TenantContext], kind: str) -> None:
    admin = make_ctx("alpha", "admin")
    stored = deps.files.put(admin, kind=kind, data=b"text", ext="txt", mime="text/plain")  # type: ignore[arg-type]
    for role in ("viewer", "editor"):
        refused = client_as(make_ctx("alpha", role)).get(f"/api/files/{stored.id}")
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "forbidden"
    assert client_as(admin).get(f"/api/files/{stored.id}").content == b"text"


def test_an_unknown_file_is_404_in_the_envelope(client: TestClient) -> None:
    response = client.get("/api/files/f_doesnotexist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
