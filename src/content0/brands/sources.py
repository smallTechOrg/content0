"""Create and ingest brand sources."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import anyio
from sqlalchemy import select

from content0.brands import knowledge, textio
from content0.brands.assets import brand_row, check_size
from content0.clock import utc_now
from content0.contracts.api import (
    PasteSourceCreate,
    Source,
    SourceConnection,
    SourceCreate,
)
from content0.db.models import BrandSource
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import AppError, NotFound, ValidationFailed
from content0.logging import get_logger
from content0.providers.base import SourceContent, SourceError, SourceRef
from content0.providers.not_connected import ALTERNATIVES, TARGET_OF_KIND
from content0.providers.registry import Providers
from content0.providers.zer0.figma import owned_file_ids
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

PREVIEW_CHARS = 300
_UPLOAD_MIMES = {".pdf": "application/pdf", ".md": "text/markdown", ".markdown": "text/markdown",
                 ".txt": "text/plain"}
_UPLOAD_NAMES = {"application/pdf": "upload.pdf", "text/markdown": "upload.md", "text/plain": "upload.txt"}
_FAILED_FALLBACK = "This source could not be read."


@dataclass(frozen=True)
class UploadedFile:
    name: str
    mime: str
    data: bytes


def _view(ctx: TenantContext, row: BrandSource, providers: Providers) -> Source:
    connection = None
    if row.kind in TARGET_OF_KIND and row.status == "needs_connection":
        target = TARGET_OF_KIND[row.kind]
        connection = SourceConnection(target=target,  # type: ignore[arg-type]
                                      state=providers.connections.state(ctx, target),
                                      alternatives=ALTERNATIVES[row.kind])
    return Source(id=row.id, kind=row.kind, title=row.title, locator=row.locator,  # type: ignore[arg-type]
                  status=row.status, error=row.error, chars=len(row.text or ""),  # type: ignore[arg-type]
                  preview=(row.text or "")[:PREVIEW_CHARS], connection=connection, fetched_at=row.fetched_at,
                  created_at=row.created_at)


def _set_ready(session, row: BrandSource, text: str, *, harvest: dict | None = None) -> None:  # type: ignore[no-untyped-def]
    text = text[: textio.MAX_TEXT_CHARS]
    row.text = text
    row.harvest = dict(harvest or {})
    row.content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    row.status, row.error, row.fetched_at = "ready", None, utc_now()
    session.flush()
    knowledge.replace_chunks(session, row)


def _set_failed(row: BrandSource, reason: str) -> None:
    row.status, row.error, row.fetched_at = "failed", (reason or _FAILED_FALLBACK)[:500], utc_now()


def _upload_extension(name: str) -> str:
    lower = name.lower().strip()
    for extension in textio.UPLOAD_EXTENSIONS:
        if lower.endswith(extension):
            return extension
    raise AppError("unsupported_file", textio.UNSUPPORTED_MESSAGE, None, 415)


def _link(kind: str, url: str) -> str:
    try:
        return textio.check_url(url)
    except SourceError as exc:
        if exc.code == "source_blocked":
            raise AppError("source_blocked", exc.message, exc.hint, 422) from exc
        raise ValidationFailed(exc.message) from exc


def add_source(ctx: TenantContext, brand_id: str, body: SourceCreate,
               upload: UploadedFile | None = None) -> Source:
    """Create a source. Paste and upload are parsed here (``ready`` or ``failed``); links come back
    ``pending``; kinds that need a connection come back ``needs_connection`` (not an error).

    With ``upload`` the source is the uploaded file (see ``add_upload``) and only ``body.title`` is used."""
    deps = get_deps()
    providers = deps.providers
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)

    if upload is not None:
        return add_upload(ctx, brand_id, upload, getattr(body, "title", None))

    row = BrandSource(brand_id=brand_id, kind=body.kind, added_by_email=ctx.actor.email)
    text: str | None = None
    if isinstance(body, PasteSourceCreate):
        row.title = body.title.strip()[:300] or "Pasted text"
        text = body.text.replace("\x00", "").strip()
    else:
        row.locator = _link(body.kind, body.url)
        row.title = ((body.title or "").strip() or row.locator)[:300]
        row.status = "needs_connection" if providers.needs_connection(body.kind, ctx) else "pending"
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        session.add(row)
        session.flush()
        if text is not None:
            if text:
                _set_ready(session, row, text)
            else:
                _set_failed(row, "The pasted text is empty.")
        session.flush()
        view = _view(ctx, row, providers)
    log.info("source_added", kind=view.kind, status=view.status, chars=view.chars)
    return view


def add_upload(ctx: TenantContext, brand_id: str, upload: UploadedFile, title: str | None = None) -> Source:
    """An uploaded PDF, TXT or MD file: stored, parsed at once, ``ready`` or ``failed``.
    415 ``unsupported_file`` for another type; 413 ``file_too_large``."""
    deps = get_deps()
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
    check_size(upload.data)
    extension = _upload_extension(upload.name)
    text, reason = "", None
    try:
        text = textio.file_to_text(upload.name, upload.data)       # AppError 415 for a wrong type
    except ValueError as exc:
        reason = str(exc)
    stored = deps.files.put(ctx, kind="source_upload", data=upload.data, ext=extension,
                            mime=_UPLOAD_MIMES[extension], brand_id=brand_id,
                            meta={"original_name": upload.name[:200]})
    try:
        with tenant_session(ctx) as session:
            brand_row(session, brand_id)
            row = BrandSource(brand_id=brand_id, kind="upload", file_id=stored.id,
                              title=((title or "").strip() or upload.name.strip() or "Uploaded file")[:300],
                              added_by_email=ctx.actor.email)
            session.add(row)
            session.flush()
            if reason is None:
                _set_ready(session, row, text)
            else:
                _set_failed(row, reason)
            session.flush()
            view = _view(ctx, row, deps.providers)
    except BaseException:
        deps.files.delete(ctx, stored.id)
        raise
    log.info("source_added", kind="upload", status=view.status, chars=view.chars)
    return view


def _source_row(session, brand_id: str, source_id: str) -> BrandSource:  # type: ignore[no-untyped-def]
    brand_row(session, brand_id)
    row = session.get(BrandSource, source_id)
    if row is None or row.brand_id != brand_id:
        raise NotFound("This source does not exist.")
    return row


def list_sources(ctx: TenantContext, brand_id: str) -> list[Source]:
    providers = get_deps().providers
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        rows = session.scalars(select(BrandSource).where(BrandSource.brand_id == brand_id)
                               .order_by(BrandSource.created_at, BrandSource.id)).all()
        return [_view(ctx, row, providers) for row in rows]


def get_source(ctx: TenantContext, brand_id: str, source_id: str) -> Source:
    with tenant_session(ctx) as session:
        return _view(ctx, _source_row(session, brand_id, source_id), get_deps().providers)


def refresh_source(ctx: TenantContext, brand_id: str, source_id: str) -> Source:
    """Back to ``pending`` (``needs_connection`` while the connection is missing). Paste and upload are
    read again at once; links are fetched by the next extraction."""
    deps = get_deps()
    with tenant_session(ctx) as session:
        row = _source_row(session, brand_id, source_id)
        kind, file_id = row.kind, row.file_id
    data: bytes | None = None
    name = "upload.txt"
    if kind == "upload" and file_id:
        try:
            name = _UPLOAD_NAMES.get(deps.files.info(ctx, file_id).mime, name)
            data = deps.files.read(ctx, file_id)
        except NotFound:
            data = None
    with tenant_session(ctx) as session:
        row = _source_row(session, brand_id, source_id)
        if kind == "paste":
            if row.text.strip():
                _set_ready(session, row, row.text)
            else:
                _set_failed(row, "The pasted text is empty.")
        elif kind == "upload":
            if data is None:
                _set_failed(row, "The uploaded file is missing. Upload it again.")
            else:
                try:
                    _set_ready(session, row, textio.file_to_text(name, data))
                except (ValueError, AppError) as exc:
                    _set_failed(row, exc.message if isinstance(exc, AppError) else str(exc))
        else:
            row.status = "needs_connection" if deps.providers.needs_connection(kind, ctx) else "pending"
            row.error = None
        session.flush()
        return _view(ctx, row, deps.providers)


def delete_source(ctx: TenantContext, brand_id: str, source_id: str) -> None:
    with tenant_session(ctx) as session:
        row = _source_row(session, brand_id, source_id)
        file_id = row.file_id
        owned = owned_file_ids(row.harvest)           # Figma frames and logos kept as references
        session.delete(row)                           # chunks go with it
    _delete_files(ctx, owned | ({file_id} if file_id else set()))


def usable_source_count(ctx: TenantContext, brand_id: str) -> int:
    """Sources an extraction can read: ready ones and links still waiting to be fetched."""
    with tenant_session(ctx) as session:
        rows = session.scalars(select(BrandSource.status).where(BrandSource.brand_id == brand_id)).all()
    return sum(1 for status in rows if status in ("ready", "pending"))


# --- ingestion -------------------------------------------------------------------------------------------

def _pending_refs(ctx: TenantContext, brand_id: str, providers: Providers,
                  source_ids: list[str] | None) -> list[SourceRef]:
    refs: list[SourceRef] = []
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        query = select(BrandSource).where(BrandSource.brand_id == brand_id)
        if source_ids is not None:
            query = query.where(BrandSource.id.in_(source_ids))
        for row in session.scalars(query.order_by(BrandSource.created_at, BrandSource.id)):
            waiting = row.kind in TARGET_OF_KIND and row.status in ("pending", "needs_connection")
            if waiting and providers.needs_connection(row.kind, ctx):
                row.status = "needs_connection"       # visible state, never an error
                continue
            if row.status == "pending" or waiting:
                refs.append(SourceRef(kind=row.kind, title=row.title, locator=row.locator, file_id=row.file_id,
                                      text=row.text if row.kind == "paste" else None, source_id=row.id,
                                      brand_id=brand_id, on_behalf_of=row.added_by_email or None))
    return refs


def _store_result(ctx: TenantContext, source_id: str, content: SourceContent | None, reason: str | None,
                  code: str | None = None) -> None:
    """``code`` of a borrowed source's failure: ``needs_connection`` is a state (Zer0's reason is kept),
    ``connection_unavailable`` leaves the source waiting so the next run tries again."""
    new_files = owned_file_ids(content.harvest) if content is not None else set()
    unused: set[str] = set()
    with tenant_session(ctx) as session:
        row = session.get(BrandSource, source_id)
        if row is None:                               # deleted while it was being fetched
            unused = new_files
        elif content is None and code in ("needs_connection", "connection_unavailable"):
            row.status = "needs_connection" if code == "needs_connection" else "pending"
            row.error, row.fetched_at = (reason or _FAILED_FALLBACK)[:500], utc_now()
        elif content is None:
            _set_failed(row, reason or _FAILED_FALLBACK)
        elif not content.text.strip():
            _set_failed(row, "Nothing readable was found.")
            unused = new_files
        elif row.status == "ready" and row.content_hash == content.content_hash:
            row.fetched_at = utc_now()
            unused = new_files - owned_file_ids(row.harvest)
        else:
            unused = owned_file_ids(row.harvest) - new_files      # files of the reading this one replaces
            if row.kind in TARGET_OF_KIND and row.title == row.locator and content.title.strip():
                row.title = content.title.strip()[:300]           # the file's own name, not its link
            _set_ready(session, row, content.text, harvest=content.harvest)
        if row is not None:
            log.info("source_fetch", kind=row.kind, status=row.status, chars=len(row.text or ""), error=row.error)
    _delete_files(ctx, unused)


def _delete_files(ctx: TenantContext, file_ids: set[str]) -> None:
    files = get_deps().files
    for file_id in file_ids:
        try:
            files.delete(ctx, file_id)
        except NotFound:
            continue


def _views(ctx: TenantContext, brand_id: str, providers: Providers, source_ids: list[str] | None) -> list[Source]:
    with tenant_session(ctx) as session:
        query = select(BrandSource).where(BrandSource.brand_id == brand_id)
        if source_ids is not None:
            query = query.where(BrandSource.id.in_(source_ids))
        rows = session.scalars(query.order_by(BrandSource.created_at, BrandSource.id)).all()
        return [_view(ctx, row, providers) for row in rows]


async def ingest_pending(ctx: TenantContext, brand_id: str, providers: Providers,
                         source_ids: list[str] | None = None) -> list[Source]:
    """Fetch and parse every pending source; store text, chunks and harvest. Never raises for one bad
    source.

    Returns every source of the brand (or of ``source_ids``) as it stands afterwards: ``ready``, ``failed``
    with a plain reason, or ``needs_connection``. Raises only ``NotFound`` for a brand that does not exist."""
    refs = await anyio.to_thread.run_sync(_pending_refs, ctx, brand_id, providers, source_ids)
    for ref in refs:
        content: SourceContent | None = None
        reason: str | None = None
        code: str | None = None
        provider = providers.source_provider(ref.kind)
        try:
            if provider is None:
                raise SourceError("fetch_failed", f"Sources of kind '{ref.kind}' cannot be read.")
            content = await provider.fetch(ctx, ref)
        except AppError as exc:                       # SourceError and friends: plain sentences
            reason, code = exc.message or _FAILED_FALLBACK, exc.code
        except Exception as exc:  # one bad source never fails the run
            log.warning("source_fetch_error", kind=ref.kind, error=type(exc).__name__)
            reason = _FAILED_FALLBACK
        await anyio.to_thread.run_sync(_store_result, ctx, ref.source_id or "", content, reason, code)
    return await anyio.to_thread.run_sync(_views, ctx, brand_id, providers, source_ids)
