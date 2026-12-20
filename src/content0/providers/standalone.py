"""Standalone context sources: paste, upload, URL, website. Always present. (Slice P1-A fills this in.)"""

from __future__ import annotations

from content0.config import Settings
from content0.providers.base import ConnectionState, SourceContent, SourceRef
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext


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
        raise NotImplementedError("P1-A: providers/standalone.py :: StandaloneSources.fetch")
