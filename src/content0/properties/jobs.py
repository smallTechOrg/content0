"""Job handlers of ``property_refresh``, ``repurpose_item`` and ``gap_ideas`` (slice P2-D; api.md › Phase 2 jobs).

Every database call runs in a worker thread (``anyio.to_thread``), like the other jobs, so the event loop that
fetches pages and calls the model is never blocked by a query.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import anyio
from pydantic import ValidationError
from sqlalchemy import delete, func, select

from content0 import clock
from content0.calendar.ideas import create_ideas
from content0.contracts.brand import BrandProfile
from content0.contracts.jobs import StepDef
from content0.db.models import Brand, BrandVersion, Post, Property, PropertyItem
from content0.db.models import RepurposeCandidate as CandidateRow
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.properties import gaps as gap_ideas
from content0.properties import reading, repurpose
from content0.properties.context import already_said
from content0.properties.coverage import brand_pillars, compute_coverage
from content0.properties.index import MAX_ITEM_CHARS, content_hash, replace_item_chunks, topics_of
from content0.providers.base import SourceError
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

REFRESH_STEPS = [
    StepDef(key="fetch", label="Reading the site", hint="The feed, the sitemap or the pages you gave."),
    StepDef(key="extract", label="Finding the items", hint="Title, date, link and text of each item."),
    StepDef(key="index", label="Indexing", hint="So plans can cite what was already said."),
]
REPURPOSE_STEPS = [
    StepDef(key="read", label="Reading the item", hint="Cut into windows of 20,000 characters."),
    StepDef(key="atomise", label="Finding post ideas", hint="Points that each carry one post."),
    StepDef(key="verify", label="Checking quotes", hint="Every passage must occur word for word in the item."),
]
GAP_STEPS = [
    StepDef(key="coverage", label="Counting coverage", hint="Posts per pillar, channel and format."),
    StepDef(key="gaps", label="Suggesting ideas", hint="At most five ideas for the largest gaps."),
]
UNEXPECTED_READ = "The read failed unexpectedly. Try again later."


def _now() -> dt.datetime:
    return clock.utc_now()


def _profile(ctx: TenantContext, brand_id: str) -> tuple[BrandProfile | None, str]:
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        if brand is None:
            raise NotFound("This brand does not exist.")
        version = session.get(BrandVersion, brand.current_version_id) if brand.current_version_id else None
        try:
            profile = BrandProfile.model_validate(version.profile) if version is not None else None
        except ValidationError:
            profile = None
        return profile, brand.name


# --- property_refresh ----------------------------------------------------------------------------------------

def _record_failure(ctx: TenantContext, property_id: str, message: str) -> None:
    """The read failed: earlier items stay; the property shows why and when it was last read well."""
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
        if prop is not None:
            prop.status = "failed"
            prop.error = message[:1000]
            prop.last_read_at = _now()


def _prune(session: Session, property_id: str) -> int:
    """Keep the newest ``MAX_ITEMS`` items of a site; the oldest without posts go first (A92)."""
    from content0.properties.service import _delete_items

    rows = session.execute(
        select(PropertyItem.id, PropertyItem.published_at, PropertyItem.created_at)
        .where(PropertyItem.property_id == property_id)).all()
    extra = len(rows) - reading.MAX_ITEMS
    if extra <= 0:
        return 0
    with_posts = set(session.scalars(
        select(Post.property_item_id).where(Post.property_item_id.in_([row.id for row in rows]))))
    oldest = sorted((row for row in rows if row.id not in with_posts),
                    key=lambda row: (row.published_at or row.created_at, row.created_at))
    doomed = [row.id for row in oldest[:extra]]
    _delete_items(session, doomed)
    return len(doomed)


async def handle_property_refresh(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"property_id": str, "urls": [str] | null}`` -> ``{"property_id", "added", "updated",
    "unchanged"}``."""
    property_id = input.get("property_id")
    urls = input.get("urls")
    if not isinstance(property_id, str) or not property_id:
        raise ValidationFailed("The job has no property to read.")
    if urls is not None and not (isinstance(urls, list) and all(isinstance(url, str) for url in urls)):
        raise ValidationFailed("The pages to read are not a list of addresses.")
    report.declare(REFRESH_STEPS)
    kind, url, feed_url, brand_id, known = await anyio.to_thread.run_sync(_begin_refresh, ctx, property_id)

    report.start("fetch")
    try:
        outcome = await (reading.read_links(urls) if urls else reading.read_property(kind, url, feed_url, known))
    except SourceError as exc:
        await anyio.to_thread.run_sync(_record_failure, ctx, property_id, exc.message)
        raise
    except Exception:
        await anyio.to_thread.run_sync(_record_failure, ctx, property_id, UNEXPECTED_READ)
        raise
    detail = f"{len(outcome.entries)} read from the {outcome.source}"
    if outcome.skipped:
        detail += f"; {outcome.skipped} could not be read"
    report.done("fetch", detail)

    report.start("extract")
    entries: dict[str, reading.Entry] = {}
    for entry in outcome.entries[: reading.MAX_ITEMS]:
        text = entry.text[:MAX_ITEM_CHARS]
        entry.text = text
        key = entry.url or content_hash(None, text)
        entries.setdefault(key, entry)
    report.done("extract", f"{len(entries)} items")

    report.start("index")
    added, updated, unchanged, pruned, total = await anyio.to_thread.run_sync(
        _store_entries, ctx, property_id, brand_id, list(entries.values()), len(outcome.unchanged_urls))
    index_detail = f"{added} new, {updated} changed, {unchanged} unchanged; {total} items"
    if pruned:
        index_detail += f" ({pruned} oldest removed)"
    report.done("index", index_detail)
    return {"property_id": property_id, "added": added, "updated": updated, "unchanged": unchanged}


