"""Pipeline step ``save``: captions, assets, renditions, exports and the revision.

Files are written first (each ``files.put`` commits on its own); the rows follow in one transaction, so a
post is never left half saved. Files of replaced renditions are deleted after the rows are committed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from content0.agent.state import AssetDraft, PostState
from content0.agent.steps.plan import stored_plan
from content0.contracts.production import CaptionDraft
from content0.db.models import Asset, AssetExport, AssetRendition, Post, PostCaption
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.errors import AppError
from content0.logging import get_logger
from content0.posts.revisions import RevisionKind, record_revision
from content0.tenancy.context import TenantContext

log = get_logger(__name__)


@dataclass
class StoredAsset:
    """The files of one asset draft, already in the file store, as the rows that will point at them."""

    renditions: list[dict[str, Any]] = field(default_factory=list)
    exports: list[dict[str, Any]] = field(default_factory=list)

    def file_ids(self) -> list[str]:
        return [row["png_file_id"] for row in self.renditions] + [row["file_id"] for row in self.exports]


def store_files(ctx: TenantContext, deps: Deps, brand_id: str, asset: AssetDraft) -> StoredAsset:
    """Write the PNGs, the PDF and the video files of a draft. A failed asset has none."""
    stored = StoredAsset()
    if asset.failed:
        return stored
    files = deps.files
    for output in asset.outputs.values():
        size = {"width": output.width, "height": output.height}
        for index, still in enumerate(output.stills):
            report = output.reports[index] if index < len(output.reports) else None
            if report is None:
                continue
            png = files.put(ctx, kind="render_png", data=still.png, ext="png", mime="image/png", brand_id=brand_id,
                            meta=dict(size))
            stored.renditions.append({
                "size_key": output.size_key, "channels": list(output.channels), "width": output.width,
                "height": output.height, "slide_index": index, "png_file_id": png.id,
                "preflight": report.model_dump(mode="json"), "dom": still.dom.model_dump(mode="json"),
            })
        if output.pdf is not None:
            pdf = files.put(ctx, kind="render_pdf", data=output.pdf, ext="pdf", mime="application/pdf",
                            brand_id=brand_id, meta=dict(size))
            stored.exports.append({"size_key": output.size_key, "kind": "pdf", "file_id": pdf.id,
                                   "meta": {"pages": len(output.stills)}})
        video = output.video_files
        if video is not None:
            mp4_size = {"width": video.mp4_size[0], "height": video.mp4_size[1]}
            gif_size = {"width": video.gif_size[0], "height": video.gif_size[1]}
            for kind, file_kind, data, ext, mime, meta, row_meta in (
                ("mp4", "render_mp4", video.mp4, "mp4", "video/mp4", mp4_size, video.meta),
                ("gif", "render_gif", video.gif, "gif", "image/gif", gif_size, {}),
                ("poster", "render_png", video.poster, "png", "image/png", dict(size), {}),
                ("html", "render_html", video.html.encode("utf-8"), "html", "text/html", dict(size), {}),
            ):
                saved = files.put(ctx, kind=file_kind, data=data, ext=ext, mime=mime,  # type: ignore[arg-type]
                                  brand_id=brand_id, meta=meta)
                stored.exports.append({"size_key": output.size_key, "kind": kind, "file_id": saved.id,
                                       "meta": dict(row_meta)})
    return stored


def discard_files(ctx: TenantContext, deps: Deps, file_ids: list[str]) -> None:
    for file_id in dict.fromkeys(file_ids):
        try:
            deps.files.delete(ctx, file_id)
        except AppError:
            continue
        except Exception as exc:  # noqa: BLE001 - an orphan file is not worth failing a saved post
            log.warning("file_not_deleted", error=type(exc).__name__)


def _old_file_ids(row: Asset) -> list[str]:
    return [item.png_file_id for item in row.renditions] + [item.file_id for item in row.exports]


def write_asset(session: Any, post_id: str, row: Asset | None, asset: AssetDraft, stored: StoredAsset, *,
                selected: bool | None) -> tuple[Asset, list[str]]:
    """Create or replace the asset row with its renditions and exports. Returns (row, replaced file ids)."""
    replaced: list[str] = []
    if row is None:
        row = Asset(post_id=post_id, kind=asset.kind, option_index=asset.option_index, selected=bool(selected),
                    mode=asset.mode, spec=asset.spec.model_dump(mode="json"), design_note=asset.note,
                    status=asset.status, error=None, version=1)
        session.add(row)
    else:
        replaced = _old_file_ids(row)
        row.renditions.clear()
        row.exports.clear()
        session.flush()           # the old rows go before rows with the same keys arrive
        row.kind, row.option_index = asset.kind, asset.option_index
        row.mode = asset.mode
        row.spec = asset.spec.model_dump(mode="json")
        row.design_note = asset.note
        row.status = asset.status
        row.version = (row.version or 1) + 1
        if selected is not None:
            row.selected = selected
    row.error = asset.error.model_dump(mode="json", exclude_none=True) if asset.error is not None else None
    session.flush()
    for item in stored.renditions:
        session.add(AssetRendition(asset_id=row.id, **item))
    for item in stored.exports:
        session.add(AssetExport(asset_id=row.id, **item))
    session.flush()
    return row, replaced


def write_captions(session: Any, post: Post, captions: dict[str, CaptionDraft]) -> None:
    """Upsert the captions of the post's channels; captions of channels no longer on the post are deleted."""
    channels = list(post.channels or [])
    rows = {row.channel: row for row in session.scalars(select(PostCaption).where(PostCaption.post_id == post.id))}
    for channel, row in rows.items():
        if channel not in channels:
            session.delete(row)
    for channel, caption in captions.items():
        if channel not in channels:
            continue
        row = rows.get(channel)
        if row is None:
            row = PostCaption(post_id=post.id, channel=channel)
            session.add(row)
        row.text = caption.text
        row.score = caption.score
        row.draft_score = caption.draft_score
        row.review_notes = caption.review_notes
        row.flags = list(dict.fromkeys(caption.flags))


