"""``GcsFileStore`` keeps the ``FileStore`` contract of the local store, on a fake bucket; ``GcsBucket`` speaks
the Cloud Storage JSON API (checked against a mock transport)."""

from __future__ import annotations

import functools
import io
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from PIL import Image

import content0.gcp as gcp
import content0.storage.gcs as gcs_module
from content0.config import get_settings, reset_settings
from content0.deps import build_files
from content0.errors import ConfigError
from content0.storage.files import FileNotFound
from content0.storage.gcs import GcsBucket, GcsFileStore, ObjectMissing
from content0.tenancy.context import TenantContext
from tests.integration.runtime.fakes import FakeBucket


def png(width: int = 12, height: int = 8) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def bucket() -> FakeBucket:
    return FakeBucket()


@pytest.fixture
def store(bucket: FakeBucket, tmp_path: Path) -> GcsFileStore:
    return GcsFileStore(bucket, cache_dir=tmp_path / "cache")


def test_put_writes_the_object_under_tenant_kind_id_ext_and_the_row(store: GcsFileStore, bucket: FakeBucket,
                                                                    alpha: TenantContext, tmp_path: Path) -> None:
    data = png()
    stored = store.put(alpha, kind="render_png", data=data, ext=".PNG", mime="image/png", brand_id="br_1")
    key = f"alpha/render_png/{stored.id}.png"
    assert bucket.objects == {key: (data, "image/png")}
    assert (stored.width, stored.height, stored.bytes) == (12, 8, len(data))
    assert store.info(alpha, stored.id) == stored
    assert store.read(alpha, stored.id) == data
    path = store.open_path(alpha, stored.id)
    assert path == tmp_path / "cache" / key and path.read_bytes() == data


def test_open_path_downloads_once_and_reuses_the_cached_copy(store: GcsFileStore, bucket: FakeBucket,
                                                             alpha: TenantContext) -> None:
    stored = store.put(alpha, kind="logo", data=b"<svg/>", ext="svg", mime="image/svg+xml",
                       meta={"width": 40, "height": 10})
    assert (stored.width, stored.height) == (40, 10)
    store.open_path(alpha, stored.id)
    store.open_path(alpha, stored.id)
    assert len(bucket.downloads) == 1


def test_another_tenant_cannot_read_open_or_delete_a_file(store: GcsFileStore, bucket: FakeBucket,
                                                          alpha: TenantContext, beta: TenantContext) -> None:
    stored = store.put(alpha, kind="render_png", data=png(), ext="png", mime="image/png")
    for call in (store.read, store.open_path, store.info, store.delete):
        with pytest.raises(FileNotFound):
            call(beta, stored.id)
    assert bucket.downloads == [] and len(bucket.objects) == 1


def test_delete_removes_the_row_the_object_and_the_cached_copy(store: GcsFileStore, bucket: FakeBucket,
                                                               alpha: TenantContext) -> None:
    stored = store.put(alpha, kind="preview", data=png(), ext="png", mime="image/png")
    cached = store.open_path(alpha, stored.id)
    store.delete(alpha, stored.id)
    assert bucket.objects == {} and not cached.exists()
    with pytest.raises(FileNotFound):
        store.info(alpha, stored.id)


def test_a_missing_object_is_file_not_found(store: GcsFileStore, bucket: FakeBucket, alpha: TenantContext) -> None:
    stored = store.put(alpha, kind="render_png", data=png(), ext="png", mime="image/png")
    bucket.objects.clear()
    with pytest.raises(FileNotFound):
        store.open_path(alpha, stored.id)


def test_a_failed_upload_leaves_no_row(store: GcsFileStore, bucket: FakeBucket, alpha: TenantContext) -> None:
    from sqlalchemy import select

    from content0.db.models import AssetFile
    from content0.db.session import tenant_session

    bucket.fail_upload = True
    with pytest.raises(RuntimeError):
        store.put(alpha, kind="render_png", data=png(), ext="png", mime="image/png")
    with tenant_session(alpha) as session:
        assert session.scalars(select(AssetFile)).all() == []


def test_the_cache_stays_under_its_limit_oldest_first(bucket: FakeBucket, alpha: TenantContext,
                                                      tmp_path: Path) -> None:
    store = GcsFileStore(bucket, cache_dir=tmp_path / "cache", cache_limit_bytes=250)
    ids = [store.put(alpha, kind="render_html", data=bytes([n]) * 100, ext="html", mime="text/html").id
           for n in range(3)]
    paths = [store.open_path(alpha, file_id) for file_id in ids]
    assert not paths[0].exists() and paths[1].exists() and paths[2].exists()
    assert store.read(alpha, ids[0]) == bytes([0]) * 100   # downloaded again


def test_the_gcs_backend_is_chosen_by_setting_and_needs_a_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_FILES_BACKEND", "gcs")
    reset_settings()
    with pytest.raises(ConfigError, match="CONTENT0_FILES_BUCKET"):
        build_files(get_settings())
    monkeypatch.setenv("CONTENT0_FILES_BUCKET", "content0-staging-files")
    reset_settings()
    files = build_files(get_settings())
    assert isinstance(files, GcsFileStore) and files.bucket.bucket == "content0-staging-files"  # type: ignore[attr-defined]


# --- the JSON API client ---------------------------------------------------------------------------------------

def test_gcs_bucket_uploads_downloads_and_deletes_through_the_json_api(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []
    stored: dict[str, bytes] = {}
    flaky = {"left": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["authorization"] == "Bearer tok"
        if request.method == "POST":
            if flaky["left"]:
                flaky["left"] -= 1
                return httpx.Response(503)
            assert request.url.path == "/upload/storage/v1/b/content0-staging-files/o"
            assert request.url.params["uploadType"] == "media"
            stored[request.url.params["name"]] = request.content
            return httpx.Response(200, json={"name": request.url.params["name"]})
        raw = request.url.raw_path.decode().split("?", 1)[0]
        assert raw == "/storage/v1/b/content0-staging-files/o/alpha%2Frender_png%2Ff_1.png"
        key = unquote(raw.rsplit("/", 1)[1])
        if request.method == "GET":
            assert request.url.params["alt"] == "media"
            return httpx.Response(200, content=stored[key]) if key in stored else httpx.Response(404)
        return httpx.Response(204)

    sleeps: list[float] = []
    monkeypatch.setattr(gcs_module, "request", functools.partial(gcp.request, sleep=sleeps.append))
    bucket = GcsBucket("content0-staging-files", token=lambda: "tok",
                       client=httpx.Client(transport=httpx.MockTransport(handler)))
    bucket.upload("alpha/render_png/f_1.png", b"bytes", "image/png")
    assert sleeps == [0.5]                       # one 503, retried
    assert seen[-1].headers["content-type"] == "image/png"
    assert bucket.download("alpha/render_png/f_1.png") == b"bytes"
    bucket.delete("alpha/render_png/f_1.png")
    stored.clear()
    with pytest.raises(ObjectMissing):
        bucket.download("alpha/render_png/f_1.png")
    assert [request.method for request in seen] == ["POST", "POST", "GET", "DELETE", "GET"]


def test_the_metadata_token_is_cached_until_it_nearly_expires() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers["metadata-flavor"] == "Google"
        return httpx.Response(200, json={"access_token": f"t{len(calls)}", "expires_in": 3599})

    token = gcp.MetadataToken(client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert (token(), token()) == ("t1", "t1")
    assert len(calls) == 1
