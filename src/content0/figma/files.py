"""The brand's Figma files (A234): add a file by its link, read its frames once, show them from what was read.

Reading is one call for the file, one more when the page has sections, and one for the thumbnails; the result is kept
until someone presses "Refresh", and an unchanged file costs only the first call. The page is the one the link points
at, else the one named like social posts, else the page with the most post-sized frames.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from content0.clock import utc_now
from content0.contracts.figma import (
    FigmaFileAdd,
    FigmaFileRead,
    FigmaFileView,
    FigmaFrame,
    FigmaFramePost,
    FigmaPage,
    FigmaPosts,
)
from content0.db.models import Brand, BrandVersion, FigmaFile, Post
from content0.db.session import tenant_session
from content0.errors import AppError, NotFound, ValidationFailed
from content0.figma.client import TIMEOUT_S, FigmaClient
from content0.logging import get_logger
from content0.providers.base import SourceError
from content0.providers.zer0 import http
from content0.storage.files import file_refs
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

FRAME_TYPES = frozenset({"FRAME", "COMPONENT", "INSTANCE"})
MAX_FRAMES = 300
MAX_THUMBS = 180
THUMB_SCALE = 0.35
SECTION_LEVELS = 3
MIN_POST_SIDE = 500
TOLERANCE = 0.03
_PAGE_WORDS = ("social", "linkedin", "instagram", "posts", "post")


def _deps():  # noqa: ANN202
    from content0.deps import get_deps

    return get_deps()


def connections():  # noqa: ANN201
    """The registry's connections: ``FigmaConnections`` in every deployment."""
    return _deps().providers.connections


async def with_client(ctx: TenantContext, work):  # noqa: ANN001, ANN201
    """Run ``work(client)`` with the token this tenant uses."""
    try:
        token = await connections().access_token(ctx, "figma", ["figma:read"])
    except SourceError as exc:
        code = "figma_not_connected" if exc.code == "needs_connection" else "figma_unavailable"
        raise AppError(code, exc.message, exc.hint, exc.status) from exc
    async with http.client(TIMEOUT_S) as client:
        return await work(FigmaClient(client, token, _deps().settings.figma_api_base))


# --- what looks like a post --------------------------------------------------------------------------------------

def post_ratios(sizes: list[dict[str, Any]]) -> list[float]:
    from content0.posts.upload import PLATFORM_RATIOS

    found = [ratio for pairs in PLATFORM_RATIOS.values() for _name, ratio in pairs]
    found += [size["width"] / size["height"] for size in sizes if size.get("width") and size.get("height")]
    return found


def is_post_like(width: float, height: float, ratios: list[float]) -> bool:
    if min(width, height) < MIN_POST_SIDE or not height:
        return False
    return any(abs(width / height - ratio) / ratio <= TOLERANCE for ratio in ratios)


def _box(node: dict[str, Any]) -> tuple[float, float, float, float]:
    box = node.get("absoluteBoundingBox") or {}
    return (float(box.get("x") or 0), float(box.get("y") or 0), float(box.get("width") or 0),
            float(box.get("height") or 0))


