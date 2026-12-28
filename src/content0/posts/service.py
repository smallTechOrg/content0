"""Create posts, assemble their detail, edit captions and specs, select an option, and submit the
refine, re-render and "change direction and regenerate" jobs.

Manual edits never call the model. Every write is refused while a job is running on the post, and any
change to the content of an approved post returns it to ``draft`` (A13).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import func, select

from content0.brands import service as brand_service
from content0.channels import CHANNELS, channel_info
from content0.contracts.api import (
    Approval,
    AssetSpecUpdate,
    Caption,
    FileRef,
    PostCreate,
    PostDetail,
    PostFigma,
    PostJob,
    PostOrigin,
    PostPatch,
    PostSummary,
    RegenerateBody,
    Rendition,
    Revision,
    RevisionAsset,
    RevisionCaption,
    RevisionDetail,
    Slide,
    VideoInfo,
)
from content0.contracts.api import Asset as AssetView
from content0.contracts.base import Channel, ErrorInfo
from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import DesignSystem
from content0.contracts.preflight import PreflightReport, PreflightSummary, RuleResult, SpecViolation, summarise
from content0.contracts.production import Direction, Plan, RefineRequest
from content0.contracts.specs import (
    AnimationSpec,
    AnySpec,
    CarouselSpec,
    QuoteVisual,
    Scene,
    SlideSpec,
    VideoSpec,
    slides_of,
    spec_model_for,
)
from content0.db.models import (
    Asset,
    AssetFile,
    AssetRendition,
    AuditEvent,
    Brand,
    BrandVersion,
    Job,
    Post,
    PostCaption,
    PostRevision,
    Publication,
    Reference,
)
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed
from content0.jobs import runner
from content0.llm.client import LLMNotConfigured
from content0.logging import get_logger
from content0.posts.origin import link_origin, origin_of
from content0.posts.revisions import WORKING_MESSAGE, record_revision
from content0.preflight.spec_check import check_spec
from content0.render.export import FFMPEG_MISSING_REASON, ffmpeg_path
from content0.storage.files import StoredFile, to_file_ref
from content0.tenancy.context import TenantContext, has_role, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = get_logger(__name__)

TITLE_CHARS = 80
MAX_CAPTION_CHARS = 20_000
# "#" + letters, digits, "_" with at least one non-digit; not inside a word, an entity or a URL path.
HASHTAG = re.compile(r"(?<![\w&/])#(?=\w*[^\W\d])\w+")
_UNREADABLE_SPEC = ErrorInfo(code="spec_unreadable", message="The stored design of this visual cannot be read.",
                             hint="Regenerate the post.")


# --- small shared helpers -------------------------------------------------------------------------------

def post_row(session: Session, post_id: str) -> Post:
    """The post of this tenant, or ``NotFound`` (also for an id of another tenant)."""
    post = session.get(Post, post_id)
    if post is None:
        raise NotFound("This post does not exist.")
    return post


def is_working(session: Session, ctx: TenantContext, post_id: str) -> bool:
    """A job is queued or running on the post: one whose subject is the post, or the job named by
    ``post.job_id`` (a batch job that produces several posts has the batch as its subject)."""
    if runner.active_job_id(ctx, "post", post_id, session) is not None:
        return True
    job_id = session.scalar(select(Post.job_id).where(Post.id == post_id))
    if not job_id:
        return False
    return session.scalar(select(Job.id).where(Job.id == job_id, Job.status.in_(("queued", "running")))) is not None


ARCHIVED_MESSAGE = "This post is archived. Restore it to change it."


PUBLISHED_MESSAGE = "This post is published, so it stays as it was posted."


def refuse_if_archived(post: Post) -> None:
    """A70: an archived post is read-only until an admin restores it (comments stay allowed, A82).
    A193: a published post is read-only too; "Make a video" or a new post reuses it instead."""
    if post.status == "archived":
        raise Conflict("conflict", ARCHIVED_MESSAGE, hint="Restore it from the archive first.")
    if post.status == "published":
        raise Conflict("conflict", PUBLISHED_MESSAGE, hint="Create a new post to say it again differently.")


def refuse_if_uploaded(post: Post) -> None:
    from content0.posts.upload import refuse_if_uploaded as refuse

    refuse(post)


def refuse_while_working(session: Session, ctx: TenantContext, post_id: str) -> None:
    if is_working(session, ctx, post_id):
        raise Conflict("conflict", WORKING_MESSAGE)


def return_to_draft(session: Session, ctx: TenantContext, post: Post, reason: str) -> bool:
    """A13: a content change withdraws the approval (and cancels a schedule). True when the post was approved."""
    if post.status not in ("approved", "scheduled"):
        return False
    from content0.publishing.service import cancel_pending

    cancel_pending(session, ctx, post.id)
    source = post.status
    post.status = "draft"
    post.approved_by = None
    post.approved_at = None
    post.override_reason = None
    session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.status", subject_type="post",
                           subject_id=post.id, data={"from": source, "to": "draft", "reason": reason}))
    return True


def _asset_row(session: Session, post: Post, asset_id: str) -> Asset:
    asset = session.get(Asset, asset_id)
    if asset is None or asset.post_id != post.id:
        raise NotFound("This visual does not exist.")
    return asset


def _assets_of(session: Session, post_id: str) -> list[Asset]:
    return list(session.scalars(
        select(Asset).where(Asset.post_id == post_id).order_by(Asset.option_index, Asset.created_at)
    ))


def captions_of(session: Session, post: Post) -> list[PostCaption]:
    """The captions of the post's chosen channels, in the post's channel order."""
    order = {channel: index for index, channel in enumerate(post.channels or [])}
    rows = session.scalars(select(PostCaption).where(PostCaption.post_id == post.id)).all()
    return sorted((row for row in rows if row.channel in order), key=lambda row: order[row.channel])


def _require_llm() -> None:
    if not get_deps().settings.llm_configured:
        raise LLMNotConfigured()


def _require_video(requested_format: str) -> None:
    if requested_format == "video" and ffmpeg_path(get_deps().settings) is None:
        raise Conflict("video_unavailable", "Video cannot be made on this machine yet.",
                       hint=FFMPEG_MISSING_REASON)


def _title_from(topic: str) -> str:
    line = " ".join((topic.strip().splitlines() or [""])[0].split())
    return line if len(line) <= TITLE_CHARS else line[:TITLE_CHARS - 1].rstrip() + "…"


def limit_flags(channel: str, text: str) -> list[str]:
    """The platform-limit flags of a caption (``channels.py``): length and number of hashtags."""
    info = channel_info(channel)
    flags: list[str] = []
    if len(text) > info.caption_limit:
        flags.append(f"This caption has {len(text)} characters; {info.label} allows {info.caption_limit}.")
    hashtags = len(HASHTAG.findall(text))
    if info.hashtag_limit is not None and hashtags > info.hashtag_limit:
        flags.append(f"This caption has {hashtags} hashtags; {info.label} allows {info.hashtag_limit}.")
    return flags


def _invalid(issues: list[dict[str, str]]) -> ValidationFailed:
    return ValidationFailed(issues[0]["message"], details={"issues": issues})


def _direction_issues(session: Session, bundle: BrandBundle, direction: Direction,
                      channels: list[str]) -> list[dict[str, str]]:
    """What the direction names that this brand does not have."""
    design, issues = bundle.design, []
    if direction.visual_type and design.allowed_visual(direction.visual_type) is None:
        issues.append({"path": "direction.visual_type",
                       "message": f"This brand has no visual type \"{direction.visual_type}\"."})
    if direction.mode and direction.mode not in design.modes:
        issues.append({"path": "direction.mode", "message": f"This brand has no mode \"{direction.mode}\"."})
    issues.extend(_size_issues(design, direction.sizes, channels, "direction.sizes"))
    wanted = list(dict.fromkeys(direction.reference_ids or []))
    if wanted:
        found = set(session.scalars(
            select(Reference.id).where(Reference.id.in_(wanted), Reference.brand_id == bundle.brand_id)
        ))
        issues.extend({"path": "direction.reference_ids", "message": f"The reference {ref_id} does not exist."}
                      for ref_id in wanted if ref_id not in found)
    return issues


def _size_issues(design: DesignSystem, sizes: dict[Any, str] | None, channels: list[str],
                 path: str) -> list[dict[str, str]]:
    issues = []
    for channel, key in (sizes or {}).items():
        if channel not in channels:
            issues.append({"path": f"{path}.{channel}",
                           "message": f"{CHANNELS[channel].label} is not one of this post's channels."})
        elif design.size(key) is None:
            issues.append({"path": f"{path}.{channel}", "message": f"This brand has no size \"{key}\"."})
    return issues


def _dump_direction(direction: Direction | None) -> dict[str, Any]:
    return (direction or Direction()).model_dump(mode="json", exclude_none=True)


# --- create, regenerate, refine ---------------------------------------------------------------------------

def create_post(ctx: TenantContext, body: PostCreate) -> tuple[str, str]:
    """(post_id, job_id): the row with status ``draft``, then ``produce_post`` is submitted."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        brand = session.get(Brand, body.brand_id)
        if brand is None or brand.archived_at is not None:
            raise NotFound("This brand does not exist.")
    bundle = brand_service.load_bundle(ctx, body.brand_id)
    _require_llm()
    animation = body.format == "animation"          # prompt to animation (P3-B): a video post of its own kind
    _require_video("video" if animation else body.format)
    direction = body.direction or Direction()
    with tenant_session(ctx) as session:
        issues = _direction_issues(session, bundle, direction, list(body.channels))
        if issues:
            raise _invalid(issues)
        post = Post(brand_id=body.brand_id, brand_version_id=bundle.version_id, title=_title_from(body.topic),
                    topic=body.topic, requested_format=body.format,
                    format="image" if body.format == "auto" else "video" if animation else body.format,
                    channels=list(body.channels), direction=_dump_direction(direction), status="draft",
                    created_by=ctx.actor.sub)
        session.add(post)
        session.flush()
        post_id = post.id
        job_id = (runner.enqueue(session, ctx, "produce_animation", {"post_id": post_id}, subject=("post", post_id))
                  if animation else
                  runner.enqueue(session, ctx, "produce_post", {"post_ids": [post_id]}, subject=("post", post_id)))
        post.job_id = job_id
    runner.dispatch(job_id)
    return post_id, job_id


