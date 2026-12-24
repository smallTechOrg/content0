"""The idea backlog. Owner: slice P2-A (CRUD behind ``api/routes/ideas.py``).

``create_ideas`` is complete in P2-0: the agent's ideas (gap spotting and repurposing in P2-D, company
activity later) enter the backlog through it. A person's ideas come in through ``create_idea``: editors add
them; pinning, priority and status are the admin's (api.md › Ideas).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import case, func, select

from content0.calendar.common import brand_for_read, brand_for_write
from content0.contracts.calendar import Idea, IdeaCreate, IdeaDraft, IdeaSource, IdeaStatus, IdeaUpdate
from content0.db.models import Brand, Post
from content0.db.models import CalendarSlot as SlotRow
from content0.db.models import Idea as IdeaRow
from content0.db.session import tenant_session
from content0.errors import Conflict, Forbidden, NotFound
from content0.tenancy.context import TenantContext, has_role, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

ADMIN_FIELDS = ("pinned", "priority", "status")
CONTENT_FIELDS = ("text", "link", "pillar", "format")
_PRIORITY_RANK = case((IdeaRow.priority == "high", 0), (IdeaRow.priority == "normal", 1), else_=2)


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


# --- views ----------------------------------------------------------------------------------------------------

def _post_ids(session: Session, idea_ids: list[str]) -> dict[str, list[str]]:
    if not idea_ids:
        return {}
    found: dict[str, list[str]] = {}
    for idea_id, post_id in session.execute(select(Post.idea_id, Post.id).where(Post.idea_id.in_(idea_ids))
                                            .order_by(Post.created_at, Post.id)).all():
        found.setdefault(idea_id, []).append(post_id)
    return found


def idea_view(row: IdeaRow, post_ids: list[str]) -> Idea:
    return Idea(id=row.id, brand_id=row.brand_id, text=row.text, link=row.link, source=row.source,  # type: ignore[arg-type]
                source_ref=row.source_ref, reason=row.reason or "", priority=row.priority,  # type: ignore[arg-type]
                pinned=row.pinned, status=row.status, pillar=row.pillar, format=row.format,  # type: ignore[arg-type]
                post_ids=post_ids, created_by=row.created_by, created_at=row.created_at, updated_at=row.updated_at)


def _view(session: Session, row: IdeaRow) -> Idea:
    return idea_view(row, _post_ids(session, [row.id]).get(row.id, []))


def _idea_row(session: Session, idea_id: str) -> IdeaRow:
    row = session.get(IdeaRow, idea_id)
    if row is None:
        raise NotFound("This idea does not exist.")
    return row


# --- the backlog routes ---------------------------------------------------------------------------------------

def list_ideas(ctx: TenantContext, brand_id: str, *, status: IdeaStatus | None = None,
               source: IdeaSource | None = None, pinned: bool | None = None, q: str | None = None,
               limit: int = 20, offset: int = 0) -> tuple[list[Idea], int]:
    """Pinned first, then priority, then newest. ``dismissed`` ideas only when ``status`` asks for them."""
    with tenant_session(ctx) as session:
        brand_for_read(session, brand_id)
        filters = [IdeaRow.brand_id == brand_id]
        filters.append(IdeaRow.status == status if status else IdeaRow.status != "dismissed")
        if source:
            filters.append(IdeaRow.source == source)
        if pinned is not None:
            filters.append(IdeaRow.pinned.is_(pinned))
        words = (q or "").strip().lower()
        if words:
            filters.append(func.lower(IdeaRow.text).contains(words, autoescape=True))
        total = session.scalar(select(func.count(IdeaRow.id)).where(*filters)) or 0
        rows = session.scalars(select(IdeaRow).where(*filters)
                               .order_by(IdeaRow.pinned.desc(), _PRIORITY_RANK, IdeaRow.created_at.desc(),
                                         IdeaRow.id.desc())
                               .limit(limit).offset(offset)).all()
        posts = _post_ids(session, [row.id for row in rows])
        return [idea_view(row, posts.get(row.id, [])) for row in rows], total


def _clean(value: str | None) -> str | None:
    return (value or "").strip() or None


def create_idea(ctx: TenantContext, body: IdeaCreate) -> Idea:
    """A person's idea (source ``person``, status ``new``). Pinning or a priority other than ``normal`` needs
    the admin role."""
    require_role(ctx, "editor")
    if (body.pinned or body.priority != "normal") and not has_role(ctx, "admin"):
        raise Forbidden("Only an admin pins an idea or sets its priority.")
    with tenant_session(ctx) as session:
        brand_for_write(session, body.brand_id)
        row = IdeaRow(brand_id=body.brand_id, text=body.text.strip(), link=_clean(body.link), source="person",
                      source_ref=None, reason="", priority=body.priority, pinned=body.pinned, status="new",
                      pillar=_clean(body.pillar), format=body.format, created_by=ctx.actor.sub)
        session.add(row)
        session.flush()
        return _view(session, row)


def get_idea(ctx: TenantContext, idea_id: str) -> Idea:
    with tenant_session(ctx) as session:
        return _view(session, _idea_row(session, idea_id))


def update_idea(ctx: TenantContext, idea_id: str, body: IdeaUpdate) -> Idea:
    """Changing ``pinned``, ``priority`` or ``status`` needs an admin; an editor edits the content (text,
    link, pillar, format) only of ideas they created."""
    require_role(ctx, "editor")
    given = body.model_fields_set
    admin = has_role(ctx, "admin")
    with tenant_session(ctx) as session:
        row = _idea_row(session, idea_id)
        brand_for_write(session, row.brand_id)
        changes = {field: getattr(body, field) for field in given if getattr(body, field) is not None
                   or field in ("link", "pillar", "format")}
        if not admin:
            if any(field in changes and changes[field] != getattr(row, field) for field in ADMIN_FIELDS):
                raise Forbidden("Only an admin pins an idea or changes its priority or status.")
            if any(field in changes for field in CONTENT_FIELDS) and row.created_by != ctx.actor.sub:
                raise Forbidden("An editor edits only the ideas they added.")
        if "text" in changes:
            row.text = changes["text"].strip()
        for field in ("link", "pillar"):
            if field in changes:
                setattr(row, field, _clean(changes[field]))
        if "format" in changes:
            row.format = changes["format"]
        for field in ADMIN_FIELDS:
            if field in changes:
                setattr(row, field, changes[field])
        session.flush()
        return _view(session, row)


def delete_idea(ctx: TenantContext, idea_id: str) -> None:
    """An editor deletes their own ideas, an admin any. A ``used`` idea cannot be deleted (dismiss it)."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = _idea_row(session, idea_id)
        brand_for_write(session, row.brand_id)
        if not has_role(ctx, "admin") and row.created_by != ctx.actor.sub:
            raise Forbidden("An editor deletes only the ideas they added.")
        if row.status == "used":
            raise Conflict(message="A post was made from this idea, so it stays in the backlog.",
                           hint="Dismiss it instead.")
        for slot in session.scalars(select(SlotRow).where(SlotRow.idea_id == row.id)).all():
            slot.idea_id = None                     # the slot keeps its topic, not the reference
        session.delete(row)
