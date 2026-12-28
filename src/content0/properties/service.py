"""Properties, items, history import, repurposing (api.md › Properties). Slice P2-D.

Every function takes the tenant context first and works inside ``tenant_session``: a property, item or
candidate of another tenant is "not found". Write operations refuse an archived brand (404, api.md › Phase 2).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from sqlalchemy import delete, func, or_, select, update

from content0 import clock
from content0.brands import textio
from content0.brands.website import site_key
from content0.calendar.ideas import create_ideas
from content0.contracts.api import PostCreate, PostOrigin
from content0.contracts.calendar import IdeaDraft
from content0.contracts.production import Direction
from content0.contracts.properties import (
    SOCIAL_KINDS,
    CandidatePick,
    CandidatePicked,
    GapIdeasRequest,
    HistoryImport,
    ImportLineError,
    ImportResult,
    LinkedInExportResult,
    PropertyCreate,
    PropertyItemDetail,
    PropertyUpdate,
    RepurposeCandidate,
    RepurposeRequest,
)
from content0.contracts.properties import Property as PropertyView
from content0.contracts.properties import PropertyItem as PropertyItemView
from content0.db.models import AuditEvent, Brand, Post, Property, PropertyItem, PropertyItemChunk
from content0.db.models import RepurposeCandidate as CandidateRow
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.jobs import runner
from content0.llm.client import LLMNotConfigured
from content0.properties import history
from content0.properties.index import MAX_ITEM_CHARS, content_hash, replace_item_chunks, topics_of
from content0.tenancy.context import TenantContext, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

MAX_HISTORY_ITEMS = 2_000           # per social property (A68)
READ_STOPPED = "The last read stopped before it finished. Read it again."
SOCIAL_NOT_READ = "Social accounts are not read. Import their history instead."
PREVIEW_CHARS = 300


# --- helpers -----------------------------------------------------------------------------------------------

def _require_llm() -> None:
    if not get_deps().settings.llm_configured:
        raise LLMNotConfigured()


def _brand(session: Session, brand_id: str, *, write: bool) -> Brand:
    brand = session.get(Brand, brand_id)
    if brand is None or (write and brand.archived_at is not None):
        raise NotFound("This brand does not exist.")
    return brand


def _property(session: Session, property_id: str, *, write: bool = False) -> Property:
    prop = session.get(Property, property_id)
    if prop is None:
        raise NotFound("This property does not exist.")
    _brand_or_gone(session, prop.brand_id, write=write, what="This property does not exist.")
    return prop


def _brand_or_gone(session: Session, brand_id: str, *, write: bool, what: str) -> None:
    brand = session.get(Brand, brand_id)
    if brand is None or (write and brand.archived_at is not None):
        raise NotFound(what)


def _item(session: Session, property_id: str, item_id: str, *, write: bool = False) -> PropertyItem:
    _property(session, property_id, write=write)
    item = session.get(PropertyItem, item_id)
    if item is None or item.property_id != property_id:
        raise NotFound("This item does not exist.")
    return item


def _candidate(session: Session, property_id: str, item_id: str, candidate_id: str, *,
               write: bool = False) -> tuple[PropertyItem, CandidateRow]:
    item = _item(session, property_id, item_id, write=write)
    candidate = session.get(CandidateRow, candidate_id)
    if candidate is None or candidate.item_id != item.id:
        raise NotFound("This candidate does not exist.")
    return item, candidate


def _checked_url(raw: str) -> str:
    """http(s), not private or local (``source_blocked``, 422); the normalised address."""
    return textio.check_url(raw)


def _default_name(kind: str, url: str) -> str:
    parts = urlsplit(url)
    host = site_key(url) or url
    if kind in SOCIAL_KINDS:
        segments = [segment for segment in parts.path.split("/") if segment]
        if segments:
            return segments[-1].lstrip("@")[:200]
    return host[:200]


def _view(session: Session, ctx: TenantContext, prop: Property, job_id: str | None = None) -> PropertyView:
    count = session.scalar(select(func.count()).select_from(PropertyItem)
                           .where(PropertyItem.property_id == prop.id)) or 0
    running = job_id or runner.active_job_id(ctx, "property", prop.id, session=session)
    status, error = prop.status, prop.error
    if status == "reading" and running is None:
        status, error = "failed", error or READ_STOPPED
    return PropertyView(id=prop.id, brand_id=prop.brand_id, kind=prop.kind, name=prop.name,  # type: ignore[arg-type]
                        url=prop.url, feed_url=prop.feed_url, status=status, error=error,  # type: ignore[arg-type]
                        last_read_at=prop.last_read_at, last_good_read_at=prop.last_good_read_at,
                        item_count=int(count), job_id=running, created_at=prop.created_at,
                        service_account=_service_account(session, prop))


def _service_account(session: Session, prop: Property) -> str | None:
    """A227: the picked posting-service account a social property is read from (its name), or None."""
    from content0.db.models import ChannelAccount

    if prop.kind not in SOCIAL_KINDS:
        return None
    row = session.scalar(select(ChannelAccount).where(ChannelAccount.brand_id == prop.brand_id,
                                                      ChannelAccount.channel == prop.kind))
    return (row.account_name or "account") if row is not None and row.external_account_id else None


def _item_views(session: Session, items: list[PropertyItem]) -> list[PropertyItemView]:
    ids = [item.id for item in items]
    posts: dict[str, list[str]] = {item_id: [] for item_id in ids}
    candidates: dict[str, int] = {}
    if ids:
        for post_id, item_id in session.execute(
                select(Post.id, Post.property_item_id).where(Post.property_item_id.in_(ids))
                .order_by(Post.created_at, Post.id)).all():
            posts[item_id].append(post_id)
        for item_id, count in session.execute(
                select(CandidateRow.item_id, func.count()).where(CandidateRow.item_id.in_(ids),
                                                                 CandidateRow.status != "dismissed")
                .group_by(CandidateRow.item_id)).all():
            candidates[item_id] = int(count)
    return [PropertyItemView(id=item.id, property_id=item.property_id, url=item.url, title=item.title,
                             published_at=item.published_at, origin=item.origin,  # type: ignore[arg-type]
                             chars=len(item.text or ""), preview=(item.text or "")[:PREVIEW_CHARS],
                             topics=[str(topic) for topic in (item.topics or [])], pillar=item.pillar,
                             format=item.format, post_ids=posts.get(item.id, []),  # type: ignore[arg-type]
                             candidate_count=candidates.get(item.id, 0),
                             metrics={str(key): float(value) for key, value in (item.metrics or {}).items()
                                      if isinstance(value, (int, float))} or None)
            for item in items]


def candidate_view(row: CandidateRow) -> RepurposeCandidate:
    return RepurposeCandidate(id=row.id, item_id=row.item_id, point=row.point, passage=row.passage,
                              format=row.format, slide_points=[str(p) for p in row.slide_points or []],  # type: ignore[arg-type]
                              status=row.status, idea_id=row.idea_id, post_id=row.post_id,  # type: ignore[arg-type]
                              created_at=row.created_at)


def _delete_items(session: Session, item_ids: list[str]) -> None:
    if not item_ids:
        return
    session.execute(delete(CandidateRow).where(CandidateRow.item_id.in_(item_ids)))
    session.execute(delete(PropertyItemChunk).where(PropertyItemChunk.item_id.in_(item_ids)))
    session.execute(delete(PropertyItem).where(PropertyItem.id.in_(item_ids)))


# --- properties --------------------------------------------------------------------------------------------

def ensure_service_properties(session: Session, brand_id: str) -> None:
    """A227: every social account picked on a posting service gets its property, so "Read from Zernio" is there
    without adding the property by hand (picking the page on Connections is enough)."""
    from content0.db.models import ChannelAccount

    picked = session.scalars(select(ChannelAccount).where(ChannelAccount.brand_id == brand_id,
                                                          ChannelAccount.external_account_id.is_not(None),
                                                          ChannelAccount.channel.in_(SOCIAL_KINDS))).all()
    for row in picked:
        if session.scalar(select(Property.id).where(Property.brand_id == brand_id, Property.kind == row.channel)):
            continue
        url = (row.page_url or "").strip() or f"{row.service or 'service'}:{row.channel}:{row.external_account_id}"
        if session.scalar(select(Property.id).where(Property.brand_id == brand_id, Property.url == url)):
            continue
        session.add(Property(brand_id=brand_id, kind=row.channel, url=url[:2000], status="ready",
                             name=(row.account_name or "").strip()[:200] or _default_name(row.channel, url)))
    session.flush()


def list_properties(ctx: TenantContext, brand_id: str) -> list[PropertyView]:
    with tenant_session(ctx) as session:
        _brand(session, brand_id, write=False)
        ensure_service_properties(session, brand_id)
        rows = session.scalars(select(Property).where(Property.brand_id == brand_id)
                               .order_by(Property.created_at, Property.id)).all()
        return [_view(session, ctx, row) for row in rows]


def get_property(ctx: TenantContext, property_id: str) -> PropertyView:
    with tenant_session(ctx) as session:
        return _view(session, ctx, _property(session, property_id))


def create_property(ctx: TenantContext, body: PropertyCreate) -> PropertyView:
    """Add a property; a website or blog starts its first read (``job_id``). 409 on a duplicate address,
    422 ``source_blocked`` for a private address."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        _brand(session, body.brand_id, write=True)
    url = _checked_url(body.url)
    feed_url = _checked_url(body.feed_url) if body.feed_url and body.feed_url.strip() else None
    with tenant_session(ctx) as session:
        taken = session.scalar(select(Property.id).where(Property.brand_id == body.brand_id, Property.url == url))
        if taken:
            raise Conflict("conflict", "This brand already has a property at this address.")
        prop = Property(brand_id=body.brand_id, kind=body.kind, url=url, feed_url=feed_url,
                        name=(body.name or "").strip()[:200] or _default_name(body.kind, url),
                        status="pending" if body.kind not in SOCIAL_KINDS else "ready")
        session.add(prop)
        session.flush()
        property_id = prop.id
    job_id = start_refresh(ctx, property_id) if body.kind not in SOCIAL_KINDS else None
    with tenant_session(ctx) as session:
        view = _view(session, ctx, _property(session, property_id))
    return view.model_copy(update={"job_id": job_id}) if job_id else view