def save_post(ctx: TenantContext, deps: Deps, post: PostState) -> int | None:
    """Persist one produced post and record revision ``generated``. Returns the revision, or None when the
    post no longer exists or there is nothing to save (a post whose every step failed keeps what it had)."""
    if not post.captions and not post.assets:
        return None
    stored = [store_files(ctx, deps, post.request.brand_id, asset) for asset in post.assets]
    replaced: list[str] = []
    try:
        with tenant_session(ctx) as session:
            row = session.get(Post, post.post_id)
            if row is None:
                raise LookupError(post.post_id)
            plan = stored_plan(post)
            row.plan = plan.model_dump(mode="json") if plan is not None else None
            row.format = post.format
            row.brand_version_id = post.bundle.version_id
            if post.first_generation and post.plan is not None and post.plan.title and not (row.revision or 0):
                row.title = post.plan.title
            write_captions(session, row, post.captions)  # type: ignore[arg-type]

            existing = list(session.scalars(
                select(Asset).where(Asset.post_id == row.id).order_by(Asset.option_index, Asset.created_at)))
            reusable: dict[int, Asset] = {}
            for old in existing:
                if old.option_index not in reusable:
                    reusable[old.option_index] = old
            chosen = next((asset.option_index for asset in post.assets if not asset.failed), 0)
            kept: set[str] = set()
            for asset, files in zip(post.assets, stored, strict=True):
                old = reusable.get(asset.option_index)
                if old is not None and old.kind != asset.kind:
                    old = None            # another kind of visual: its history cannot be restored into it
                written, gone = write_asset(session, row.id, old, asset, files,
                                            selected=asset.option_index == chosen)
                kept.add(written.id)
                replaced.extend(gone)
            for old in existing:
                if old.id not in kept:
                    replaced.extend(_old_file_ids(old))
                    session.delete(old)
            session.flush()
            summary = "Generated the post" if not (row.revision or 0) else "Generated again with a new direction"
            revision = record_revision(session, ctx, row.id, "generated", summary)
    except LookupError:
        discard_files(ctx, deps, [file_id for item in stored for file_id in item.file_ids()])
        return None
    except Exception:
        discard_files(ctx, deps, [file_id for item in stored for file_id in item.file_ids()])
        raise
    discard_files(ctx, deps, replaced)
    return revision


def save_asset(ctx: TenantContext, deps: Deps, post_id: str, brand_id: str, assets: list[AssetDraft], *,
               revision: tuple[RevisionKind, str] | None, brand_version_id: str | None = None) -> int:
    """Replace the renditions of existing assets (refine, re-render, restore) and record the revision when
    one is asked for. Returns the post's revision number."""
    stored = [store_files(ctx, deps, brand_id, asset) for asset in assets]
    replaced: list[str] = []
    try:
        with tenant_session(ctx) as session:
            post = session.get(Post, post_id)
            if post is None:
                raise LookupError(post_id)
            if brand_version_id:
                post.brand_version_id = brand_version_id
            for asset, files in zip(assets, stored, strict=True):
                row = session.get(Asset, asset.asset_id) if asset.asset_id else None
                if row is None or row.post_id != post_id:
                    continue
                _written, gone = write_asset(session, post_id, row, asset, files, selected=None)
                replaced.extend(gone)
            number = record_revision(session, ctx, post_id, *revision) if revision else (post.revision or 0)
    except Exception:
        discard_files(ctx, deps, [file_id for item in stored for file_id in item.file_ids()])
        raise
    discard_files(ctx, deps, replaced)
    return number


def release_job(ctx: TenantContext, post_ids: list[str], job_id: str) -> None:
    """A handler sets ``post.job_id`` to null when it ends, whatever the outcome."""
    with tenant_session(ctx) as session:
        for post_id in post_ids:
            post = session.get(Post, post_id)
            if post is not None and post.job_id is not None and (post.job_id == job_id or not job_id):
                post.job_id = None
