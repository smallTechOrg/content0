"""Frames become posts (A235): each chosen frame is exported from Figma as it is, never redrawn, and saved as a draft
like an uploaded file; several frames make one carousel. "Get the latest from Figma" exports the same frames again.
"""

from __future__ import annotations

import math
from typing import Any

from content0.contracts.figma import FigmaImport, FigmaImported, FigmaImportResult, FigmaPostImport
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.errors import AppError, Conflict, NotFound
from content0.figma.client import FigmaClient
from content0.figma.files import _run, added_frames, file_row, with_client
from content0.logging import get_logger
from content0.posts import upload
from content0.tenancy.context import TenantContext, require_role

log = get_logger(__name__)

TARGET_WIDTH = 1080                # a smaller frame is exported larger, so it is sharp in the feed
MAX_SCALE = 4.0
NOT_DRAWN = "Figma could not export this frame. Open it in Figma, check it is not empty, and try again."
GONE = "This frame is no longer in the list. Refresh the Figma file."


def export_scale(width: int) -> float:
    """1 for a frame at least 1080 px wide, else what brings it there (at most 4)."""
    if width <= 0 or width >= TARGET_WIDTH:
        return 1.0
    return min(MAX_SCALE, math.ceil(TARGET_WIDTH / width * 1000) / 1000)


async def _export(client: FigmaClient, key: str, widths: dict[str, int]) -> dict[str, bytes]:
    """Every frame as PNG, with one call per scale (frames of one file nearly always share it)."""
    by_scale: dict[float, list[str]] = {}
    for node_id, width in widths.items():
        by_scale.setdefault(export_scale(width), []).append(node_id)
    found: dict[str, bytes] = {}
    for scale, ids in by_scale.items():
        found.update(await client.images(key, ids, scale))
    return found


def _files(frames: list[dict[str, Any]], images: dict[str, bytes]) -> list[upload.Incoming]:
    missing = [frame["name"] for frame in frames if frame["id"] not in images]
    if missing:
        raise Conflict("figma_render", NOT_DRAWN if len(frames) == 1 else f"{NOT_DRAWN} ({', '.join(missing)})")
    return [upload.Incoming(name=f"{index:02d}-{_safe(frame['name'])}.png", data=images[frame["id"]], mime="image/png")
            for index, frame in enumerate(frames, start=1)]


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in " -_" else "-" for ch in name).strip()[:80] or "frame"


def import_posts(ctx: TenantContext, body: FigmaImport) -> FigmaImportResult:
    """One draft per entry. An entry that cannot be added says why and the others are still added."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        row = file_row(session, body.file_id)
        brand_id, key = row.brand_id, row.file_key
        source = {"file_key": key, "file_name": row.name, "url": row.url}
        known = {frame["id"]: frame for frame in row.frames or []}
        taken = {node_id: post.title or "Untitled post"
                 for node_id, post in added_frames(session, brand_id, key).items()}
    problems: dict[int, str] = {}
    seen: set[str] = set()
    for index, post in enumerate(body.posts):
        if any(node_id not in known for node_id in post.node_ids):
            problems[index] = GONE
        elif len(set(post.node_ids)) != len(post.node_ids) or seen & set(post.node_ids):
            problems[index] = "The same frame was chosen twice."
        elif already := next((taken[node_id] for node_id in post.node_ids if node_id in taken), None):
            problems[index] = f"Already added as \"{already}\"."
        else:
            seen.update(post.node_ids)
    widths = {node_id: known[node_id]["width"] for node_id in known if node_id in seen}
    images = _run(with_client(ctx, lambda client: _export(client, key, widths))) if widths else {}
    results = []
    for index, post in enumerate(body.posts):
        title = _title(post, known)
        if index in problems:
            results.append(FigmaImported(node_ids=post.node_ids, title=title, error=problems[index]))
            continue
        frames = [known[node_id] for node_id in post.node_ids]
        try:
            post_id = upload.create_post(
                ctx, brand_id=brand_id, files=_files(frames, images), caption=post.caption, title=title,
                channels=list(post.channels), publish_at=post.publish_at,
                figma={**source, "nodes": post.node_ids, "names": [frame["name"] for frame in frames],
                       "widths": [frame["width"] for frame in frames]})
        except AppError as exc:
            results.append(FigmaImported(node_ids=post.node_ids, title=title, error=exc.message))
        else:
            results.append(FigmaImported(node_ids=post.node_ids, title=title, post_id=post_id))
    log.info("figma_posts_added", added=sum(1 for item in results if item.post_id), asked=len(body.posts))
    return FigmaImportResult(results=results)


def _title(post: FigmaPostImport, known: dict[str, dict[str, Any]]) -> str:
    if post.title.strip():
        return post.title.strip()
    line = next((part.strip() for part in post.caption.splitlines() if part.strip()), "")
    if line:
        return line[:90]
    return str((known.get(post.node_ids[0]) or {}).get("name") or "Post from Figma")


def refresh_post(ctx: TenantContext, post_id: str) -> None:
    """Export the post's frames again and replace its files; an approved post returns to draft (A13)."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        origin = (post.upload or {}).get("figma")
        if not origin:
            raise Conflict("conflict", "This post did not come from Figma.")
        if post.status == "published":
            raise Conflict("conflict", "This post is published, so its picture stays as it went out.")
    nodes, names = list(origin["nodes"]), list(origin.get("names") or [])
    widths = list(origin.get("widths") or [])
    frames = [{"id": node_id, "name": names[index] if index < len(names) else "frame",
               "width": widths[index] if index < len(widths) else TARGET_WIDTH} for index, node_id in enumerate(nodes)]
    images = _run(with_client(ctx, lambda client: _export(client, origin["file_key"],
                                                          {frame["id"]: frame["width"] for frame in frames})))
    upload.attach(ctx, post_id, _files(frames, images), replace=True)