@dataclass(frozen=True)
class NewPost:
    """One post to create from a slot, an idea or a property item (Phase 2): the create body, where it came
    from, and the content pillar it serves."""

    body: PostCreate
    origin: PostOrigin | None = None
    pillar: str | None = None


def create_linked_posts(ctx: TenantContext, items: list[NewPost], *,
                        subject: tuple[str, str] | None = None) -> tuple[list[str], str]:
    """(post_ids, job_id): one ``draft`` row per item, linked to its origin (``posts/origin.py``), and ONE
    ``produce_post`` job for all of them, so the pipeline batches their model calls (agent.md › Weekly
    planning). Every item is validated before any row is written; nothing is created when one is invalid.
    ``subject``: the job's subject, e.g. ``("weekly_batch", id)``; the only post when there is one."""
    require_role(ctx, "editor")
    if not items:
        raise ValidationFailed("There is nothing to produce.")
    _require_llm()
    bundles: dict[str, BrandBundle] = {}
    with tenant_session(ctx) as session:
        for item in items:
            brand = session.get(Brand, item.body.brand_id)
            if brand is None or brand.archived_at is not None:
                raise NotFound("This brand does not exist.")
    for item in items:
        if item.body.brand_id not in bundles:
            bundles[item.body.brand_id] = brand_service.load_bundle(ctx, item.body.brand_id)
        _require_video(item.body.format)
    with tenant_session(ctx) as session:
        rows: list[Post] = []
        for item in items:
            body, bundle = item.body, bundles[item.body.brand_id]
            direction = body.direction or Direction()
            issues = _direction_issues(session, bundle, direction, list(body.channels))
            if issues:
                raise _invalid(issues)
            post = Post(brand_id=body.brand_id, brand_version_id=bundle.version_id, title=_title_from(body.topic),
                        topic=body.topic, requested_format=body.format,
                        format="image" if body.format == "auto" else body.format, channels=list(body.channels),
                        direction=_dump_direction(direction), status="draft", created_by=ctx.actor.sub)
            session.add(post)
            session.flush()
            link_origin(session, post, item.origin, pillar=item.pillar)
            rows.append(post)
        post_ids = [row.id for row in rows]
        if subject is None and len(rows) == 1:
            subject = ("post", post_ids[0])
        job_id = runner.enqueue(session, ctx, "produce_post", {"post_ids": post_ids}, subject=subject)
        for row in rows:
            row.job_id = job_id
    runner.dispatch(job_id)
    return post_ids, job_id