def _begin_refresh(ctx: TenantContext, property_id: str) -> tuple[str, str, str | None, str, dict]:
    """The property to read and the pages already known; the property shows it is being read."""
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
        if prop is None:
            raise NotFound("This property does not exist.")
        if prop.kind not in ("website", "blog"):
            raise Conflict("conflict", "Social accounts are not read. Import their history instead.")
        known = {row.url: row.updated_at for row in session.execute(
            select(PropertyItem.url, PropertyItem.updated_at)
            .where(PropertyItem.property_id == property_id, PropertyItem.url.is_not(None))).all()}
        prop.status = "reading"
        prop.last_read_at = _now()
        return prop.kind, prop.url, prop.feed_url, prop.brand_id, known


def _store_entries(ctx: TenantContext, property_id: str, brand_id: str, entries: list[reading.Entry],
                   unchanged: int) -> tuple[int, int, int, int, int]:
    """Add or update the items read, prune, mark the property ready: ``(added, updated, unchanged, pruned,
    total)``."""
    added = updated = 0
    with tenant_session(ctx) as session:
        prop = session.get(Property, property_id)
        if prop is None:
            raise NotFound("This property does not exist.")
        pillars = {pillar.name.strip().lower(): pillar.name.strip() for pillar in brand_pillars(session, brand_id)}
        existing = {row.url: row for row in session.scalars(
            select(PropertyItem).where(PropertyItem.property_id == property_id, PropertyItem.url.is_not(None)))}
        hashes = set(session.scalars(select(PropertyItem.content_hash)
                                     .where(PropertyItem.property_id == property_id)))
        for entry in entries:
            digest = content_hash(entry.url, entry.text)
            pillar = next((pillars[c.strip().lower()] for c in entry.categories if c.strip().lower() in pillars),
                          None)
            row = existing.get(entry.url) if entry.url else None
            if row is not None:
                if row.content_hash == digest:
                    unchanged += 1
                    continue
                row.title = entry.title[:300]
                row.text = entry.text
                row.content_hash = digest
                row.published_at = entry.published_at or row.published_at
                row.topics = topics_of(entry.text, entry.categories)
                row.pillar = pillar or row.pillar
                session.flush()
                replace_item_chunks(session, row)
                updated += 1
                continue
            if digest in hashes:
                unchanged += 1
                continue
            item = PropertyItem(property_id=property_id, brand_id=brand_id, url=entry.url, title=entry.title[:300],
                                published_at=entry.published_at, origin=entry.origin, text=entry.text,
                                content_hash=digest, topics=topics_of(entry.text, entry.categories), pillar=pillar,
                                format=None)
            session.add(item)
            session.flush()
            replace_item_chunks(session, item)
            hashes.add(digest)
            added += 1
        pruned = _prune(session, property_id)
        now = _now()
        prop.status = "ready"
        prop.error = None
        prop.last_read_at = now
        prop.last_good_read_at = now
        total = session.scalar(select(func.count()).select_from(PropertyItem)
                               .where(PropertyItem.property_id == property_id)) or 0
    return added, updated, unchanged, pruned, total


# --- repurpose_item ------------------------------------------------------------------------------------------

