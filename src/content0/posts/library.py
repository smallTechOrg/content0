"""List and filter posts. (Slice P1-F fills this in.)"""

from __future__ import annotations

from content0.contracts.api import PostFilters, PostList
from content0.tenancy.context import TenantContext


def list_posts(ctx: TenantContext, filters: PostFilters) -> PostList:
    """Newest first; ``q`` searches title, topic and captions."""
    raise NotImplementedError("P1-F: posts/library.py :: list_posts")
