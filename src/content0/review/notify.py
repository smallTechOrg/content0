"""In-app notifications (A48, A71). Owner: slice P2-C; every slice that has news for a person calls ``notify``.

The placeholder records nothing; P2-C fills in the body and keeps the signature.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from content0.contracts.review import NotificationKind
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def notify(session: Session, ctx: TenantContext, *, kind: NotificationKind, subject_type: str, subject_id: str,
           title: str, body: str = "", recipients: list[str] | None = None) -> int:
    """Add ``notification`` rows in the caller's ``tenant_session`` (committed with the caller's change) and
    return how many. ``recipients`` = actor subs; None = the default recipients of ``kind`` (A71). The actor
    (``ctx.actor``) is never notified of their own action."""
    return 0
