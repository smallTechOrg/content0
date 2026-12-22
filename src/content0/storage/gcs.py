"""``GcsFileStore``: the ``FileStore`` of the production runtime (``CONTENT0_FILES_BACKEND=gcs``).

Same contract as ``LocalFileStore``: the object name is ``<tenant>/<kind>/<file_id>.<ext>``, built only here;
every operation looks the ``asset_file`` row up through ``tenant_session(ctx)`` and verifies the key starts with
the tenant. ``open_path`` downloads the object once into a local cache (ffmpeg, Range answers, the renderer) and
keeps the cache under a size limit, oldest first (A182). The bucket is private; bytes leave it only through
``GET /api/files/{id}``.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from content0.db.models import AssetFile
from content0.db.session import tenant_session
from content0.gcp import MetadataToken, TokenProvider, request
from content0.ids import new_id
from content0.storage.files import FileKind, FileNotFound, StoredFile, _image_size, _int_or_none, _stored
from content0.tenancy.context import TenantContext

CACHE_LIMIT_BYTES = 512 * 1024 * 1024
STORAGE_API = "https://storage.googleapis.com"


class ObjectMissing(Exception):
    """The object is not in the bucket."""


class BucketClient(Protocol):
    def upload(self, name: str, data: bytes, content_type: str) -> None: ...

    def download(self, name: str) -> bytes: ...        # ObjectMissing when absent

    def delete(self, name: str) -> None: ...           # absent is fine


class GcsBucket:
    """One bucket through the Cloud Storage JSON API, as the runtime service account."""

    def __init__(self, bucket: str, *, token: TokenProvider | None = None, client: httpx.Client | None = None,
                 base_url: str = STORAGE_API) -> None:
        self.bucket = bucket
        self._token = token or MetadataToken()
        self._client = client or httpx.Client(timeout=httpx.Timeout(120, connect=10))
        self._base = base_url.rstrip("/")

    def _object_url(self, name: str) -> str:
        return f"{self._base}/storage/v1/b/{quote(self.bucket, safe='')}/o/{quote(name, safe='')}"

    def upload(self, name: str, data: bytes, content_type: str) -> None:
        url = f"{self._base}/upload/storage/v1/b/{quote(self.bucket, safe='')}/o"
        response = request(self._client, self._token, "POST", url, params={"uploadType": "media", "name": name},
                           content=data, headers={"Content-Type": content_type or "application/octet-stream"})
        response.raise_for_status()

    def download(self, name: str) -> bytes:
        response = request(self._client, self._token, "GET", self._object_url(name), params={"alt": "media"})
        if response.status_code == 404:
            raise ObjectMissing(name)
        response.raise_for_status()
        return response.content

    def delete(self, name: str) -> None:
        response = request(self._client, self._token, "DELETE", self._object_url(name))
        if response.status_code not in (200, 204, 404):
            response.raise_for_status()


def default_cache_dir() -> Path:
    return Path(tempfile.gettempdir()) / "content0-files"


class GcsFileStore:
    """Files in a private Cloud Storage bucket (``CONTENT0_FILES_BUCKET``)."""

    def __init__(self, bucket: BucketClient, cache_dir: Path | None = None,
                 cache_limit_bytes: int = CACHE_LIMIT_BYTES) -> None:
        self.bucket = bucket
        self.cache_dir = Path(cache_dir or default_cache_dir())
        self.cache_limit_bytes = cache_limit_bytes
        self._lock = threading.Lock()

    def put(self, ctx: TenantContext, *, kind: FileKind, data: bytes, ext: str, mime: str,
            brand_id: str | None = None, meta: dict | None = None) -> StoredFile:
        """Store the bytes and write the ``asset_file`` row (as ``LocalFileStore.put``)."""
        file_id = new_id("f_")
        clean_ext = "".join(ch for ch in ext.lower().lstrip(".") if ch.isalnum()) or "bin"
        clean_kind = "".join(ch for ch in kind if ch.isalnum() or ch == "_")
        key = f"{ctx.tenant}/{clean_kind}/{file_id}.{clean_ext}"
        meta = dict(meta or {})
        width, height = _image_size(data, mime)
        width = width if width is not None else _int_or_none(meta.get("width"))
        height = height if height is not None else _int_or_none(meta.get("height"))
        self.bucket.upload(key, data, mime)
        try:
            with tenant_session(ctx) as session:
                row = AssetFile(id=file_id, brand_id=brand_id, kind=kind, storage_key=key, mime=mime,
                                bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), width=width,
                                height=height, meta=meta)
                session.add(row)
                session.flush()
                return _stored(row)
        except BaseException:
            self.bucket.delete(key)
            raise

    def info(self, ctx: TenantContext, file_id: str) -> StoredFile:
        return _stored(self._row(ctx, file_id))

    def read(self, ctx: TenantContext, file_id: str) -> bytes:
        return self.open_path(ctx, file_id).read_bytes()

    def open_path(self, ctx: TenantContext, file_id: str) -> Path:
        row = self._row(ctx, file_id)
        key = self._key(ctx, row.storage_key)
        path = self.cache_dir / key
        if path.is_file() and path.stat().st_size == row.bytes:
            os.utime(path)   # recently used: pruned last
            return path
        try:
            data = self.bucket.download(key)
        except ObjectMissing:
            raise FileNotFound() from None
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.{threading.get_ident()}.part")
        partial.write_bytes(data)
        partial.replace(path)
        self._prune(keep=path)
        return path

    def delete(self, ctx: TenantContext, file_id: str) -> None:
        with tenant_session(ctx) as session:
            row = session.get(AssetFile, file_id)
            if row is None:
                raise FileNotFound()
            key = self._key(ctx, row.storage_key)
            session.delete(row)
        self.bucket.delete(key)
        (self.cache_dir / key).unlink(missing_ok=True)

    def _row(self, ctx: TenantContext, file_id: str) -> AssetFile:
        with tenant_session(ctx) as session:
            row = session.get(AssetFile, file_id)
            if row is None:
                raise FileNotFound()
            return row

    @staticmethod
    def _key(ctx: TenantContext, key: str) -> str:
        """The storage key, verified to belong to the context's tenant."""
        if not key.startswith(ctx.tenant + "/") or ".." in Path(key).parts:
            raise FileNotFound()
        return key

    def _prune(self, keep: Path) -> None:
        """Delete the least recently used cached files until the cache is under its limit."""
        with self._lock:
            entries = []
            total = 0
            for path in self.cache_dir.rglob("*"):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if path.is_file():
                    entries.append((stat.st_mtime, stat.st_size, path))
                    total += stat.st_size
            for _, size, path in sorted(entries):
                if total <= self.cache_limit_bytes:
                    break
                if path == keep:
                    continue
                path.unlink(missing_ok=True)
                total -= size
