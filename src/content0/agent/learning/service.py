"""Brand memory: list, edit, switch, delete, learn now (api.md › Brand memory), and the ``save`` step of
``learn_notes``. Slice P2-E.

What a person did to a note always wins over learning (A55, A101): an ``edited`` note is never rewritten and a
switched-off note is never switched on again or restated in other words; a note learned again only gains
evidence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import ValidationError
from sqlalchemy import case, func, select

from content0.agent.learning.distil import LearnedNote, note_key, similar
from content0.contracts.memory import MemoryEvidence, MemoryKind, MemoryNote, MemoryNoteUpdate
from content0.db.models import Brand, BrandMemory, Job, Post
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import Conflict, NotFound
from content0.jobs import runner
from content0.llm.client import LLMNotConfigured
from content0.tenancy.context import TenantContext, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

MAX_LISTED = 200                 # notes returned by the list (a brand keeps far fewer)
MAX_STORED = 60                  # learned notes a brand keeps; a run adds none beyond it
MAX_NEW_PER_RUN = 10
MIN_EVIDENCE = 2                 # posts a new note needs (A101)
MAX_EVIDENCE_IDS = 50
ACTIVE = ("queued", "running")
RUNNING = "Learning is already running for this brand."
NOTHING_APPROVED = "This brand has no approved post to learn from yet."
NO_NOTE = "This note does not exist."
NO_BRAND = "This brand does not exist."


# --- views ----------------------------------------------------------------------------------------------------

def evidence_of(row: BrandMemory) -> MemoryEvidence:
    data = row.evidence if isinstance(row.evidence, dict) else {}
    try:
        return MemoryEvidence.model_validate(data)
    except ValidationError:
        count, total = _number(data.get("count")), _number(data.get("total"))
        return MemoryEvidence(summary=summary(count, total), count=count, total=total, post_ids=[])


def _number(value: object) -> int:
    try:
        return max(0, int(value))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0


def summary(count: int, total: int) -> str:
    return f"{count} of {total} post{'s' if total != 1 else ''}"


def note_view(row: BrandMemory) -> MemoryNote:
    return MemoryNote(id=row.id, brand_id=row.brand_id, kind=row.kind,  # type: ignore[arg-type]
                      text=row.text, evidence=evidence_of(row), enabled=bool(row.enabled),
                      origin=row.origin if row.origin in ("learned", "edited") else "learned",  # type: ignore[arg-type]
                      created_at=row.created_at, updated_at=row.updated_at)


# --- the routes ---------------------------------------------------------------------------------------------------

def _brand(session: Session, brand_id: str, *, write: bool) -> Brand:
    brand = session.get(Brand, brand_id)
    if brand is None or (write and brand.archived_at is not None):
        raise NotFound(NO_BRAND)
    return brand


def _note(session: Session, brand_id: str, note_id: str) -> BrandMemory:
    _brand(session, brand_id, write=True)
    row = session.get(BrandMemory, note_id)
    if row is None or row.brand_id != brand_id:
        raise NotFound(NO_NOTE)
    return row


def list_notes(ctx: TenantContext, brand_id: str, kind: MemoryKind | None = None,
               enabled: bool | None = None) -> tuple[list[MemoryNote], int]:
    """The brand's notes, enabled first, newest first (archived brands too: their notes can still be read)."""
    with tenant_session(ctx) as session:
        _brand(session, brand_id, write=False)
        query = select(BrandMemory).where(BrandMemory.brand_id == brand_id)
        if kind is not None:
            query = query.where(BrandMemory.kind == kind)
        if enabled is not None:
            query = query.where(BrandMemory.enabled.is_(enabled))
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = session.scalars(query.order_by(case((BrandMemory.enabled.is_(True), 0), else_=1),
                                              BrandMemory.created_at.desc(), BrandMemory.id.desc())
                               .limit(MAX_LISTED)).all()
        return [note_view(row) for row in rows], int(total)


