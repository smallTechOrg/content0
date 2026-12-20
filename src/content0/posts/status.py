"""Status transitions and their role rules (api.md › Status rules). (Slice P1-F fills this in.)"""

from __future__ import annotations

from content0.contracts.api import PostDetail, StatusChange
from content0.contracts.base import PostStatus
from content0.db.models import Post
from content0.tenancy.context import TenantContext

_OWNER = "P1-F: posts/status.py"


def allowed_transitions(ctx: TenantContext, post: Post) -> list[PostStatus]:
    raise NotImplementedError(_OWNER)


def change_status(ctx: TenantContext, post_id: str, body: StatusChange) -> PostDetail:
    """``Conflict`` when the transition is not allowed."""
    raise NotImplementedError(_OWNER)
