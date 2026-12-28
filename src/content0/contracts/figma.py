"""Premade posts from Figma (A232, A234, A235; api.md › Figma). ``frontend/src/api/types.ts`` mirrors them."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from content0.contracts.api import FileRef
from content0.contracts.base import ApiModel, Channel, PostStatus, UtcDateTime

MAX_POSTS_PER_IMPORT = 30
MAX_FRAMES_PER_POST = 10

__all__ = [
    "FigmaConnection", "FigmaFileAdd", "FigmaFileRead", "FigmaFileView", "FigmaFrame", "FigmaFramePost", "FigmaImport",
    "FigmaImportResult", "FigmaImported", "FigmaPage", "FigmaPostImport", "FigmaPosts", "FigmaTokenUpdate",
]


class FigmaTokenUpdate(ApiModel):
    token: str = Field(min_length=10, max_length=400)


class FigmaConnection(ApiModel):
    state: Literal["connected", "not_connected", "unavailable"]
    source: Literal["tenant", "zer0", "deployment", "none"]     # where the token in use comes from
    account: str                                  # the Figma account's name when Figma told it, or ""
    token_hint: str                               # the pasted token's last 4 characters, or ""
    reason: str


class FigmaPage(ApiModel):
    id: str
    name: str


class FigmaFramePost(ApiModel):
    """The content0 post a frame was already added as."""

    id: str
    title: str
    status: PostStatus


class FigmaFrame(ApiModel):
    id: str
    name: str
    section: str | None = None
    width: int
    height: int
    post_like: bool                               # its size is one a social post has
    thumbnail: FileRef | None = None
    post: FigmaFramePost | None = None


class FigmaFileView(ApiModel):
    id: str
    brand_id: str
    name: str
    url: str
    page_id: str | None
    pages: list[FigmaPage]
    frames: list[FigmaFrame]
    read_at: UtcDateTime


class FigmaPosts(ApiModel):
    """The "From Figma" screen of one brand: the connection, and its files as last read."""

    connection: FigmaConnection
    files: list[FigmaFileView]


class FigmaFileAdd(ApiModel):
    brand_id: str = Field(max_length=40)
    url: str = Field(min_length=10, max_length=2000)


class FigmaFileRead(ApiModel):
    page_id: str | None = Field(default=None, max_length=64)    # another page of the file; default: the same one


class FigmaPostImport(ApiModel):
    node_ids: list[str] = Field(min_length=1, max_length=MAX_FRAMES_PER_POST)   # several frames: one carousel
    title: str = Field(default="", max_length=300)
    caption: str = Field(default="", max_length=10_000)
    channels: list[Channel] = Field(min_length=1, max_length=3)
    publish_at: UtcDateTime | None = None         # when it should go out once approved


class FigmaImport(ApiModel):
    file_id: str = Field(max_length=40)
    posts: list[FigmaPostImport] = Field(min_length=1, max_length=MAX_POSTS_PER_IMPORT)


class FigmaImported(ApiModel):
    node_ids: list[str]
    title: str
    post_id: str | None = None
    error: str | None = None                      # why this one was not added (the others still are)


class FigmaImportResult(ApiModel):
    results: list[FigmaImported]                  # in the order they were sent