def regenerate(ctx: TenantContext, post_id: str, body: RegenerateBody) -> str:
    """Change the direction (and optionally format and channels) and produce the post again. Returns the
    job id; the pipeline records the new ``generated`` revision."""
    require_role(ctx, "editor")
    if body.channels is not None and len(set(body.channels)) != len(body.channels):
        raise ValidationFailed("channels must not repeat.")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_if_uploaded(post)
        refuse_while_working(session, ctx, post_id)
        brand_id = post.brand_id
        channels = list(body.channels) if body.channels is not None else list(post.channels or [])
        requested = body.format or post.requested_format or "auto"
        if post.requested_format == "animation" and body.format is None:
            requested = "animation"         # an animation is made again as an animation (P3-B)
    bundle = brand_service.load_bundle(ctx, brand_id)
    _require_llm()
    _require_video("video" if requested == "animation" else requested)
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_while_working(session, ctx, post_id)
        issues = _direction_issues(session, bundle, body.direction, channels)
        if issues:
            raise _invalid(issues)
        post.direction = _dump_direction(body.direction)
        post.channels = channels
        post.requested_format = requested
        if requested != "auto":
            post.format = "video" if requested == "animation" else requested
        return_to_draft(session, ctx, post, "regenerate")
        if requested == "animation":
            job_id = runner.enqueue(session, ctx, "produce_animation", {"post_id": post_id}, subject=("post", post_id))
        else:
            job_id = runner.enqueue(session, ctx, "produce_post", {"post_ids": [post_id]},
                                    subject=("post", post_id))
        post.job_id = job_id
    runner.dispatch(job_id)
    return job_id