def update_note(ctx: TenantContext, brand_id: str, note_id: str, body: MemoryNoteUpdate) -> MemoryNote:
    """A new text makes the note ``edited`` (learning never rewrites it again); ``enabled`` switches it."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        row = _note(session, brand_id, note_id)
        if body.text is not None:
            text = " ".join(body.text.split())
            if text != row.text:
                row.text = text
                row.origin = "edited"
                row.edited_by = ctx.actor.sub
        if body.enabled is not None:
            row.enabled = body.enabled
        session.flush()
        session.refresh(row)
        return note_view(row)


def delete_note(ctx: TenantContext, brand_id: str, note_id: str) -> None:
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        session.delete(_note(session, brand_id, note_id))


def _require_llm() -> None:
    if not get_deps().settings.llm_configured:
        raise LLMNotConfigured()


def start_learning(ctx: TenantContext, brand_id: str) -> str:
    """Submit ``learn_notes`` for the brand and return the job id (route "learn now" and the weekly tick).

    The route needs an admin; the weekly tick runs as ``system`` with the editor role, so this asks for editor.
    409 ``conflict`` while a run is in progress or with no approved post; 409 ``llm_not_configured``."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        brand = _brand(session, brand_id, write=True)
        running = session.scalar(select(Job.id).where(
            Job.kind == "learn_notes", Job.subject_type == "brand", Job.subject_id == brand.id,
            Job.status.in_(ACTIVE)).limit(1))
        if running:
            raise Conflict("conflict", RUNNING)
        approved = session.scalar(select(Post.id).where(Post.brand_id == brand.id,
                                                        Post.status.in_(("approved", "scheduled", "published")))
                                  .limit(1))
        if approved is None:
            raise Conflict("conflict", NOTHING_APPROVED)
        _require_llm()
        job_id = runner.enqueue(session, ctx, "learn_notes", {"brand_id": brand.id}, subject=("brand", brand.id))
    runner.dispatch(job_id)
    return job_id


# --- the save step of learn_notes -----------------------------------------------------------------------------------

def existing_notes(ctx: TenantContext, brand_id: str) -> list[tuple[str, str]]:
    """(id, text) of the brand's ``preference`` notes, newest first: shown to the model so it does not write
    them again (switched-off and edited ones too, so they are not restated in other words)."""
    with tenant_session(ctx) as session:
        rows = session.execute(select(BrandMemory.id, BrandMemory.text).where(
            BrandMemory.brand_id == brand_id, BrandMemory.kind == "preference")
            .order_by(BrandMemory.created_at.desc(), BrandMemory.id).limit(MAX_STORED)).all()
    return [(row.id, row.text) for row in rows]


def _match(rows: list[BrandMemory], note: LearnedNote) -> BrandMemory | None:
    by_id = next((row for row in rows if note.same_as and row.id == note.same_as), None)
    if by_id is not None:
        return by_id
    key = note_key(note.text)
    return (next((row for row in rows if note_key(row.text) == key), None)
            or next((row for row in rows if similar(row.text, note.text)), None))


def save_learned(ctx: TenantContext, brand_id: str, notes: list[LearnedNote], *, total: int,
                 job_id: str | None) -> tuple[list[str], int]:
    """Store what one run learned. Returns (ids of the notes created or given more evidence, notes left as the
    person set them). ``total``: approved posts the run looked at."""
    written: list[str] = []
    kept = 0
    with tenant_session(ctx) as session:
        _brand(session, brand_id, write=False)
        rows = list(session.scalars(select(BrandMemory).where(BrandMemory.brand_id == brand_id,
                                                              BrandMemory.kind == "preference")))
        stored = sum(1 for row in rows if row.origin == "learned")
        fresh: list[LearnedNote] = []
        for note in notes:
            row = _match(rows, note)
            if row is None:
                fresh.append(note)
                continue
            if row.origin != "learned" or not row.enabled:
                kept += 1                    # a person edited or switched it off: it stays as they left it
                continue
            if row.id in written:
                continue
            old = evidence_of(row)
            added = [post_id for post_id in dict.fromkeys(note.post_ids) if post_id not in old.post_ids]
            run_total = old.total + total
            count = min(old.count + len(added), run_total)
            row.evidence = MemoryEvidence(summary=summary(count, run_total), count=count, total=run_total,
                                          post_ids=[*old.post_ids, *added][-MAX_EVIDENCE_IDS:]).model_dump()
            row.job_id = job_id
            written.append(row.id)
        fresh = [note for note in fresh if len(set(note.post_ids)) >= MIN_EVIDENCE]
        fresh.sort(key=lambda note: -len(set(note.post_ids)))
        room = max(0, min(MAX_NEW_PER_RUN, MAX_STORED - stored))
        for note in fresh[:room]:
            post_ids = list(dict.fromkeys(note.post_ids))
            count = min(len(post_ids), total)
            row = BrandMemory(brand_id=brand_id, kind="preference", text=note.text, enabled=True, origin="learned",
                              job_id=job_id,
                              evidence=MemoryEvidence(summary=summary(count, total), count=count, total=total,
                                                      post_ids=post_ids[:MAX_EVIDENCE_IDS]).model_dump())
            session.add(row)
            session.flush()
            rows.append(row)
            written.append(row.id)
    return written, kept
