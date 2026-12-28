"""P4-U: upload a post made elsewhere (multipart), and add or replace the files of an uploaded post."""

from __future__ import annotations

import datetime as dt
import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse

from content0.api.envelope import ok
from content0.clock import ensure_utc
from content0.contracts.api import Envelope, PostDetail
from content0.errors import ValidationFailed
from content0.posts import service, upload
from content0.tenancy.context import TenantContext
from content0.tenancy.deps import require_editor

router = APIRouter(tags=["upload"])


async def _incoming(files: list[UploadFile]) -> list[upload.Incoming]:
    return [upload.Incoming(name=item.filename or "file", data=await item.read(), mime=item.content_type or "")
            for item in files]


def _when(value: str | None) -> dt.datetime | None:
    if not value or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationFailed("publish_at: give a date and time like 2026-12-24T09:00:00Z.") from exc
    if parsed.tzinfo is None:
        raise ValidationFailed("publish_at: give the time zone (for example ending in Z).")
    return ensure_utc(parsed)


@router.post("/posts/upload", status_code=201, response_model=Envelope[PostDetail])
async def upload_post(brand_id: str = Form(..., max_length=40), caption: str = Form("", max_length=10_000),
                      captions: str = Form("", max_length=40_000), channels: str = Form("", max_length=100),
                      title: str = Form("", max_length=300), publish_at: str = Form("", max_length=40),
                      slot_id: str = Form("", max_length=40), files: list[UploadFile] = File(...),
                      ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    """``channels``: comma-separated; ``captions``: optional JSON ``{channel: text}`` beside the one caption."""
    per_channel = None
    if captions.strip():
        try:
            per_channel = {str(key): str(value) for key, value in json.loads(captions).items()}
        except (ValueError, AttributeError) as exc:
            raise ValidationFailed("captions: a JSON object of channel to caption.") from exc
    chosen = [part.strip().lower() for part in channels.split(",") if part.strip()]
    post_id = upload.create_post(ctx, brand_id=brand_id, files=await _incoming(files), caption=caption,
                                 captions=per_channel, channels=chosen or None, title=title,
                                 publish_at=_when(publish_at), slot_id=slot_id or None)
    return ok(service.get_post(ctx, post_id), status=201)


@router.post("/posts/{post_id}/upload", response_model=Envelope[PostDetail])
async def attach_files(post_id: str, replace: bool = Form(False), files: list[UploadFile] = File(...),
                       ctx: TenantContext = Depends(require_editor)) -> JSONResponse:
    upload.attach(ctx, post_id, await _incoming(files), replace=replace)
    return ok(service.get_post(ctx, post_id))