def update_property(ctx: TenantContext, property_id: str, body: PropertyUpdate) -> PropertyView:
    require_role(ctx, "admin")
    url = _checked_url(body.url) if body.url is not None else None
    feed_url = None
    if body.feed_url is not None and body.feed_url.strip():
        feed_url = _checked_url(body.feed_url)
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if url is not None and url != prop.url:
            taken = session.scalar(select(Property.id).where(Property.brand_id == prop.brand_id, Property.url == url,
                                                             Property.id != prop.id))
            if taken:
                raise Conflict("conflict", "This brand already has a property at this address.")
            prop.url = url
        if body.name is not None:
            prop.name = body.name.strip()[:200] or prop.name
        if body.feed_url is not None:
            prop.feed_url = feed_url
        session.flush()
        return _view(session, ctx, prop)


def delete_property(ctx: TenantContext, property_id: str) -> None:
    """Items, chunks and candidates go with it; posts keep their link id."""
    require_role(ctx, "admin")
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        _delete_items(session, list(session.scalars(select(PropertyItem.id)
                                                    .where(PropertyItem.property_id == prop.id))))
        session.delete(prop)


def start_refresh(ctx: TenantContext, property_id: str, urls: list[str] | None = None) -> str:
    """Submit ``property_refresh`` for a website or blog property (``urls``: pages given by hand) and return the
    job id. Route "read now" and the daily tick."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if prop.kind in SOCIAL_KINDS:
            raise Conflict("conflict", SOCIAL_NOT_READ)
        if runner.active_job_id(ctx, "property", prop.id, session=session):
            raise Conflict("conflict", "This property is being read right now.")
        prop.status = "reading"
        prop.error = None
        job_id = runner.enqueue(session, ctx, "property_refresh", {"property_id": prop.id, "urls": urls},
                                subject=("property", prop.id))
    runner.dispatch(job_id)
    return job_id


def read_links(ctx: TenantContext, property_id: str, urls: list[str]) -> str:
    """Read exactly these pages (1-50, same site as the property)."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if prop.kind in SOCIAL_KINDS:
            raise Conflict("conflict", SOCIAL_NOT_READ)
        site = site_key(prop.url)
    checked: list[str] = []
    for raw in urls:
        url = _checked_url(raw)
        if site_key(url) != site:
            raise ValidationFailed(f"{raw.strip()[:200]} is not on {site}: give pages of this site only.")
        if url not in checked:
            checked.append(url)
    return start_refresh(ctx, property_id, checked)


