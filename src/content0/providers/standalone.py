"""Standalone context sources: paste, upload, URL, website. Always present."""

from __future__ import annotations

import hashlib

import anyio

from content0.brands import textio
from content0.brands.website import crawl_website
from content0.clock import utc_now
from content0.config import Settings
from content0.errors import AppError
from content0.providers.base import ConnectionState, SourceContent, SourceError, SourceRef
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

_NAME_OF_MIME = {"application/pdf": "upload.pdf", "text/markdown": "upload.md", "text/plain": "upload.txt"}


def _content(title: str, text: str) -> SourceContent:
    text = text[: textio.MAX_TEXT_CHARS]
    return SourceContent(title=title, text=text, content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                         fetched_at=utc_now())


class StandaloneSources:
    """``ContextSourceProvider`` for the kinds that need no connection."""

    kinds: frozenset[str] = frozenset({"paste", "upload", "url", "website"})

    def __init__(self, settings: Settings, files: FileStore) -> None:
        self.settings = settings
        self.files = files

    def state(self, ctx: TenantContext) -> ConnectionState:
        return ConnectionState(state="connected", reason="Paste, upload and links need no connection.")

    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent:
        """Fetch and parse one source to text (and a harvest for websites). Raises ``SourceError``."""
        if source.kind == "paste":
            text = (source.text or "").strip()
            if not text:
                raise SourceError("fetch_failed", "The pasted text is empty.")
            return _content(source.title, text)
        if source.kind == "upload":
            return await self._upload(ctx, source)
        if source.kind in ("url", "website"):
            if not source.locator:
                raise SourceError("fetch_failed", "This source has no web address.")
            if source.kind == "website":
                found = await crawl_website(source.locator,
                                            max_pages=source.max_pages or self.settings.fetch_max_pages)
                return found.model_copy(update={"title": source.title or found.title})
            final_url, body, content_type = await textio.safe_fetch(source.locator)
            title, text = textio.body_to_text(final_url, body, content_type)
            return _content(source.title or title or final_url, text)
        raise SourceError("fetch_failed", f"Sources of kind '{source.kind}' are not read here.")

    async def _upload(self, ctx: TenantContext, source: SourceRef) -> SourceContent:
        if not source.file_id:
            raise SourceError("fetch_failed", "The uploaded file is missing.")

        def read() -> tuple[str, bytes]:
            stored = self.files.info(ctx, source.file_id or "")
            return _NAME_OF_MIME.get(stored.mime, "upload.bin"), self.files.read(ctx, source.file_id or "")

        try:
            name, data = await anyio.to_thread.run_sync(read)
            text = await anyio.to_thread.run_sync(textio.file_to_text, name, data)
        except ValueError as exc:
            raise SourceError("fetch_failed", str(exc)) from exc
        except SourceError:
            raise
        except AppError as exc:
            raise SourceError(exc.code, exc.message, hint=exc.hint, status=exc.status) from exc
        return _content(source.title, text)
