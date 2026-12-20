"""Chunking, terms and BM25 search over a brand's sources (A29). Ported from the old app/db.py.
(Slice P1-A fills this in.)"""

from __future__ import annotations

from pydantic import BaseModel

from content0.tenancy.context import TenantContext

_OWNER = "P1-A: brands/knowledge.py"


class KnowledgeHit(BaseModel):
    source_id: str
    title: str
    text: str
    score: float


def search(ctx: TenantContext, brand_id: str, query: str, k: int = 6) -> list[KnowledgeHit]:
    """BM25 over the brand's chunks; ``[]`` when nothing matches."""
    raise NotImplementedError(_OWNER)


def overview(ctx: TenantContext, brand_id: str, k: int = 3) -> list[KnowledgeHit]:
    """The first chunk of the newest sources."""
    raise NotImplementedError(_OWNER)