# --- items -------------------------------------------------------------------------------------------------

def list_items(ctx: TenantContext, property_id: str, q: str | None, limit: int,
               offset: int) -> tuple[list[PropertyItemView], int]:
    """Newest first (by date, then by when it was added)."""
    with tenant_session(ctx) as session:
        _property(session, property_id)
        where = [PropertyItem.property_id == property_id]
        if q and q.strip():
            needle = q.strip().lower()
            where.append(or_(func.lower(PropertyItem.title).contains(needle, autoescape=True),
                             func.lower(PropertyItem.text).contains(needle, autoescape=True)))
        total = session.scalar(select(func.count()).select_from(PropertyItem).where(*where)) or 0
        rows = list(session.scalars(
            select(PropertyItem).where(*where)
            .order_by(PropertyItem.published_at.is_(None), PropertyItem.published_at.desc(),
                      PropertyItem.created_at.desc(), PropertyItem.id.desc())
            .limit(limit).offset(offset)))
        return _item_views(session, rows), int(total)


def get_item(ctx: TenantContext, property_id: str, item_id: str) -> PropertyItemDetail:
    with tenant_session(ctx) as session:
        item = _item(session, property_id, item_id)
        view = _item_views(session, [item])[0]
        return PropertyItemDetail(**view.model_dump(), text=item.text or "")


