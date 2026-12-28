"""``FileStore``: stored bytes under ``<tenant>/<kind>/<file_id>.<ext>``. Callers hold file ids, never paths."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel
from sqlalchemy import select

from content0.contracts.api import FileRef
from content0.db.models import AssetFile
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.ids import new_id
from content0.tenancy.context import TenantContext

FileKind = Literal[
    "logo", "font", "source_upload", "reference", "preview", "render_png", "render_html", "render_mp4",
    "render_gif", "render_pdf", "llm_failure", "upload",
]
ADMIN_ONLY_KINDS: frozenset[str] = frozenset({"source_upload", "llm_failure"})
_SIZED_MIMES = ("image/png", "image/jpeg", "image/gif", "image/webp")


class FileNotFound(NotFound):
    def __init__(self) -> None:
        super().__init__("This file does not exist.")


class StoredFile(BaseModel):
    id: str
    kind: str
    mime: str
    bytes: int
    sha256: str
    width: int | None = None
    height: int | None = None


class FileStore(Protocol):
    def put(self, ctx: TenantContext, *, kind: FileKind, data: bytes, ext: str, mime: str,
            brand_id: str | None = None, meta: dict | None = None) -> StoredFile: ...

    def read(self, ctx: TenantContext, file_id: str) -> bytes: ...

    def open_path(self, ctx: TenantContext, file_id: str) -> Path: ...

    def delete(self, ctx: TenantContext, file_id: str) -> None: ...

    def info(self, ctx: TenantContext, file_id: str) -> StoredFile: ...


def to_file_ref(stored: StoredFile) -> FileRef:
    return FileRef(id=stored.id, url=f"/api/files/{stored.id}", mime=stored.mime, bytes=stored.bytes,
                   width=stored.width, height=stored.height)


def _stored(row: AssetFile) -> StoredFile:
    return StoredFile(id=row.id, kind=row.kind, mime=row.mime, bytes=row.bytes, sha256=row.sha256,
                      width=row.width, height=row.height)


def file_refs(ctx: TenantContext, file_ids: list[str]) -> dict[str, FileRef]:
    """``FileRef`` per existing file id of this tenant, in one query. Unknown ids are left out."""
    wanted = [file_id for file_id in dict.fromkeys(file_ids) if file_id]
    if not wanted:
        return {}
    with tenant_session(ctx) as session:
        rows = session.scalars(select(AssetFile).where(AssetFile.id.in_(wanted))).all()
        return {row.id: to_file_ref(_stored(row)) for row in rows}


def _image_size(data: bytes, mime: str) -> tuple[int | None, int | None]:
    if mime not in _SIZED_MIMES:
        return None, None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.width, image.height
    except Exception:
        return None, None


class LocalFileStore:
    """Files in a directory on this machine (``CONTENT0_FILES_DIR``)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def put(self, ctx: TenantContext, *, kind: FileKind, data: bytes, ext: str, mime: str,
            brand_id: str | None = None, meta: dict | None = None) -> StoredFile:
        """Store the bytes and write the ``asset_file`` row. ``meta`` may carry ``width`` and ``height``
        for files whose size cannot be read from the bytes (video, SVG)."""
        file_id = new_id("f_")
        clean_ext = "".join(ch for ch in ext.lower().lstrip(".") if ch.isalnum()) or "bin"
        clean_kind = "".join(ch for ch in kind if ch.isalnum() or ch == "_")
        key = f"{ctx.tenant}/{clean_kind}/{file_id}.{clean_ext}"
        meta = dict(meta or {})
        width, height = _image_size(data, mime)
        width = width if width is not None else _int_or_none(meta.get("width"))
        height = height if height is not None else _int_or_none(meta.get("height"))
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            with tenant_session(ctx) as session:
                row = AssetFile(id=file_id, brand_id=brand_id, kind=kind, storage_key=key, mime=mime,
                                bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), width=width,
                                height=height, meta=meta)
                session.add(row)
                session.flush()
                return _stored(row)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def info(self, ctx: TenantContext, file_id: str) -> StoredFile:
        return _stored(self._row(ctx, file_id))

    def read(self, ctx: TenantContext, file_id: str) -> bytes:
        return self.open_path(ctx, file_id).read_bytes()

    def open_path(self, ctx: TenantContext, file_id: str) -> Path:
        row = self._row(ctx, file_id)
        path = self._path(ctx, row.storage_key)
        if not path.is_file():
            raise FileNotFound()
        return path

    def delete(self, ctx: TenantContext, file_id: str) -> None:
        with tenant_session(ctx) as session:
            row = session.get(AssetFile, file_id)
            if row is None:
                raise FileNotFound()
            path = self._path(ctx, row.storage_key)
            session.delete(row)
        path.unlink(missing_ok=True)

    def _row(self, ctx: TenantContext, file_id: str) -> AssetFile:
        with tenant_session(ctx) as session:
            row = session.get(AssetFile, file_id)
            if row is None:
                raise FileNotFound()
            return row

    def _path(self, ctx: TenantContext, key: str) -> Path:
        """The path of a storage key, verified to belong to the context's tenant."""
        if not key.startswith(ctx.tenant + "/") or ".." in Path(key).parts:
            raise FileNotFound()
        return self.root / key


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
