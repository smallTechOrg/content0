"""References: material attached to one request (api.md). Mounted under ``/api``.

Pasted text, PDF, TXT and MD are read by the agent; a link is stored and read when the post is produced;
images are stored and shown to reviewers only (A12).
"""

from __future__ import annotations

import io
from pathlib import PurePath

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.brands import textio
from content0.contracts.api import Envelope, ReferenceCreate, TextReferenceCreate
from content0.contracts.api import Reference as ReferenceView
from content0.db.models import Brand
from content0.db.models import Reference as ReferenceRow
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import AppError, NotFound, ValidationFailed
from content0.storage.files import to_file_ref
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor

router = APIRouter(tags=["references"])

TITLE_CHARS = 200
UNSUPPORTED = "This file type is not supported. Use PDF, TXT, MD, PNG or JPG."
_IMAGES = {".png": ("PNG", "image/png"), ".jpg": ("JPEG", "image/jpeg"), ".jpeg": ("JPEG", "image/jpeg")}
_TEXT_MIMES = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown",
               ".markdown": "text/markdown"}


def _require_brand(ctx: TenantContext, brand_id: str) -> None:
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        if brand is None or brand.archived_at is not None:
            raise NotFound("This brand does not exist.")


def _save(ctx: TenantContext, row: ReferenceRow, *, readable: bool = True) -> ReferenceView:
    with tenant_session(ctx) as session:
        session.add(row)
        session.flush()
        file = to_file_ref(get_deps().files.info(ctx, row.file_id)) if row.file_id else None
        return ReferenceView(id=row.id, kind=row.kind, title=row.title, locator=row.locator,  # type: ignore[arg-type]
                             file=file, chars=len(row.text or ""), readable=readable)


def add_reference(ctx: TenantContext, body: ReferenceCreate) -> ReferenceView:  # type: ignore[valid-type]
    _require_brand(ctx, body.brand_id)
    if isinstance(body, TextReferenceCreate):
        text = body.text.replace("\x00", "").strip()[:textio.MAX_TEXT_CHARS]
        title = " ".join(body.title.split())
        if not text or not title:
            raise ValidationFailed("Give the reference a title and some text.")
        return _save(ctx, ReferenceRow(brand_id=body.brand_id, kind="text", title=title, text=text))
    url = textio.check_url(body.url)
    return _save(ctx, ReferenceRow(brand_id=body.brand_id, kind="url", title=url[:TITLE_CHARS], locator=url,
                                   text=""))


def _image_size(data: bytes, expected: str) -> tuple[int, int]:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
            if image.format != expected:
                raise ValueError(image.format)
            return image.width, image.height
    except Exception as exc:
        raise AppError("unsupported_file", "This image cannot be read.", "Use a PNG or JPG file.", 415) from exc


def add_reference_upload(ctx: TenantContext, brand_id: str, name: str, data: bytes) -> ReferenceView:
    _require_brand(ctx, brand_id)
    settings, files = get_deps().settings, get_deps().files
    if len(data) > settings.max_upload_bytes:
        raise AppError("file_too_large", f"The file is larger than {settings.max_upload_mb} MB.", None, 413)
    if not data:
        raise ValidationFailed("The file is empty.")
    clean = PurePath(name.replace("\\", "/")).name.strip() or "reference"
    title, suffix = clean[:TITLE_CHARS], PurePath(clean).suffix.lower()
    if suffix in _IMAGES:
        image_format, mime = _IMAGES[suffix]
        width, height = _image_size(data, image_format)
        stored = files.put(ctx, kind="reference", data=data, ext=suffix, mime=mime, brand_id=brand_id,
                           meta={"width": width, "height": height})
        return _save(ctx, ReferenceRow(brand_id=brand_id, kind="file", title=title, locator=clean,
                                       file_id=stored.id, text=""), readable=False)
    if suffix not in _TEXT_MIMES:
        raise AppError("unsupported_file", UNSUPPORTED, None, 415)
    try:
        text = textio.file_to_text(clean, data)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    stored = files.put(ctx, kind="reference", data=data, ext=suffix, mime=_TEXT_MIMES[suffix], brand_id=brand_id)
    return _save(ctx, ReferenceRow(brand_id=brand_id, kind="file", title=title, locator=clean, file_id=stored.id,
                                   text=text))


@router.post("/references", status_code=201, response_model=Envelope[ReferenceView])
def create_reference(body: ReferenceCreate = Body(...),
                     ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    return ok(add_reference(ctx, body), status=201)


@router.post("/references/upload", status_code=201, response_model=Envelope[ReferenceView])
def upload_reference(brand_id: str = Form(..., max_length=40), file: UploadFile = File(...),
                     ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    data = file.file.read(get_deps().settings.max_upload_bytes + 1)       # one byte over is enough for a 413
    return ok(add_reference_upload(ctx, brand_id, file.filename or "", data), status=201)