def reading_order(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """As a person reads the canvas: row by row from the top, left to right (Figma lists by stacking order)."""
    rows: list[tuple[float, float, list[dict[str, Any]]]] = []           # (top, bottom, frames)
    for frame in sorted(frames, key=lambda item: (item["_y"], item["_x"])):
        middle = frame["_y"] + frame["height"] / 2
        for index, (top, bottom, members) in enumerate(rows):
            if top <= middle <= bottom:
                members.append(frame)
                rows[index] = (top, max(bottom, frame["_y"] + frame["height"]), members)
                break
        else:
            rows.append((frame["_y"], frame["_y"] + frame["height"], [frame]))
    return [frame for _top, _bottom, members in rows for frame in sorted(members, key=lambda item: item["_x"])]


@dataclass
class _Read:
    name: str
    version: str
    page_id: str | None
    pages: list[dict[str, str]]
    unchanged: bool = False
    frames: list[dict[str, Any]] = field(default_factory=list)
    thumbs: dict[str, bytes] = field(default_factory=dict)


def _pages(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [page for page in (data.get("document") or {}).get("children") or []
            if isinstance(page, dict) and page.get("id")]


def pick_page(pages: list[dict[str, Any]], wanted: str | None, node_id: str | None,
              ratios: list[float]) -> dict[str, Any] | None:
    if not pages:
        return None
    by_id = {page["id"]: page for page in pages}
    if wanted:
        if wanted not in by_id:
            raise NotFound("That page is no longer in the Figma file. Refresh the file.")
        return by_id[wanted]
    if node_id:
        for page in pages:
            # a plain file link names the first page, so that one alone does not say where the posts are
            if page["id"] == node_id and page is not pages[0]:
                return page
            if any(child.get("id") == node_id for child in page.get("children") or []):
                return page

    def likes(page: dict[str, Any]) -> int:
        return sum(1 for child in page.get("children") or [] if child.get("type") == "SECTION"
                   or (child.get("type") in FRAME_TYPES and is_post_like(*_box(child)[2:], ratios)))

    for word in _PAGE_WORDS:
        for page in pages:
            if re.search(rf"\b{word}\b", str(page.get("name") or "").lower()) and likes(page):
                return page
    return max(pages, key=likes)


async def _frames_of(client: FigmaClient, key: str, page: dict[str, Any], ratios: list[float]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def take(node: dict[str, Any], section: str | None) -> None:
        x, y, width, height = _box(node)
        if width >= 1 and height >= 1:
            found.append({"id": node["id"], "name": str(node.get("name") or "Frame")[:200], "section": section,
                          "width": round(width), "height": round(height),
                          "post_like": is_post_like(width, height, ratios), "_x": x, "_y": y})

    level: list[tuple[dict[str, Any], str | None]] = [(child, None) for child in page.get("children") or []]
    for depth in range(SECTION_LEVELS + 1):
        sections: list[tuple[str, str]] = []
        for node, section in level:
            if not isinstance(node, dict) or not node.get("id") or node.get("visible") is False:
                continue
            if node.get("type") == "SECTION":
                sections.append((node["id"], str(node.get("name") or "Section")[:200]))
            elif node.get("type") in FRAME_TYPES:
                take(node, section)
        if not sections or depth == SECTION_LEVELS or len(found) >= MAX_FRAMES:
            break
        nodes = await client.children(key, [node_id for node_id, _name in sections])
        level = [(child, name) for node_id, name in sections
                 for child in (nodes.get(node_id) or {}).get("children") or []]
    ordered = reading_order(found)[:MAX_FRAMES]
    for frame in ordered:
        frame.pop("_x"), frame.pop("_y")
    return ordered


async def _read(client: FigmaClient, key: str, page_id: str | None, node_id: str | None, ratios: list[float],
                known: tuple[str, str | None] | None) -> _Read:
    """``known``: the version and page read last; when neither changed nothing more is asked of Figma."""
    data = await client.file(key)
    pages = _pages(data)
    page = pick_page(pages, page_id, node_id, ratios)
    read = _Read(name=str(data.get("name") or "Figma file")[:300], version=str(data.get("version") or "")[:100],
                 page_id=page["id"] if page else None,
                 pages=[{"id": item["id"], "name": str(item.get("name") or "Page")[:200]} for item in pages])
    if page is None:
        return read
    if known is not None and read.version and known == (read.version, page["id"]):
        read.unchanged = True
        return read
    read.frames = await _frames_of(client, key, page, ratios)
    shown = sorted(read.frames, key=lambda frame: not frame["post_like"])[:MAX_THUMBS]      # posts first
    if shown:
        read.thumbs = await client.images(key, [frame["id"] for frame in shown], THUMB_SCALE)
    return read


# --- the brand's files -------------------------------------------------------------------------------------------

def _run(coro):  # noqa: ANN001, ANN202
    from content0.publishing.service import _run as run

    return run(coro)


def _brand_sizes(session, brand_id: str) -> list[dict[str, Any]]:  # noqa: ANN001
    brand = session.get(Brand, brand_id)
    if brand is None or brand.archived_at is not None:
        raise NotFound("This brand does not exist.")
    version = session.get(BrandVersion, brand.current_version_id) if brand.current_version_id else None
    sizes = (version.design_system or {}).get("sizes") if version is not None else None
    return [size for size in sizes if isinstance(size, dict)] if isinstance(sizes, list) else []


def file_row(session, file_id: str) -> FigmaFile:  # noqa: ANN001
    row = session.get(FigmaFile, file_id)
    if row is None:
        raise NotFound("This Figma file is not on the brand's list any more.")
    return row


def add_file(ctx: TenantContext, body: FigmaFileAdd) -> FigmaFileView:
    """Add the file by its link and read it; a file already on the list is read again at the page the link names."""
    from content0.providers.zer0.figma import figma_link

    require_role(ctx, "editor")
    try:
        key, node_id = figma_link(body.url)
    except SourceError as exc:
        raise ValidationFailed(exc.message, hint=exc.hint) from exc
    with tenant_session(ctx) as session:
        ratios = post_ratios(_brand_sizes(session, body.brand_id))
        row = session.scalar(select(FigmaFile).where(FigmaFile.brand_id == body.brand_id, FigmaFile.file_key == key))
        known = (row.version, row.page_id) if row is not None else None
    read = _run(with_client(ctx, lambda client: _read(client, key, None, node_id, ratios, known)))
    return _store(ctx, body.brand_id, key, body.url.strip(), read)


def read_again(ctx: TenantContext, file_id: str, body: FigmaFileRead) -> FigmaFileView:
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = file_row(session, file_id)
        brand_id, key, url, page_id = row.brand_id, row.file_key, row.url, body.page_id or row.page_id
        known = (row.version, row.page_id)
        ratios = post_ratios(_brand_sizes(session, brand_id))
        page_gone = body.page_id is None and page_id not in {page.get("id") for page in row.pages or []}
    read = _run(with_client(ctx, lambda client: _read(client, key, None if page_gone else page_id, None, ratios,
                                                      known)))
    return _store(ctx, brand_id, key, url, read)


def _store(ctx: TenantContext, brand_id: str, key: str, url: str, read: _Read) -> FigmaFileView:
    store = _deps().files
    thumbs: dict[str, str] = {}
    for node_id, data in read.thumbs.items():
        thumbs[node_id] = store.put(ctx, kind="reference", data=data, ext="png", mime="image/png", brand_id=brand_id,
                                    meta={"origin": "figma", "role": "thumbnail"}).id
    old: list[str] = []
    with tenant_session(ctx) as session:
        row = session.scalar(select(FigmaFile).where(FigmaFile.brand_id == brand_id, FigmaFile.file_key == key))
        if row is None:
            row = FigmaFile(brand_id=brand_id, file_key=key)
            session.add(row)
        row.name, row.url, row.read_at, row.pages = read.name, url, utc_now(), read.pages
        if not read.unchanged:
            old = [frame["thumb"] for frame in row.frames or [] if frame.get("thumb")]
            row.version, row.page_id = read.version, read.page_id
            row.frames = [{**frame, "thumb": thumbs.get(frame["id"])} for frame in read.frames]
        session.flush()
        file_id, frames = row.id, len(row.frames or [])
    for thumb in old:
        _delete(ctx, thumb)
    log.info("figma_file_read", frames=frames, thumbs=len(thumbs), unchanged=read.unchanged)
    return next(view for view in _views(ctx, brand_id) if view.id == file_id)


def _delete(ctx: TenantContext, stored_id: str) -> None:
    try:
        _deps().files.delete(ctx, stored_id)
    except NotFound:
        pass


def remove_file(ctx: TenantContext, file_id: str) -> None:
    """Take the file off the brand's list; the posts added from it stay."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = file_row(session, file_id)
        thumbs = [frame["thumb"] for frame in row.frames or [] if frame.get("thumb")]
        session.delete(row)
    for thumb in thumbs:
        _delete(ctx, thumb)


def added_frames(session, brand_id: str, file_key: str) -> dict[str, Post]:  # noqa: ANN001
    """node id -> the brand's post (not archived) it was added as; the newest wins."""
    found: dict[str, Post] = {}
    for post in session.scalars(select(Post).where(Post.brand_id == brand_id, Post.status != "archived")
                                .order_by(Post.created_at)):
        origin = (post.upload or {}).get("figma") or {}
        if origin.get("file_key") == file_key:
            for node_id in origin.get("nodes") or []:
                found[node_id] = post
    return found


def _views(ctx: TenantContext, brand_id: str) -> list[FigmaFileView]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(FigmaFile).where(FigmaFile.brand_id == brand_id)
                               .order_by(FigmaFile.created_at)).all()
        listed = [(row.id, row.name, row.url, row.page_id, list(row.pages or []), list(row.frames or []), row.read_at,
                   {node_id: FigmaFramePost(id=post.id, title=post.title or "Untitled post",
                                            status=post.status)  # type: ignore[arg-type]
                    for node_id, post in added_frames(session, brand_id, row.file_key).items()}) for row in rows]
    refs = file_refs(ctx, [frame["thumb"] for item in listed for frame in item[5] if frame.get("thumb")])
    return [FigmaFileView(
        id=file_id, brand_id=brand_id, name=name, url=url, page_id=page_id,
        pages=[FigmaPage(id=page["id"], name=page["name"]) for page in pages],
        frames=[FigmaFrame(id=frame["id"], name=frame["name"], section=frame.get("section"), width=frame["width"],
                           height=frame["height"], post_like=bool(frame.get("post_like")),
                           thumbnail=refs.get(frame.get("thumb") or ""), post=added.get(frame["id"]))
                for frame in frames],
        read_at=read_at) for file_id, name, url, page_id, pages, frames, read_at, added in listed]


def brand_posts(ctx: TenantContext, brand_id: str) -> FigmaPosts:
    with tenant_session(ctx) as session:
        _brand_sizes(session, brand_id)               # NotFound for a brand that is not this tenant's
    return FigmaPosts(connection=connections().view(ctx), files=_views(ctx, brand_id))


__all__ = ["add_file", "brand_posts", "read_again", "remove_file"]