def set_item_date(ctx: TenantContext, property_id: str, item_id: str, published_at: dt.datetime) -> PropertyItemView:
    """A239: the day a post really went out, by hand. Only while nobody knows it for sure: a date read off LinkedIn's
    own link (``live_url``) stays, and one that arrives later with the page export replaces this one."""
    require_role(ctx, "editor")
    if published_at > clock.utc_now():
        raise ValidationFailed("This post is already out, so its date cannot be in the future.")
    with tenant_session(ctx) as session:
        item = _item(session, property_id, item_id, write=True)
        if item.live_url:
            raise Conflict("conflict", "LinkedIn already gave this post's real date.")
        item.published_at = published_at
        item.metrics = {**(item.metrics or {}), "dated_by": "hand"}
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="property_item.dated", subject_type="property_item",
                               subject_id=item.id, data={"published_at": published_at.isoformat()}))
        session.flush()
        return _item_views(session, [item])[0]


def delete_item(ctx: TenantContext, property_id: str, item_id: str) -> None:
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        item = _item(session, property_id, item_id, write=True)
        _delete_items(session, [item.id])


def import_history(ctx: TenantContext, property_id: str, body: HistoryImport) -> ImportResult:
    """Social post history (A68), synchronous. Malformed posts are reported with their line number and the
    rest is imported; a post already stored (same hash) is counted, not added."""
    require_role(ctx, "editor")
    from content0.tenancy.settings import local_instant, tenant_zone

    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if prop.kind not in SOCIAL_KINDS:
            raise Conflict("conflict", "A website or blog is read from its pages. Read it instead.")
    parsed, errors = (history.parse_csv if body.format == "csv" else history.parse_paste)(body.text)
    zone = tenant_zone(ctx)
    imported = duplicates = 0
    errors = list(errors)
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        stored = session.scalar(select(func.count()).select_from(PropertyItem)
                                .where(PropertyItem.property_id == prop.id)) or 0
        hashes = set(session.scalars(select(PropertyItem.content_hash).where(PropertyItem.property_id == prop.id)))
        for post in parsed:
            digest = content_hash(post.link, post.text)
            if digest in hashes:
                duplicates += 1
                continue
            if stored >= MAX_HISTORY_ITEMS:
                errors.append(ImportLineError(line=post.line, message=f"This account already holds "
                                                                      f"{MAX_HISTORY_ITEMS:,} posts."))
                continue
            published = local_instant(zone, post.published_on, "12:00") if post.published_on else None
            item = PropertyItem(property_id=prop.id, brand_id=prop.brand_id, url=post.link,
                                title=history.title_of(post.text)[:300], published_at=published,
                                origin=body.format, text=post.text[:MAX_ITEM_CHARS], content_hash=digest,
                                topics=topics_of(post.text), pillar=None, format=post.format)
            session.add(item)
            session.flush()
            replace_item_chunks(session, item)
            hashes.add(digest)
            stored += 1
            imported += 1
        if imported:
            now = clock.utc_now()
            prop.last_good_read_at = now
            prop.status = "ready"
    errors.sort(key=lambda error: error.line)
    return ImportResult(imported=imported, skipped_duplicates=duplicates, errors=errors)