def submit_refine(ctx: TenantContext, post_id: str, body: RefineRequest) -> str:
    """Validate the target against the post and submit ``refine_post``. Returns the job id."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_while_working(session, ctx, post_id)
        if body.target == "caption" and body.channel not in (post.channels or []):
            raise _invalid([{"path": "channel", "message": "This post has no caption for that channel."}])
        remix = False
        if body.target == "asset":
            refuse_if_uploaded(post)
            remix = _asset_row(session, post, body.asset_id or "").kind == "animation"
        _require_llm()
        return_to_draft(session, ctx, post, "refine")
        if remix:                   # refining an animation remixes it (P3-B)
            instruction = body.instruction.strip() or (body.quick or "")
            job_id = runner.enqueue(session, ctx, "produce_animation",
                                    {"post_id": post_id, "instruction": instruction}, subject=("post", post_id))
            post.job_id = job_id
            runner.dispatch(job_id)
            return job_id
        job_id = runner.enqueue(session, ctx, "refine_post",
                                {"post_id": post_id, "request": body.model_dump(mode="json")},
                                subject=("post", post_id))
        post.job_id = job_id
    runner.dispatch(job_id)
    return job_id


# --- detail assembly ----------------------------------------------------------------------------------------

def file_refs_in(session: Session, file_ids: list[str]) -> dict[str, FileRef]:
    wanted = [file_id for file_id in dict.fromkeys(file_ids) if file_id]
    if not wanted:
        return {}
    rows = session.scalars(select(AssetFile).where(AssetFile.id.in_(wanted))).all()
    return {row.id: to_file_ref(StoredFile(id=row.id, kind=row.kind, mime=row.mime, bytes=row.bytes,
                                           sha256=row.sha256, width=row.width, height=row.height))
            for row in rows}


def asset_file_ids(assets: list[Asset]) -> list[str]:
    ids: list[str] = []
    for asset in assets:
        ids.extend(row.png_file_id for row in asset.renditions)
        ids.extend(row.file_id for row in asset.exports)
    return ids


def read_report(row: AssetRendition) -> PreflightReport:
    try:
        return PreflightReport.model_validate(row.preflight)
    except ValidationError:
        unreadable = RuleResult(rule="preflight", label="Checks", status="fail", severity="fail",
                                message="The stored check results cannot be read. Render this visual again.")
        return PreflightReport(passed=False, results=[unreadable], checked_at=row.updated_at)


def _read_spec(asset: Asset) -> tuple[AnySpec, bool]:
    """The stored spec as its model; a neutral empty spec and False when it cannot be read."""
    try:
        return spec_model_for(asset.kind).model_validate(asset.spec), True
    except (ValidationError, KeyError):
        blank = SlideSpec(headline="", visual=QuoteVisual(type="quote", text=""))
        if asset.kind == "carousel":
            return CarouselSpec(slides=[blank, blank, blank]), False
        if asset.kind == "video":
            return VideoSpec(scenes=[Scene(slide=blank)]), False
        if asset.kind == "animation":
            return AnimationSpec(prompt=""), False
        return blank, False


def _size_labels(version: BrandVersion | None) -> dict[str, str]:
    sizes = (version.design_system or {}).get("sizes") if version is not None else None
    labels: dict[str, str] = {}
    for size in sizes if isinstance(sizes, list) else []:
        if isinstance(size, dict) and size.get("key"):
            labels[str(size["key"])] = str(size.get("label") or size["key"])
    return labels


def rendition_views(asset: Asset, post_channels: list[str], refs: dict[str, FileRef],
                    labels: dict[str, str]) -> list[Rendition]:
    """One ``Rendition`` per rendered size, ordered by the first of the post's channels that uses it."""
    groups: dict[str, list[AssetRendition]] = {}
    for row in sorted(asset.renditions, key=lambda item: item.slide_index):
        groups.setdefault(row.size_key, []).append(row)
    exports = {(row.size_key, row.kind): row for row in asset.exports}
    order = {channel: index for index, channel in enumerate(post_channels)}
    views: list[tuple[int, Rendition]] = []
    for size_key, rows in groups.items():
        slides = [Slide(index=row.slide_index, image=refs[row.png_file_id], preflight=read_report(row))
                  for row in rows if row.png_file_id in refs]
        if not slides:
            continue
        channels = [channel for channel in dict.fromkeys(c for row in rows for c in (row.channels or []))
                    if channel in CHANNELS]
        video = None
        mp4, gif, poster = (exports.get((size_key, kind)) for kind in ("mp4", "gif", "poster"))
        if mp4 and gif and poster and all(row.file_id in refs for row in (mp4, gif, poster)):
            meta = mp4.meta or {}
            video = VideoInfo(mp4=refs[mp4.file_id], gif=refs[gif.file_id], poster=refs[poster.file_id],
                              duration_ms=int(meta.get("duration_ms") or 0), fps=int(meta.get("fps") or 0),
                              motion_source=meta.get("motion_source") if meta.get("motion_source") in (
                                  "llm", "brand", "animation", "upload") else "preset",
                              notes=[str(note) for note in (meta.get("notes") or [])])
        pdf = exports.get((size_key, "pdf"))
        views.append((
            min((order.get(channel, 99) for channel in channels), default=99),
            Rendition(size_key=size_key, label=labels.get(size_key, size_key), width=rows[0].width,
                      height=rows[0].height, channels=channels, slides=slides, video=video,  # type: ignore[arg-type]
                      pdf=refs.get(pdf.file_id) if pdf is not None else None,
                      preflight=summarise([slide.preflight for slide in slides])),
        ))
    return [view for _, view in sorted(views, key=lambda item: item[0])]


