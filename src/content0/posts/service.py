"""Create posts, edit captions and specs, select an option. (Slice P1-F fills this in.)"""

from __future__ import annotations

from content0.contracts.api import AssetSpecUpdate, PostCreate, PostDetail
from content0.contracts.base import Channel
from content0.contracts.preflight import SpecViolation
from content0.tenancy.context import TenantContext

_OWNER = "P1-F: posts/service.py"


def create_post(ctx: TenantContext, body: PostCreate) -> tuple[str, str]:
    """(post_id, job_id): the row with status ``draft``, then ``produce_post`` is submitted."""
    raise NotImplementedError(_OWNER)


def get_post(ctx: TenantContext, post_id: str) -> PostDetail:
    raise NotImplementedError(_OWNER)


def set_caption(ctx: TenantContext, post_id: str, channel: Channel, text: str) -> PostDetail:
    raise NotImplementedError(_OWNER)


def check_asset_spec(ctx: TenantContext, post_id: str, asset_id: str,
                     body: AssetSpecUpdate) -> list[SpecViolation]:
    """The brand rules the edited spec would break (no save, no render)."""
    raise NotImplementedError(_OWNER)


def set_asset_spec(ctx: TenantContext, post_id: str, asset_id: str, body: AssetSpecUpdate) -> str:
    """Schema-validates, saves, submits ``render_post``. Returns the job id."""
    raise NotImplementedError(_OWNER)


def select_asset(ctx: TenantContext, post_id: str, asset_id: str) -> PostDetail:
    raise NotImplementedError(_OWNER)