def import_linkedin_page(ctx: TenantContext, property_id: str) -> ImportResult:
    """P4-L: the connected LinkedIn page's recent posts into a LinkedIn property as "already said" history, through
    the tenant's own LinkedIn app lent by Zer0 (``linkedin:read``). Posts already stored are counted, not added."""
    from content0.deps import get_deps
    from content0.providers.zer0.linkedin import recent_page_posts
    from content0.publishing.service import _run

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if prop.kind != "linkedin":
            raise Conflict("conflict", "Only a LinkedIn property is read from the connected LinkedIn page.")
    if get_deps().settings.publisher != "linkedin":          # A221: dormant unless switched on
        raise Conflict("conflict", "Reading the page through LinkedIn's API is switched off.",
                       hint="Import the page's analytics export instead (Import LinkedIn page export).")
    posts = _run(recent_page_posts(ctx, get_deps().settings))
    blocks = []
    for post in posts:
        when = str(post.get("published_at") or "")
        day = ""
        if when.isdigit():                           # LinkedIn gives epoch milliseconds
            day = dt.datetime.fromtimestamp(int(when) / 1000, tz=dt.UTC).date().isoformat()
        text = "\n".join(line for line in str(post["text"]).splitlines() if line.strip() != "---")
        blocks.append("\n".join(part for part in (day, str(post["url"]), text) if part))
    if not blocks:
        return ImportResult(imported=0, skipped_duplicates=0, errors=[])
    return import_history(ctx, property_id, HistoryImport(format="paste", text="\n---\n".join(blocks)))