def _asset_view(asset: Asset, post_channels: list[str], refs: dict[str, FileRef],
                labels: dict[str, str]) -> AssetView:
    spec, readable = _read_spec(asset)
    error = None
    if isinstance(asset.error, dict) and asset.error.get("code") and asset.error.get("message"):
        error = ErrorInfo(code=str(asset.error["code"]), message=str(asset.error["message"]),
                          hint=asset.error.get("hint") or None)
    status = asset.status if asset.status in ("ready", "flagged", "failed") else "failed"
    if not readable:
        status, error = "failed", error or _UNREADABLE_SPEC
    return AssetView(id=asset.id, kind=asset.kind, option_index=asset.option_index,  # type: ignore[arg-type]
                     selected=bool(asset.selected), mode=asset.mode or "", spec=spec,
                     design_note=asset.design_note or "", status=status, error=error,  # type: ignore[arg-type]
                     version=asset.version or 1, renditions=rendition_views(asset, post_channels, refs, labels))


def _caption_view(row: PostCaption) -> Caption:
    return Caption(channel=row.channel, text=row.text, chars=len(row.text),  # type: ignore[arg-type]
                   limit=channel_info(row.channel).caption_limit, score=row.score, draft_score=row.draft_score,
                   review_notes=row.review_notes or "", flags=[str(flag) for flag in (row.flags or [])])


