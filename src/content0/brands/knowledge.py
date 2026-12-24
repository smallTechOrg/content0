"""Chunking, terms and BM25 search over a brand's sources (A29). Ported from the old app/db.py."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING

from pydantic import BaseModel
from sqlalchemy import delete, select

from content0.db.models import BrandSource, KnowledgeChunk
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

CHUNK_SIZE = 900
CHUNK_OVERLAP = 150
BM25_K1 = 1.5
BM25_B = 0.75
MAX_K = 50

STOP_WORDS = frozenset("""a an and are as at be by for from has have how i in is it its of on or our that the this to
was we what when where which who will with you your about into can do does just more most not so than
then they them their there these those us very via""".split())
_WORD = re.compile(r"[a-z0-9]{3,}")


class KnowledgeHit(BaseModel):
    source_id: str
    title: str
    text: str
    score: float


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Paragraph-aware chunks of about ``size`` characters; a longer paragraph is cut with ``overlap``."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > size:                 # a very long paragraph: hard split
            head, paragraph = paragraph[:size], paragraph[size - overlap:]
            if current:
                chunks.append(current)
                current = ""
            chunks.append(head)
        if len(current) + len(paragraph) + 2 <= size:
            current = f"{current}\n\n{paragraph}" if current else paragraph
        else:
            if current:
                chunks.append(current)
            current = paragraph
    if current:
        chunks.append(current)
    return chunks


def terms_of(text: str) -> list[str]:
    """Normalised search terms: lower case, three characters or more, stop words removed."""
    return [word for word in _WORD.findall(text.lower()) if word not in STOP_WORDS]


def replace_chunks(session: Session, source: BrandSource) -> int:
    """Rebuild the chunks of a source from its text, inside the caller's session. Returns the count."""
    session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == source.id))
    pieces = chunk_text(source.text or "")
    for ordinal, piece in enumerate(pieces):
        session.add(KnowledgeChunk(brand_id=source.brand_id, source_id=source.id, ordinal=ordinal,
                                   title=source.title[:300], text=piece,
                                   terms=" ".join(terms_of(f"{source.title} {piece}"))))
    return len(pieces)


def search(ctx: TenantContext, brand_id: str, query: str, k: int = 6) -> list[KnowledgeHit]:
    """BM25 over the brand's chunks; ``[]`` when nothing matches. Query words match as prefixes."""
    words = list(dict.fromkeys(terms_of(query)))
    k = max(1, min(MAX_K, k))
    if not words:
        return []
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(KnowledgeChunk.source_id, KnowledgeChunk.title, KnowledgeChunk.text, KnowledgeChunk.terms,
                   KnowledgeChunk.ordinal)
            .join(BrandSource, KnowledgeChunk.source_id == BrandSource.id)
            .where(KnowledgeChunk.brand_id == brand_id, BrandSource.status == "ready")
            .order_by(KnowledgeChunk.source_id, KnowledgeChunk.ordinal)
        ).all()
    if not rows:
        return []
    documents = [Counter(row.terms.split()) for row in rows]
    lengths = [sum(counts.values()) for counts in documents]
    average = (sum(lengths) / len(lengths)) or 1.0
    matches: list[dict[str, int]] = []               # per document: query word -> occurrences (prefix match)
    containing: Counter[str] = Counter()
    for counts in documents:
        found: dict[str, int] = {}
        for word in words:
            hits = sum(count for term, count in counts.items() if term.startswith(word))
            if hits:
                found[word] = hits
                containing[word] += 1
        matches.append(found)
    total = len(documents)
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
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [KnowledgeHit(source_id=rows[index].source_id, title=rows[index].title, text=rows[index].text,
                         score=round(score, 4))
            for score, index in scored[:k]]


def overview(ctx: TenantContext, brand_id: str, k: int = 3) -> list[KnowledgeHit]:
    """The first chunk of the newest sources."""
    with tenant_session(ctx) as session:
        rows = session.execute(
            select(KnowledgeChunk.source_id, KnowledgeChunk.title, KnowledgeChunk.text)
            .join(BrandSource, KnowledgeChunk.source_id == BrandSource.id)
            .where(KnowledgeChunk.brand_id == brand_id, KnowledgeChunk.ordinal == 0,
                   BrandSource.status == "ready")
            .order_by(BrandSource.created_at.desc(), BrandSource.id.desc())
            .limit(max(1, min(MAX_K, k)))
        ).all()
    return [KnowledgeHit(source_id=row.source_id, title=row.title, text=row.text, score=0.0) for row in rows]
