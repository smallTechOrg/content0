"""Create and ingest brand sources. (Slice P1-A fills this in.)"""

from __future__ import annotations

from dataclasses import dataclass

from content0.contracts.api import Source, SourceCreate
from content0.providers.registry import Providers
from content0.tenancy.context import TenantContext

_OWNER = "P1-A: brands/sources.py"


@dataclass(frozen=True)
class UploadedFile:
    name: str
    mime: str
    data: bytes


def add_source(ctx: TenantContext, brand_id: str, body: SourceCreate,
               upload: UploadedFile | None = None) -> Source:
    raise NotImplementedError(_OWNER)


async def ingest_pending(ctx: TenantContext, brand_id: str, providers: Providers,
                         source_ids: list[str] | None = None) -> list[Source]:
    """Fetch and parse every pending source; store text, chunks and harvest. Never raises for one bad
    source."""
    raise NotImplementedError(_OWNER)