async def handle_repurpose_item(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"item_id": str, "notes": str | null, "allow_video": bool}`` -> ``{"item_id", "candidate_ids"}``.

    When the model fails for every window the job fails and nothing about the item changes, so it can be
    repurposed again; earlier candidates are replaced only by a run that kept at least one."""
    item_id = input.get("item_id")
    notes = input.get("notes")
    allow_video = bool(input.get("allow_video", False))
    if not isinstance(item_id, str) or not item_id:
        raise ValidationFailed("The job has no item to repurpose.")
    if notes is not None and not isinstance(notes, str):
        raise ValidationFailed("The creative direction is not text.")
    report.declare(REPURPOSE_STEPS)

    report.start("read")
    title, url, text, brand_id = await anyio.to_thread.run_sync(_load_item, ctx, item_id)
    if not text.strip():
        raise Conflict("conflict", "This item has no text to repurpose.")
    profile, brand_name = await anyio.to_thread.run_sync(_profile, ctx, brand_id)
    windows = repurpose.windows_of(text)
    report.done("read", f"{len(text):,} characters in {len(windows)} window{'s' if len(windows) != 1 else ''}")

    report.start("atomise")
    deps = get_deps()
    run = await repurpose.atomise(deps.llm, tenant=ctx.tenant, job_id=report.job_id, usage=report.usage,
                                  brand=repurpose.brand_block(profile, brand_name), title=title, url=url, text=text,
                                  notes=notes, allow_video=allow_video, parallel=deps.settings.llm_parallel)
    if run.failed and not run.raw:
        raise run.failed[0][1]
    detail = f"{len(run.raw)} found in {run.calls} call{'s' if run.calls != 1 else ''}"
    if run.failed:
        detail += f"; {len(run.failed)} window{'s' if len(run.failed) != 1 else ''} failed"
    report.done("atomise", detail)

    report.start("verify")
    verdict = repurpose.verify(run.raw, text, allow_video=allow_video)
    candidate_ids = await anyio.to_thread.run_sync(_store_candidates, ctx, item_id, report.job_id, verdict.kept)
    dropped = verdict.dropped_passage + verdict.dropped_number + verdict.dropped_other
    verify_detail = f"{len(candidate_ids)} kept"
    if dropped:
        verify_detail += (f"; {verdict.dropped_passage} without a verbatim passage, {verdict.dropped_number} with a "
                          f"number not in the item, {verdict.dropped_other} other")
    report.done("verify", verify_detail)
    return {"item_id": item_id, "candidate_ids": candidate_ids}


def _load_item(ctx: TenantContext, item_id: str) -> tuple[str, str | None, str, str]:
    with tenant_session(ctx) as session:
        item = session.get(PropertyItem, item_id)
        if item is None:
            raise NotFound("This item does not exist.")
        return item.title, item.url, item.text or "", item.brand_id


def _store_candidates(ctx: TenantContext, item_id: str, job_id: str, kept: list) -> list[str]:
    """Replace the item's unpicked candidates by the kept ones (nothing changes when none was kept)."""
    with tenant_session(ctx) as session:
        if session.get(PropertyItem, item_id) is None:
            raise NotFound("This item does not exist.")
        if not kept:
            return []
        session.execute(delete(CandidateRow).where(CandidateRow.item_id == item_id, CandidateRow.status == "new"))
        rows = [CandidateRow(item_id=item_id, job_id=job_id, point=one.point, passage=one.passage,
                             format=one.format, slide_points=one.slide_points, status="new") for one in kept]
        session.add_all(rows)
        session.flush()
        return [row.id for row in rows]


# --- gap_ideas -----------------------------------------------------------------------------------------------

async def handle_gap_ideas(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"brand_id": str, "max_ideas": int}`` -> ``{"idea_ids": [str]}`` (ideas of source ``gap``)."""
    brand_id = input.get("brand_id")
    max_ideas = input.get("max_ideas", gap_ideas.MAX_IDEAS)
    if not isinstance(brand_id, str) or not brand_id:
        raise ValidationFailed("The job has no brand.")
    if not isinstance(max_ideas, int) or isinstance(max_ideas, bool):
        raise ValidationFailed("The number of ideas is not a number.")
    max_ideas = max(1, min(gap_ideas.MAX_IDEAS, max_ideas))
    report.declare(GAP_STEPS)

    report.start("coverage")
    matrix = await anyio.to_thread.run_sync(compute_coverage, ctx, brand_id)
    largest = gap_ideas.largest_gaps(matrix, max_ideas)
    if not largest:
        raise Conflict("conflict", "This brand has no coverage gap right now.")
    report.done("coverage", f"{len(matrix.gaps)} gaps; the largest: {gap_ideas.describe(largest[0])}")

    report.start("gaps")
    profile, brand_name = await anyio.to_thread.run_sync(_profile, ctx, brand_id)
    query = " ".join(dict.fromkeys(gap.pillar for gap in largest))
    said = await anyio.to_thread.run_sync(already_said, ctx, brand_id, query)
    already = [f"{one.title}: {' '.join(one.passage.split())[:200]}" for one in said]
    deps = get_deps()
    drafts = await gap_ideas.suggest(deps.llm, tenant=ctx.tenant, job_id=report.job_id, usage=report.usage,
                                     brand=repurpose.brand_block(profile, brand_name), already=already,
                                     gaps=largest, max_ideas=max_ideas)
    idea_ids = await anyio.to_thread.run_sync(create_ideas, ctx, brand_id, drafts)
    report.done("gaps", f"{len(idea_ids)} idea{'s' if len(idea_ids) != 1 else ''} added to the backlog")
    return {"idea_ids": idea_ids}


__all__ = ["handle_gap_ideas", "handle_property_refresh", "handle_repurpose_item"]