def import_linkedin_export(ctx: TenantContext, data: bytes, filename: str, *, property_id: str | None = None,
                           brand_id: str | None = None, page_url: str | None = None) -> LinkedInExportResult:
    """P4-X: a LinkedIn page analytics export into a LinkedIn property (the one given, or a new one for the brand).
    New posts become items; a post already there (same link) is updated in place with its new numbers (A220). A post
    read from the posting service is recognised by its text although the links differ, and gets the date it really
    went live (A231)."""
    from content0.contracts.properties import PropertyCreate
    from content0.properties import linkedin_dates, linkedin_export

    require_role(ctx, "editor")
    parsed = linkedin_export.parse(data, filename)
    if property_id is None:
        if not brand_id:
            raise ValidationFailed("Pick the LinkedIn page property, or the brand to add one to.")
        url = (page_url or "").strip() or _page_of(parsed.rows) or "https://www.linkedin.com/"
        property_id = create_property(ctx, PropertyCreate(brand_id=brand_id, kind="linkedin", url=url,
                                                          name="LinkedIn page")).id
    imported = updated = dates_fixed = 0
    with tenant_session(ctx) as session:
        prop = _property(session, property_id, write=True)
        if prop.kind != "linkedin":
            raise Conflict("conflict", "A LinkedIn page export goes into a LinkedIn property.")
        items = session.scalars(select(PropertyItem).where(PropertyItem.property_id == prop.id)).all()
        existing = {link.rstrip("/"): item for item in items for link in (item.url, item.live_url) if link}
        undated = [linkedin_dates.Known(item, item.text, at) for item in items
                   if not item.live_url and (at := linkedin_dates.created_time(item.url))]
        lives = [linkedin_dates.Known(row, row.text, at) for row in parsed.rows
                 if row.link.rstrip("/") not in existing and (at := linkedin_dates.live_time(row.link))]
        for known, live in linkedin_dates.pair(undated, lives):
            existing[live.of.link.rstrip("/")] = known.of
        now = clock.utc_now().isoformat()
        for row in parsed.rows:
            text = row.text or f"LinkedIn post of {row.published.date().isoformat() if row.published else 'the page'}"
            metrics = {**row.metrics, "imported_at": now}
            item = existing.get(row.link.rstrip("/"))
            live_at = linkedin_dates.live_time(row.link)        # to the second; the file's own date is only a day
            if item is None:
                item = PropertyItem(property_id=prop.id, brand_id=prop.brand_id, url=row.link,
                                    live_url=row.link if live_at else None,
                                    title=history.title_of(text)[:300], published_at=live_at or row.published,
                                    origin="export",
                                    text=text[:MAX_ITEM_CHARS], content_hash=content_hash(row.link, text),
                                    topics=topics_of(text), pillar=None, format=linkedin_export.item_format(row.kind),
                                    metrics=metrics)
                session.add(item)
                session.flush()
                replace_item_chunks(session, item)
                existing[row.link.rstrip("/")] = item
                imported += 1
                continue
            from_service = item.origin == "service"             # its text is whole; the export's may be cut short
            changed_text = bool(row.text) and not from_service and row.text[:MAX_ITEM_CHARS] != (item.text or "")
            if changed_text:
                item.text = row.text[:MAX_ITEM_CHARS]
                item.title = history.title_of(row.text)[:300]
                item.topics = topics_of(row.text)
                item.content_hash = content_hash(row.link, row.text)
            if live_at:
                dates_fixed += item.published_at is None or abs(item.published_at - live_at) > linkedin_dates.SLACK
                item.live_url, item.published_at = row.link, live_at
            elif not item.live_url:
                item.published_at = (item.published_at if from_service else None) or row.published or item.published_at
            item.format = linkedin_export.item_format(row.kind) or item.format
            item.metrics = {**(item.metrics or {}), **metrics}
            if changed_text:
                session.flush()
                replace_item_chunks(session, item)
            updated += 1
        if imported or updated:
            prop.last_good_read_at = clock.utc_now()
            prop.status = "ready"
    return LinkedInExportResult(property_id=property_id, imported=imported, updated=updated, dates_fixed=dates_fixed,
                                errors=[ImportLineError(line=line, message=message) for line, message in parsed.errors],
                                columns_found=parsed.found, columns_ignored=parsed.ignored)


def _page_of(rows: list) -> str | None:  # noqa: ANN001 - ExportRow
    """The company page address, read from a post link when it carries one."""
    for row in rows:
        found = re.search(r"https://www\.linkedin\.com/company/[^/?#]+", row.link)
        if found:
            return found.group(0)
    return None


# --- repurposing -------------------------------------------------------------------------------------------

def start_repurpose(ctx: TenantContext, property_id: str, item_id: str, body: RepurposeRequest) -> str:
    require_role(ctx, "editor")
    _require_llm()
    with tenant_session(ctx) as session:
        item = _item(session, property_id, item_id, write=True)
        if not (item.text or "").strip():
            raise Conflict("conflict", "This item has no text to repurpose.")
        job_id = runner.enqueue(session, ctx, "repurpose_item",
                                {"item_id": item.id, "notes": body.notes, "allow_video": body.allow_video},
                                subject=("property_item", item.id))
    runner.dispatch(job_id)
    return job_id


def list_candidates(ctx: TenantContext, property_id: str, item_id: str,
                    status: str | None) -> list[RepurposeCandidate]:
    with tenant_session(ctx) as session:
        item = _item(session, property_id, item_id)
        statement = select(CandidateRow).where(CandidateRow.item_id == item.id)
        if status:
            statement = statement.where(CandidateRow.status == status)
        rows = session.scalars(statement.order_by(CandidateRow.created_at, CandidateRow.id)).all()
        return [candidate_view(row) for row in rows]


def dismiss_candidate(ctx: TenantContext, property_id: str, item_id: str, candidate_id: str) -> RepurposeCandidate:
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        _item_row, candidate = _candidate(session, property_id, item_id, candidate_id, write=True)
        if candidate.status == "picked":
            raise Conflict("conflict", "This candidate was already picked.")
        candidate.status = "dismissed"
        session.flush()
        return candidate_view(candidate)