def _summary_fields(session: Session, ctx: TenantContext, post: Post, selected: AssetView | None,
                    captions: list[PostCaption], working: bool) -> dict[str, Any]:
    brand = session.get(Brand, post.brand_id)
    reports = [slide.preflight for rendition in selected.renditions for slide in rendition.slides] if selected else []
    thumbnail = selected.renditions[0].slides[0].image if selected and selected.renditions else None
    preflight: PreflightSummary | None = summarise(reports) if reports else None
    return {
        "id": post.id, "brand_id": post.brand_id, "brand_name": brand.name if brand is not None else "",
        "title": post.title, "topic": post.topic, "format": post.format,
        "channels": [channel for channel in (post.channels or []) if channel in CHANNELS], "status": post.status,
        "thumbnail": thumbnail, "preflight": preflight,
        "flags_count": sum(len(row.flags or []) for row in captions), "working": working,
        "origin": origin_of(post), "uploaded": True if post.upload else None,
        "created_at": post.created_at, "updated_at": post.updated_at,
    }


def post_summary(session: Session, ctx: TenantContext, post: Post) -> PostSummary:
    """The library row of a post: only the selected asset is assembled."""
    channels = list(post.channels or [])
    selected_row = session.scalar(
        select(Asset).where(Asset.post_id == post.id, Asset.selected.is_(True)).order_by(Asset.option_index).limit(1)
    )
    selected = None
    if selected_row is not None:
        refs = file_refs_in(session, asset_file_ids([selected_row]))
        selected = _asset_view(selected_row, channels, refs, {})
    captions = captions_of(session, post)
    return PostSummary(**_summary_fields(session, ctx, post, selected, captions, is_working(session, ctx, post.id)))


def post_detail(session: Session, ctx: TenantContext, post: Post) -> PostDetail:
    from content0.posts import status as status_rules

    channels = list(post.channels or [])
    version = session.get(BrandVersion, post.brand_version_id) if post.brand_version_id else None
    asset_rows = _assets_of(session, post.id)
    refs = file_refs_in(session, asset_file_ids(asset_rows))
    labels = _size_labels(version)
    assets = [_asset_view(row, channels, refs, labels) for row in asset_rows]
    selected = next((asset for asset in assets if asset.selected), None)
    captions = captions_of(session, post)

    active_id = runner.active_job_id(ctx, "post", post.id, session)
    job_row = session.get(Job, active_id or post.job_id) if (active_id or post.job_id) else None
    job = PostJob(id=job_row.id, kind=job_row.kind, status=job_row.status) if job_row is not None else None  # type: ignore[arg-type]
    if active_id is None and job_row is not None and job_row.status in ("queued", "running"):
        active_id = job_row.id                  # a batch job producing this post among others

    try:
        direction = Direction.model_validate(post.direction or {})
    except ValidationError:
        direction = Direction()
    try:
        plan = Plan.model_validate(post.plan) if post.plan else None
    except ValidationError:
        plan = None
    approval = None
    if post.status in ("approved", "scheduled", "published") and post.approved_at is not None:
        approval = Approval(by=post.approved_by or "", at=post.approved_at,
                            override_reason=post.override_reason or None)
    return PostDetail(
        **_summary_fields(session, ctx, post, selected, captions, active_id is not None),
        direction=direction, plan=plan, captions=[_caption_view(row) for row in captions], assets=assets,
        job=job, brand_version=version.number if version is not None else 0, revision=post.revision or 0,
        allowed_transitions=status_rules.allowed(session, ctx, post, working=active_id is not None),
        approval=approval, figma=_figma_of(post), publish_at=planned_at(post),
    )


def planned_at(post: Post) -> dt.datetime | None:
    from content0.posts.upload import publish_at

    return publish_at(post)


def _figma_of(post: Post) -> PostFigma | None:
    origin = (post.upload or {}).get("figma")
    if not origin:
        return None
    return PostFigma(file_name=str(origin.get("file_name") or "Figma"), url=str(origin.get("url") or ""),
                     frames=[str(name) for name in origin.get("names") or []])


def get_post(ctx: TenantContext, post_id: str) -> PostDetail:
    with tenant_session(ctx) as session:
        return post_detail(session, ctx, post_row(session, post_id))


# --- edits ------------------------------------------------------------------------------------------------------

