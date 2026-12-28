"""Learned brand notes (api.md › Brand memory; agent.md › Learning; A55)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from content0.contracts.base import ApiModel, UtcDateTime

MemoryKind = Literal["preference", "what_works"]
MemoryOrigin = Literal["learned", "edited"]

__all__ = ["MemoryEvidence", "MemoryNote", "MemoryNoteUpdate"]


class MemoryEvidence(ApiModel):
    summary: str                                        # "7 of 9 posts"
    count: int
    total: int
    post_ids: list[str]


class MemoryNote(ApiModel):
    id: str
    brand_id: str
    kind: MemoryKind
    text: str
    evidence: MemoryEvidence
    enabled: bool
    origin: MemoryOrigin                                # "edited" once a person changed the text
    created_at: UtcDateTime
    updated_at: UtcDateTime


class MemoryNoteUpdate(ApiModel):
    text: str | None = Field(default=None, min_length=3, max_length=500)
    enabled: bool | None = None
