"""The idea backlog. Owner: slice P2-A (CRUD behind ``api/routes/ideas.py``).

``create_ideas`` is complete in P2-0: the agent's ideas (gap spotting and repurposing in P2-D, company
activity later) enter the backlog through it.
"""

from __future__ import annotations

from content0.contracts.calendar import IdeaDraft
from content0.db.models import Brand
from content0.db.models import Idea as IdeaRow
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.tenancy.context import TenantContext


def create_ideas(ctx: TenantContext, brand_id: str, drafts: list[IdeaDraft]) -> list[str]:
    """Add ideas of status ``new`` to the brand's backlog and return their ids, in order."""
    with tenant_session(ctx) as session:
        if session.get(Brand, brand_id) is None:
            raise NotFound("This brand does not exist.")
        rows = [IdeaRow(brand_id=brand_id, text=draft.text.strip(), link=draft.link, source=draft.source,
                        source_ref=draft.source_ref, reason=draft.reason.strip(), priority=draft.priority,
                        pinned=False, status="new", pillar=draft.pillar, format=draft.format,
                        created_by=ctx.actor.sub)
                for draft in drafts]
        session.add_all(rows)
        session.flush()
        return [row.id for row in rows]