def update_post(ctx: TenantContext, post_id: str, body: PostPatch) -> PostDetail:
    """Rename a post. The title is a label, not content: no revision, the approval stays."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_while_working(session, ctx, post_id)
        if body.title is not None:
            title = " ".join(body.title.split())
            if not title:
                raise ValidationFailed("Give the post a title.")
            post.title = title
    return get_post(ctx, post_id)


def delete_post(ctx: TenantContext, post_id: str) -> None:
    """Editors delete their own drafts; admins delete any post. Its rendered files go with it."""
    from content0.publishing.handoff import may_be_held
    from content0.publishing.service import release

    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        if not has_role(ctx, "admin") and (post.created_by != ctx.actor.sub or post.status != "draft"):
            raise Forbidden("Only an admin can delete this post. Editors delete their own drafts.")
        refuse_while_working(session, ctx, post_id)
        held = [row.id for row in session.scalars(select(Publication).where(Publication.post_id == post_id))
                if row.status != "published" and may_be_held(row)]
    for publication_id in held:                 # A237: off Zernio's schedule first, or nothing could cancel it later
        release(ctx, publication_id)
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        if any(may_be_held(row) for row in session.scalars(select(Publication).where(
                Publication.post_id == post_id, Publication.status != "published"))):
            raise Conflict("conflict", "This post is being handed to Zernio right now. Try again in a minute.")
        file_ids = list(dict.fromkeys(asset_file_ids(_assets_of(session, post_id))))
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.deleted", subject_type="post",
                               subject_id=post_id, data={"title": post.title, "status": post.status}))
        session.delete(post)
    files = get_deps().files
    for file_id in file_ids:
        try:
            files.delete(ctx, file_id)
        except AppError:
            continue


def set_caption(ctx: TenantContext, post_id: str, channel: Channel, text: str) -> PostDetail:
    """Save the text exactly as typed, recompute the platform-limit flags, record revision ``edit``."""
    require_role(ctx, "editor")
    if not text.strip():
        raise ValidationFailed("A caption cannot be empty.")
    if len(text) > MAX_CAPTION_CHARS:
        raise ValidationFailed(f"A caption can have at most {MAX_CAPTION_CHARS} characters.")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        if channel not in (post.channels or []):
            raise NotFound("This post has no caption for that channel.")
        refuse_while_working(session, ctx, post_id)
        caption = session.scalar(
            select(PostCaption).where(PostCaption.post_id == post_id, PostCaption.channel == channel)
        )
        if caption is None:
            caption = PostCaption(post_id=post_id, channel=channel, text="", flags=[])
            session.add(caption)
        if caption.text != text:
            caption.text = text
            caption.flags = limit_flags(channel, text)
            return_to_draft(session, ctx, post, "caption_edit")
            record_revision(session, ctx, post_id, "edit", f"Edited the {channel_info(channel).label} caption")
    return get_post(ctx, post_id)


def _source_texts(session: Session, post: Post) -> list[str]:
    """Where numbers on the visual may come from: topic, captions, direction text, the plan's facts."""
    texts = [post.topic, *(row.text for row in captions_of(session, post))]
    direction = post.direction or {}
    texts.extend(str(direction[key]) for key in ("angle", "notes", "source", "basis", "series_label")
                 if direction.get(key))
    plan = post.plan or {}
    texts.extend(str(plan[key]) for key in ("key_message", "angle") if plan.get(key))
    for fact in plan.get("facts") or []:
        if isinstance(fact, dict):
            texts.extend(str(fact[key]) for key in ("title", "text") if fact.get(key))
    return [text for text in texts if text]


def _checked_update(session: Session, post: Post, asset: Asset, body: AssetSpecUpdate,
                    bundle: BrandBundle) -> AnySpec:
    """The spec the edit leads to. ``ValidationFailed`` with ``details.issues`` when it is structurally
    invalid: the wrong kind of spec, a visual type, mode or size the brand does not have."""
    if body.spec is None and body.mode is None and body.sizes is None:
        raise _invalid([{"path": "", "message": "Nothing to change: give a spec, a mode or sizes."}])
    design, issues = bundle.design, []
    spec: AnySpec | None = body.spec
    if spec is not None:
        if not isinstance(spec, spec_model_for(asset.kind)):
            issues.append({"path": "spec", "message": f"This visual is a {asset.kind}; the spec has another shape."})
        else:
            for index, slide in enumerate(slides_of(spec)):
                if design.allowed_visual(slide.visual.type) is None:
                    issues.append({"path": f"spec.{index}.visual.type",
                                   "message": f"This brand has no visual type \"{slide.visual.type}\"."})
    if body.mode is not None and body.mode not in design.modes:
        issues.append({"path": "mode", "message": f"This brand has no mode \"{body.mode}\"."})
    issues.extend(_size_issues(design, body.sizes, list(post.channels or []), "sizes"))
    if issues:
        raise _invalid(issues)
    if spec is None:
        spec, readable = _read_spec(asset)
        if not readable:
            raise _invalid([{"path": "spec", "message": _UNREADABLE_SPEC.message}])
    return spec