def _post_direction(candidate: CandidateRow, kind: str, given: Direction | None) -> Direction:
    """The person's direction, plus the candidate's sequence for a carousel (its slides, in order)."""
    direction = given.model_copy() if given else Direction()
    slides = [str(point) for point in candidate.slide_points or []]
    if kind == "carousel" and slides:
        sequence = "Slides, in this order: " + " | ".join(slides)
        direction.notes = f"{direction.notes}\n{sequence}" if direction.notes else sequence
        if direction.slide_count is None:
            direction.slide_count = max(3, min(10, len(slides)))
    return direction


def pick_candidate(ctx: TenantContext, property_id: str, item_id: str, candidate_id: str,
                   body: CandidatePick) -> CandidatePicked:
    """``idea``: a backlog idea of source ``property`` (``source_ref`` the item). ``post``: a post whose only
    fact source is the item (A69), produced by ``produce_post``."""
    require_role(ctx, "editor")
    from content0.posts.service import NewPost, create_linked_posts

    already = Conflict("conflict", "This candidate was already picked.")
    with tenant_session(ctx) as session:
        item, candidate = _candidate(session, property_id, item_id, candidate_id, write=True)
        if candidate.status == "picked":
            raise already
        brand_id, item_url, item_pillar = item.brand_id, item.url, item.pillar
        kind = body.format or candidate.format
        point = candidate.point
        previous = candidate.status
        direction = _post_direction(candidate, kind, body.direction)
        # Claim the candidate with one conditional UPDATE, committed before anything is made: of two picks at
        # the same moment exactly one changes the row, the other gets 409 and makes nothing.
        claimed = session.execute(
            update(CandidateRow)
            .where(CandidateRow.id == candidate_id, CandidateRow.tenant == ctx.tenant,
                   CandidateRow.status != "picked")
            .values(status="picked")
            .execution_options(synchronize_session=False)
        ).rowcount
        if claimed != 1:
            raise already
    idea_id = post_id = job_id = None
    try:
        if body.to == "idea":
            idea_id = create_ideas(ctx, brand_id, [IdeaDraft(
                text=point[:2000], source="property", source_ref=item_id, link=item_url,
                reason=f"From the brand's own content: {candidate.passage[:300]}", pillar=item_pillar,
                format=kind)])[0]  # type: ignore[arg-type]
        else:
            create = PostCreate(brand_id=brand_id, topic=point[:2000], channels=list(body.channels or []),
                                format=kind, direction=direction)  # type: ignore[arg-type]
            post_ids, job_id = create_linked_posts(ctx, [NewPost(body=create,
                                                                 origin=PostOrigin(property_item_id=item_id),
                                                                 pillar=item_pillar)])
            post_id = post_ids[0]
    except BaseException:
        with tenant_session(ctx) as session:    # nothing was made: the candidate can be picked again
            session.execute(update(CandidateRow)
                            .where(CandidateRow.id == candidate_id, CandidateRow.tenant == ctx.tenant)
                            .values(status=previous).execution_options(synchronize_session=False))
        raise
    with tenant_session(ctx) as session:
        row = session.get(CandidateRow, candidate_id)
        if row is None:
            raise NotFound("This candidate does not exist.")
        row.status = "picked"
        row.idea_id = idea_id
        row.post_id = post_id
        session.flush()
        view = candidate_view(row)
    return CandidatePicked(candidate=view, idea_id=idea_id, post_id=post_id, job_id=job_id)


# --- coverage and gaps -------------------------------------------------------------------------------------

def start_gap_ideas(ctx: TenantContext, body: GapIdeasRequest) -> str:
    """Submit ``gap_ideas``. 409 ``llm_not_configured``; 409 ``conflict`` when the brand has no gap."""
    require_role(ctx, "editor")
    from content0.properties.coverage import compute_coverage

    with tenant_session(ctx) as session:
        _brand(session, body.brand_id, write=True)
    _require_llm()
    if not compute_coverage(ctx, body.brand_id).gaps:
        raise Conflict("conflict", "This brand has no coverage gap right now.",
                       hint="Add a cadence in the calendar to set what should be published.")
    return runner.submit(ctx, "gap_ideas", {"brand_id": body.brand_id, "max_ideas": body.max_ideas},
                         subject=("brand", body.brand_id))
