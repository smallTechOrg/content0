"""Pipeline step ``context``: the facts, examples and sizes a post is produced from. No model call."""

from __future__ import annotations

import anyio
from sqlalchemy import select

from content0.agent.learning import notes as learning
from content0.agent.state import Fact, PostState, Run
from content0.brands import knowledge
from content0.brands.textio import body_to_text, safe_fetch
from content0.contracts.base import Channel
from content0.contracts.brand import BrandBundle
from content0.contracts.production import Direction
from content0.db.models import Reference
from content0.db.session import tenant_session
from content0.design.defaults import size_for_channel
from content0.errors import AppError
from content0.logging import get_logger
from content0.properties import context as properties
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

KNOWLEDGE_HITS = 6
OVERVIEW_HITS = 3
REFERENCE_CHARS = 6000          # of one reference kept as a fact
MAX_REFERENCES = 6


ITEM_UNREADABLE = ("The property item this post is made from has no readable text: the brand's knowledge was "
                   "used instead.")


async def gather_context(run: Run, post: PostState, *, query_extra: str = "") -> None:
    """Knowledge hits ``[K1..]`` and references ``[R1..]``. No direct hit: the overview of the newest
    sources. A reference that cannot be read becomes a warning on the plan.

    Phase 2 (A69): a post made from a property item takes that item's passages ``[P1..]`` as its facts instead
    of knowledge hits; earlier published content on the subject is added as ``[S1..]``; learned notes,
    approved examples and used openings come from ``agent.learning.notes``. Each of these is empty until its
    slice lands, and then the facts and every prompt are exactly as in Phase 1."""
    ctx, request, direction = run.ctx, post.request, post.request.direction
    brand_id = request.brand_id
    query = " ".join(part for part in (request.topic, direction.angle, direction.notes, query_extra) if part)
    item_facts = (await anyio.to_thread.run_sync(properties.item_facts, ctx, request.property_item_id)
                  if request.property_item_id else [])
    if item_facts:
        facts = [Fact(ref=f"P{number}", title=item.title, text=item.text)
                 for number, item in enumerate(item_facts, start=1)]
    else:
        if request.property_item_id:
            post.warnings.append(ITEM_UNREADABLE)
        hits = await anyio.to_thread.run_sync(knowledge.search, ctx, brand_id, query, KNOWLEDGE_HITS)
        if not hits:
            hits = await anyio.to_thread.run_sync(knowledge.overview, ctx, brand_id, OVERVIEW_HITS)
        facts = [Fact(ref=f"K{number}", title=hit.title, text=hit.text) for number, hit in enumerate(hits, start=1)]
    references = await _references(ctx, post, direction)
    facts.extend(Fact(ref=f"R{number}", title=title, text=text)
                 for number, (title, text) in enumerate(references, start=1))
    said = await anyio.to_thread.run_sync(properties.already_said, ctx, brand_id, query)
    said = [passage for passage in said if passage.item_id != request.property_item_id]
    facts.extend(Fact(ref=f"S{number}", title=passage.title, text=passage.passage)
                 for number, passage in enumerate(said, start=1))
    post.facts = facts
    post.already_said = said
    post.examples = list(post.bundle.profile.example_posts)
    post.notes = await anyio.to_thread.run_sync(learning.enabled_notes, ctx, brand_id)
    post.approved = await anyio.to_thread.run_sync(learning.approved_examples, ctx, brand_id, list(request.channels))
    post.used_hooks = await anyio.to_thread.run_sync(learning.used_openings, ctx, brand_id)


def _reference_rows(ctx: TenantContext, brand_id: str, ids: list[str]) -> list[tuple[str, str, str, str | None, str]]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(Reference).where(Reference.id.in_(ids), Reference.brand_id == brand_id)).all()
        found = {row.id: (row.id, row.kind, row.title, row.locator, row.text) for row in rows}
    return [found[ref_id] for ref_id in ids if ref_id in found]


async def _references(ctx: TenantContext, post: PostState, direction: Direction) -> list[tuple[str, str]]:
    ids = list(dict.fromkeys(direction.reference_ids or []))[:MAX_REFERENCES]
    if not ids:
        return []
    rows = await anyio.to_thread.run_sync(_reference_rows, ctx, post.request.brand_id, ids)
    missing = len(ids) - len(rows)
    if missing:
        post.warnings.append(f"{missing} attached reference(s) no longer exist and were left out.")
    found: list[tuple[str, str]] = []
    for _ref_id, kind, title, locator, text in rows:
        name = title or locator or "Reference"
        if kind == "url" and not text.strip() and locator:
            try:
                final_url, body, content_type = await safe_fetch(locator)
                fetched_title, text = body_to_text(final_url, body, content_type)
                name = title or fetched_title or locator
            except AppError as exc:
                post.warnings.append(f"The reference \"{name}\" could not be read: {exc.message}")
                continue
            except Exception as exc:  # noqa: BLE001 - a reference never stops a run
                log.warning("reference_unreadable", error=type(exc).__name__)
                post.warnings.append(f"The reference \"{name}\" could not be read.")
                continue
        if not text.strip():
            post.warnings.append(f"The reference \"{name}\" has no readable text and was left out.")
            continue
        found.append((name, text.strip()[:REFERENCE_CHARS]))
    return found


def resolve_mode(bundle: BrandBundle, direction: Direction) -> tuple[str, str]:
    """(mode, note): the direction's mode, else the default mode, else the first mode listed (said in the
    design note)."""
    design = bundle.design
    if direction.mode and direction.mode in design.modes:
        return direction.mode, ""
    if design.default_mode and design.default_mode in design.modes:
        return design.default_mode, ""
    first = next(iter(design.modes), "")
    label = design.modes[first].label if first else ""
    return first, (f"No mode was chosen and the brand has no default: the first mode ({label or first}) was used."
                   if first else "")


def resolve_sizes(bundle: BrandBundle, channels: list[Channel],
                  chosen: dict[Channel, str] | dict[str, str] | None,
                  extra: list[str] | None = None) -> dict[str, list[Channel]]:
    """Size key -> the channels sharing it (A06): each channel gets the direction's size, else the design
    system's default for the channel, else ``default_size``. Sizes with equal width and height are rendered
    once and shared."""
    design = bundle.design
    by_dimensions: dict[tuple[int, int], str] = {}
    groups: dict[str, list[Channel]] = {}
    for channel in channels:
        size = size_for_channel(design, channel, (chosen or {}).get(channel))  # type: ignore[call-overload]
        if size is None:
            continue
        key = by_dimensions.setdefault((size.width, size.height), size.key)
        groups.setdefault(key, []).append(channel)
    for wanted in extra or []:          # a video's export sizes (P3-B): rendered too, for no channel
        size = next((item for item in design.sizes if item.key == wanted), None)
        if size is not None:
            groups.setdefault(by_dimensions.setdefault((size.width, size.height), size.key), [])
    return groups