def check_asset_spec(ctx: TenantContext, post_id: str, asset_id: str,
                     body: AssetSpecUpdate) -> list[SpecViolation]:
    """The brand rules the edited spec would break (no save, no render)."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        asset = _asset_row(session, post, asset_id)
        bundle = brand_service.load_bundle(ctx, post.brand_id)
        spec = _checked_update(session, post, asset, body, bundle)
        return check_spec(bundle, spec, _source_texts(session, post))


def set_asset_spec(ctx: TenantContext, post_id: str, asset_id: str, body: AssetSpecUpdate) -> str:
    """Schema-validates, saves, submits ``render_post``. Returns the job id.

    Brand-rule violations do not block: the render is checked and flagged. The handler records the
    ``rerender`` revision once the files exist."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_if_uploaded(post)
        asset = _asset_row(session, post, asset_id)
        refuse_while_working(session, ctx, post_id)
        bundle = brand_service.load_bundle(ctx, post.brand_id)
        spec = _checked_update(session, post, asset, body, bundle)
        if body.spec is not None:
            asset.spec = spec.model_dump(mode="json")
        if body.mode is not None:
            asset.mode = body.mode
        if body.sizes is not None:
            direction = dict(post.direction or {})
            direction["sizes"] = {**(direction.get("sizes") or {}), **body.sizes}
            post.direction = direction
        return_to_draft(session, ctx, post, "spec_edit")
        if asset.kind == "animation":       # an edited animation is checked and exported again, no model
            job_id = runner.enqueue(session, ctx, "produce_animation", {"post_id": post_id, "model": False},
                                    subject=("post", post_id))
        else:
            job_id = runner.enqueue(session, ctx, "render_post", {"post_id": post_id, "asset_id": asset_id},
                                    subject=("post", post_id))
        post.job_id = job_id
    runner.dispatch(job_id)
    return job_id


def select_asset(ctx: TenantContext, post_id: str, asset_id: str) -> PostDetail:
    """Make one option the selected visual. A change is content: revision ``edit``, approval withdrawn."""
    require_role(ctx, "editor")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        chosen = _asset_row(session, post, asset_id)
        refuse_while_working(session, ctx, post_id)
        if not chosen.selected:
            for asset in _assets_of(session, post_id):
                asset.selected = asset.id == asset_id
            return_to_draft(session, ctx, post, "option_select")
            record_revision(session, ctx, post_id, "edit", f"Selected design option {chosen.option_index + 1}")
    return get_post(ctx, post_id)


# --- history ----------------------------------------------------------------------------------------------------

def list_revisions(ctx: TenantContext, post_id: str, limit: int = 20, offset: int = 0) -> tuple[list[Revision], int]:
    """Newest first."""
    with tenant_session(ctx) as session:
        post_row(session, post_id)
        total = session.scalar(select(func.count()).select_from(PostRevision)
                               .where(PostRevision.post_id == post_id)) or 0
        rows = session.scalars(
            select(PostRevision).where(PostRevision.post_id == post_id)
            .order_by(PostRevision.number.desc()).limit(limit).offset(offset)
        ).all()
        return [Revision(number=row.number, kind=row.kind, summary=row.summary, created_by=row.created_by,
                         created_at=row.created_at) for row in rows], total


def get_revision(ctx: TenantContext, post_id: str, number: int) -> RevisionDetail:
    with tenant_session(ctx) as session:
        post_row(session, post_id)
        row = session.scalar(
            select(PostRevision).where(PostRevision.post_id == post_id, PostRevision.number == number)
        )
        if row is None:
            raise NotFound("This revision does not exist.")
        snapshot = row.snapshot or {}
        captions = [RevisionCaption(channel=item["channel"], text=str(item.get("text", "")))
                    for item in snapshot.get("captions", [])
                    if isinstance(item, dict) and item.get("channel") in CHANNELS]
        assets: list[RevisionAsset] = []
        for item in snapshot.get("assets", []):
            try:
                spec = spec_model_for(str(item.get("kind"))).model_validate(item.get("spec"))
            except (ValidationError, KeyError, AttributeError):
                continue
            assets.append(RevisionAsset(id=str(item.get("id", "")), mode=str(item.get("mode") or ""), spec=spec))
        return RevisionDetail(number=row.number, kind=row.kind, summary=row.summary, captions=captions,
                              assets=assets)
