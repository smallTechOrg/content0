"""The search index of property items (``property_item_chunk``; A69): chunked and termed exactly like
``knowledge_chunk`` (the chunking and the terms are imported from ``brands/knowledge.py``, not copied), and a
BM25 ranking over it. Also the item helpers shared by reading and history import: the content hash, the
topics, the stored text bound.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy import delete

from content0.brands.knowledge import BM25_B, BM25_K1, chunk_text, terms_of
from content0.db.models import PropertyItem, PropertyItemChunk

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

MAX_ITEM_CHARS = 200_000            # data.md › property_item.text
MAX_TOPICS = 5
TITLE_CHARS = 300


def content_hash(url: str | None, text: str) -> str:
    """sha256 of URL and text: a re-read or re-import of the same content changes nothing (data.md)."""
    return hashlib.sha256(f"{url or ''}\n{text}".encode()).hexdigest()


def topics_of(text: str, categories: Sequence[str] = ()) -> list[str]:
    """The item's topics: the feed's own categories when it has some, else the most frequent search terms of
    the text (ties: first seen first). At most five short strings."""
    found: dict[str, None] = {}
    for category in categories:
        cleaned = " ".join(category.split())[:60]
        if cleaned and cleaned.lower() not in {key.lower() for key in found}:
            found[cleaned] = None
    if found:
        return list(found)[:MAX_TOPICS]
    counts = Counter(terms_of(text))
    order = {term: index for index, term in reversed(list(enumerate(terms_of(text))))}
    ranked = sorted(counts, key=lambda term: (-counts[term], order[term]))
    return ranked[:MAX_TOPICS]


def replace_item_chunks(session: Session, item: PropertyItem) -> int:
    """Rebuild the chunks of an item from its text, inside the caller's session. Returns the count."""
    session.execute(delete(PropertyItemChunk).where(PropertyItemChunk.item_id == item.id))
    pieces = chunk_text(item.text or "")
    for ordinal, piece in enumerate(pieces):
        session.add(PropertyItemChunk(item_id=item.id, brand_id=item.brand_id, ordinal=ordinal, text=piece,
                                      terms=" ".join(terms_of(f"{item.title} {piece}"))))
    return len(pieces)


def bm25_rank(query: str, documents: Sequence[str]) -> list[tuple[float, int]]:
    """(score, index) of the documents (space-separated terms) that match ``query``, best first; query words
    match as prefixes, as in ``brands.knowledge.search``."""
    words = list(dict.fromkeys(terms_of(query)))
    if not words or not documents:
        return []
    counted = [Counter(terms.split()) for terms in documents]
    lengths = [sum(counts.values()) for counts in counted]
    average = (sum(lengths) / len(lengths)) or 1.0
    containing: Counter[str] = Counter()
    matches: list[dict[str, int]] = []
    for counts in counted:
        found: dict[str, int] = {}
        for word in words:
            hits = sum(count for term, count in counts.items() if term.startswith(word))
            if hits:
                found[word] = hits
                containing[word] += 1
        matches.append(found)
    total = len(counted)
    scored: list[tuple[float, int]] = []
    for index, found in enumerate(matches):
        if not found:
            continue
        score = 0.0
        for word, frequency in found.items():
            idf = math.log(1 + (total - containing[word] + 0.5) / (containing[word] + 0.5))
            norm = frequency + BM25_K1 * (1 - BM25_B + BM25_B * lengths[index] / average)
            score += idf * frequency * (BM25_K1 + 1) / norm
        scored.append((score, index))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored
