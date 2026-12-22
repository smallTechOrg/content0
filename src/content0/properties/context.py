"""What production reads from properties (architecture.md › Internal interfaces › Phase 2).

``already_said`` searches ``property_item_chunk`` (BM25, the terms of ``brands/knowledge.py``); ``item_facts``
gives the passages of one item, the only fact source of a post made from it (A69). Called from
``agent/steps/context.py`` in a worker thread (sync, ``tenant_session`` inside): another tenant's rows are never
visible, so neither function can return them.
"""

from __future__ import annotations

from sqlalchemy import or_, select

from content0.brands.knowledge import chunk_text, terms_of
from content0.contracts.properties import AlreadySaid, ItemFact
from content0.db.models import Property, PropertyItem, PropertyItemChunk
from content0.db.session import tenant_session
from content0.properties.index import bm25_rank
from content0.tenancy.context import TenantContext

ALREADY_SAID_HITS = 3
MAX_ITEM_FACTS = 20                 # about 18,000 characters: the opening of a long item (A95)
MAX_QUERY_WORDS = 20                # the first distinct search terms of the query are matched
MAX_CANDIDATE_CHUNKS = 2_000        # chunks ranked per call: only those holding a query word, newest items first


def already_said(ctx: TenantContext, brand_id: str, query: str, k: int = ALREADY_SAID_HITS) -> list[AlreadySaid]:
    """Passages of the brand's own published content (property items) on the subject of ``query``, best
    first, at most one per item. Production adds them as facts ``[S1..]`` and lists them on the plan as
    ``already_said`` (A69)."""
    k = max(1, min(10, k))
    words = list(dict.fromkeys(terms_of(query)))[:MAX_QUERY_WORDS]
    if not words:
        return []
    # SQL pre-filter: only chunks holding a term that starts with a query word (terms are space-separated
    # [a-z0-9]{3,}, so no LIKE wildcard can appear in a word), and a bounded number of them; BM25 ranks those.
    holds_a_word = or_(*(condition for word in words for condition in (
        PropertyItemChunk.terms.like(f"{word}%"), PropertyItemChunk.terms.like(f"% {word}%"))))
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(PropertyItemChunk.item_id, PropertyItemChunk.text, PropertyItemChunk.terms,
                   PropertyItem.title, PropertyItem.url, PropertyItem.published_at, Property.name)
            .join(PropertyItem, PropertyItem.id == PropertyItemChunk.item_id)
            .join(Property, Property.id == PropertyItem.property_id)
            .where(PropertyItemChunk.brand_id == brand_id, holds_a_word)
            .order_by(PropertyItem.created_at.desc(), PropertyItemChunk.item_id, PropertyItemChunk.ordinal)
            .limit(MAX_CANDIDATE_CHUNKS)
        ).all()
    if not rows:
        return []
    found: list[AlreadySaid] = []
    seen: set[str] = set()
    for score, index in bm25_rank(query, [row.terms for row in rows]):
        row = rows[index]
        if row.item_id in seen:
            continue
        seen.add(row.item_id)
        found.append(AlreadySaid(item_id=row.item_id, property_name=row.name, title=row.title, url=row.url,
                                 published_at=row.published_at, passage=row.text, score=round(score, 4)))
        if len(found) >= k:
            break
    return found


def item_facts(ctx: TenantContext, item_id: str) -> list[ItemFact]:
    """The passages of one property item, in order (at most ``MAX_ITEM_FACTS``): the only fact source of a
    post made from it (A69). ``[]`` for an item that does not exist (or belongs to another tenant) or has no
    readable text."""
    with tenant_session(ctx) as session:
        item = session.get(PropertyItem, item_id)
        if item is None:
            return []
        title, url, text = item.title, item.url, item.text or ""
        pieces = list(session.scalars(
            select(PropertyItemChunk.text).where(PropertyItemChunk.item_id == item_id)
            .order_by(PropertyItemChunk.ordinal).limit(MAX_ITEM_FACTS)))
    if not pieces:
        pieces = chunk_text(text)[:MAX_ITEM_FACTS]
    return [ItemFact(item_id=item_id, title=title, url=url, text=piece) for piece in pieces if piece.strip()]
