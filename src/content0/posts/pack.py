"""The ready-to-post pack of an approved post: pure assembly from stored rows and files (no LLM, no
render, nothing persisted). (Slice P1-F fills this in.)"""

from __future__ import annotations

from content0.contracts.api import PostPack
from content0.contracts.base import Channel
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

_OWNER = "P1-F: posts/pack.py"


def build_pack(ctx: TenantContext, post_id: str) -> PostPack:
    """``Conflict("pack_not_available")`` unless the post is approved."""
    raise NotImplementedError(_OWNER)


def build_pack_zip(ctx: TenantContext, post_id: str, channel: Channel | None, *,
                   files: FileStore) -> tuple[str, bytes]:
    """(filename, zip bytes). Layout in api.md › Ready-to-post pack."""
    raise NotImplementedError(_OWNER)


def extract_hashtags(text: str) -> list[str]:
    """"#" + letters, digits, "_"; in order; repeats dropped case-insensitively."""
    raise NotImplementedError(_OWNER)
