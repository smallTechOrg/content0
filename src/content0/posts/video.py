"""Creative video (Phase 3, P3-B): any image or carousel post becomes a motion video, the editor's live preview
and its variants, and the extra platform sizes a video is exported at.

No LLM is called here: the brand motion is written by code from the design system's motion tokens.
"""

from __future__ import annotations

import base64
import re

from pydantic import Field
from sqlalchemy import select

from content0.brands import service as brand_service
from content0.contracts.api import PostCreated
from content0.contracts.base import ApiModel
from content0.contracts.brand import BrandBundle
from content0.contracts.specs import AnimationSpec, CarouselSpec, Motion, Scene, SlideSpec, VideoSpec
from content0.db.models import Asset, Post, PostCaption
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import NotFound, ValidationFailed
from content0.jobs import runner
from content0.posts.service import (
    _require_video,
    post_row,
    refuse_if_archived,
    refuse_if_uploaded,
    refuse_while_working,
    return_to_draft,
)
from content0.render.animation import build_animation_page
from content0.render.document import RENDER_ORIGIN, VideoPlan, build_page, resolve_size, used_file_ids
from content0.render.motion import preset_motion
from content0.render.video import build_timeline
from content0.tenancy.context import TenantContext, require_role

MAX_SCENES = 5
DEFAULT_HOLD_MS = 2500
_LOGO_MIMES = {"svg": "image/svg+xml", "png": "image/png"}
# Three contrasting looks for "Make 3 variants": the brand's own first, then two others.
_LOOKS: tuple[tuple[str, str], ...] = (("rise", "fade"), ("wipe", "slide"), ("scale", "wipe"), ("fade", "slide"))


class VideoPreviewRequest(ApiModel):
    spec: VideoSpec | None = None          # unsaved edits; the stored spec when left out
    speed: float | None = Field(default=None, ge=0.5, le=2.0)     # a custom animation's unsaved speed
    size_key: str | None = None


class AnimationVariant(ApiModel):
    post_id: str
    job_id: str
    label: str


class AnimationVariants(ApiModel):
    items: list[AnimationVariant]


_TAKES = (("Variant 1", "Take a clearly different visual idea for the same message (another metaphor or chart)."),
          ("Variant 2", "Take a calmer, more minimal approach: fewer elements, more space, slower motion."),
          ("Variant 3", "Take a bolder approach: one large element, stronger motion, a single highlight."))


class VideoPreview(ApiModel):
    html: str
    width: int
    height: int
    duration_ms: int
    style: str
    transition: str
    speed: float
    label: str = ""


class VideoVariants(ApiModel):
    items: list[VideoPreview]


class ExportSizesUpdate(ApiModel):
    size_keys: list[str] = Field(min_length=1, max_length=12)


def scenes_from(spec: SlideSpec | CarouselSpec | VideoSpec) -> list[Scene]:
    """One scene per slide. A carousel longer than five slides keeps its first four and its last (the
    conclusion), A08."""
    if isinstance(spec, VideoSpec):
        return list(spec.scenes)
    slides = list(spec.slides) if isinstance(spec, CarouselSpec) else [spec]
    if len(slides) > MAX_SCENES:
        slides = [*slides[: MAX_SCENES - 1], slides[-1]]
    return [Scene(slide=slide, hold_ms=DEFAULT_HOLD_MS) for slide in slides]


def _selected_asset(session, post_id: str) -> Asset:  # type: ignore[no-untyped-def]
    rows = list(session.scalars(select(Asset).where(Asset.post_id == post_id)
                                .order_by(Asset.option_index, Asset.created_at)))
    asset = next((row for row in rows if row.selected), rows[0] if rows else None)
    if asset is None:
        raise ValidationFailed("This post has no visual yet.", hint="Wait for the post to finish, then try again.")
    return asset


def animate_post(ctx: TenantContext, post_id: str) -> PostCreated:
    """A new draft video post from an image or carousel post: the same brand, channels, topic, direction
    and captions; one scene per slide; the brand's motion. Rendering and export run as ``render_post``."""
    require_role(ctx, "editor")
    _require_video("video")
    with tenant_session(ctx) as session:
        source = post_row(session, post_id)
        refuse_if_uploaded(source)
        if source.format == "video":
            raise ValidationFailed("This post is already a video.", hint="Open it in the video editor instead.")
        asset = _selected_asset(session, post_id)
        try:
            kind_spec = CarouselSpec.model_validate(asset.spec) if asset.kind == "carousel" \
                else SlideSpec.model_validate(asset.spec)
        except Exception as exc:  # noqa: BLE001
            raise ValidationFailed("The design of this post cannot be read.", hint="Regenerate the post.") from exc
        spec = VideoSpec(scenes=scenes_from(kind_spec), motion=Motion(source="brand"))
        post = Post(brand_id=source.brand_id, brand_version_id=source.brand_version_id,
                    title=f"{source.title} (video)"[:300], topic=source.topic, requested_format="video",
                    format="video", channels=list(source.channels or []), direction=dict(source.direction or {}),
                    plan=source.plan, status="draft", created_by=ctx.actor.sub, pillar=source.pillar)
        session.add(post)
        session.flush()
        for caption in session.scalars(select(PostCaption).where(PostCaption.post_id == post_id)):
            session.add(PostCaption(post_id=post.id, channel=caption.channel, text=caption.text,
                                    score=caption.score, draft_score=caption.draft_score,
                                    review_notes=caption.review_notes, flags=list(caption.flags or [])))
        video = Asset(post_id=post.id, kind="video", option_index=0, selected=True, mode=asset.mode or "",
                      spec=spec.model_dump(mode="json"),
                      design_note=f"Animated from the {asset.kind} of \"{source.title}\" with the brand's motion.",
                      status="ready")
        session.add(video)
        session.flush()
        new_id, asset_id = post.id, video.id
        job_id = runner.enqueue(session, ctx, "render_post", {"post_id": new_id, "asset_id": asset_id},
                                subject=("post", new_id))
        post.job_id = job_id
    runner.dispatch(job_id)
    return PostCreated(post_id=new_id, job_id=job_id)


def _asset_of(ctx: TenantContext, post_id: str, asset_id: str) -> tuple[Post, Asset]:
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_uploaded(post)
        asset = session.get(Asset, asset_id)
        if asset is None or asset.post_id != post.id:
            raise NotFound("This visual does not exist.")
        session.expunge(post)
        session.expunge(asset)
    return post, asset


def _video_spec(ctx: TenantContext, post_id: str, asset_id: str) -> tuple[Post, Asset, VideoSpec, BrandBundle]:
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        asset = session.get(Asset, asset_id)
        if asset is None or asset.post_id != post.id:
            raise NotFound("This visual does not exist.")
        if asset.kind != "video":
            raise ValidationFailed("This visual is not a video.")
        spec = VideoSpec.model_validate(asset.spec)
        session.expunge(post)
        session.expunge(asset)
    return post, asset, spec, brand_service.load_bundle(ctx, post.brand_id)


def _inline_files(ctx: TenantContext, bundle: BrandBundle, html: str) -> str:
    """The page as the browser can play it on its own: every font and logo it asks for as a data URI."""
    files = get_deps().files
    fonts, logos = used_file_ids(bundle)

    def data_uri(match: re.Match[str]) -> str:
        kind, file_id = match.group(1), match.group(2)
        if kind == "font" and file_id in fonts:
            mime = "font/ttf"
        elif kind == "logo" and file_id in logos:
            mime = _LOGO_MIMES.get(logos[file_id].format, "application/octet-stream")
        else:
            return "data:,"
        try:
            data = files.read(ctx, file_id)
        except Exception:  # noqa: BLE001 - a missing file is not served, as in the renderer
            return "data:,"
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    return re.sub(re.escape(RENDER_ORIGIN) + r"/(font|logo)/([A-Za-z0-9_-]+)", data_uri, html)


def _preview(ctx: TenantContext, bundle: BrandBundle, spec: VideoSpec, size_key: str, mode: str | None,
             label: str = "") -> VideoPreview:
    tokens = bundle.design.motion
    timeline = build_timeline(spec, max_ms=int(get_deps().settings.video_max_seconds * 1000))
    css = spec.motion.css if spec.motion.source == "llm" and spec.motion.css.strip() else preset_motion(spec, tokens)
    transition = spec.transition or tokens.transition
    html = build_page(bundle, [scene.slide for scene in spec.scenes], size_key, mode, video=VideoPlan(
        timeline=timeline, motion_css=css, transition=transition, count_up=tokens.count_up,
        speed=float(spec.speed)))
    size = resolve_size(bundle.design, size_key)
    return VideoPreview(html=_inline_files(ctx, bundle, html), width=size.width, height=size.height,
                        duration_ms=round(timeline.total_ms / float(spec.speed)), style=spec.style or tokens.style,
                        transition=transition, speed=float(spec.speed), label=label)


def _size_key(bundle: BrandBundle, wanted: str | None) -> str:
    design = bundle.design
    if wanted and any(size.key == wanted for size in design.sizes):
        return wanted
    return design.default_size or (design.sizes[0].key if design.sizes else "")


def video_preview(ctx: TenantContext, post_id: str, asset_id: str, body: VideoPreviewRequest) -> VideoPreview:
    """The video's page for the live preview (fonts and logos inlined), from the stored or an edited spec."""
    require_role(ctx, "viewer")
    post, row = _asset_of(ctx, post_id, asset_id)
    if row.kind == "animation":
        bundle = brand_service.load_bundle(ctx, post.brand_id)
        spec = AnimationSpec.model_validate(row.spec)
        if body.speed is not None:
            spec = spec.model_copy(update={"speed": body.speed})
        size_key = _size_key(bundle, body.size_key)
        size = resolve_size(bundle.design, size_key)
        html = build_animation_page(bundle, spec, size_key, row.mode or None)
        return VideoPreview(html=_inline_files(ctx, bundle, html), width=size.width, height=size.height,
                            duration_ms=round(spec.loop_ms / spec.speed), style="custom", transition="loop",
                            speed=spec.speed, label=spec.title)
    _post, asset, stored, bundle = _video_spec(ctx, post_id, asset_id)
    return _preview(ctx, bundle, body.spec or stored, _size_key(bundle, body.size_key), asset.mode or None)


def animation_variants(ctx: TenantContext, post_id: str) -> AnimationVariants:
    """Three new takes of a custom animation, each its own draft post with its own checks (the editor shows
    them side by side as they finish)."""
    require_role(ctx, "editor")
    from content0.contracts.api import PostCreate
    from content0.contracts.production import Direction
    from content0.posts.service import create_post

    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        if post.requested_format != "animation":
            raise ValidationFailed("Only a custom animation has variants of this kind.",
                                   hint="For a brand-motion video, use the looks in the editor.")
        brand_id, topic, channels = post.brand_id, post.topic, list(post.channels or [])
        direction = Direction.model_validate(post.direction or {})
    items: list[AnimationVariant] = []
    for label, hint in _TAKES:
        notes = "\n".join(part for part in (direction.notes or "", hint) if part)
        made_id, job_id = create_post(ctx, PostCreate(
            brand_id=brand_id, topic=topic, channels=channels, format="animation",  # type: ignore[arg-type]
            direction=direction.model_copy(update={"notes": notes[:2000]})))
        items.append(AnimationVariant(post_id=made_id, job_id=job_id, label=label))
    return AnimationVariants(items=items)


def video_variants(ctx: TenantContext, post_id: str, asset_id: str, body: VideoPreviewRequest) -> VideoVariants:
    """Three looks side by side: the brand's motion and two contrasting ones (style and scene transition).
    Choosing one saves its ``style`` and ``transition`` in the spec (the editor's save)."""
    require_role(ctx, "editor")
    _post, asset, stored, bundle = _video_spec(ctx, post_id, asset_id)
    spec = body.spec or stored
    tokens = bundle.design.motion
    first = (spec.style or tokens.style, spec.transition or tokens.transition)
    looks = [first, *[look for look in _LOOKS if look != first]][:3]
    size_key = _size_key(bundle, body.size_key)
    labels = ("Current", "Variant 2", "Variant 3")
    return VideoVariants(items=[
        _preview(ctx, bundle, spec.model_copy(update={"style": style, "transition": transition}), size_key,
                 asset.mode or None, label=f"{label}: {style}, {transition}")
        for label, (style, transition) in zip(labels, looks, strict=False)
    ])


def set_export_sizes(ctx: TenantContext, post_id: str, asset_id: str, body: ExportSizesUpdate) -> str:
    """The platform sizes a video is exported at, besides its channels' sizes; renders it again. Returns the
    job id."""
    require_role(ctx, "editor")
    post, row = _asset_of(ctx, post_id, asset_id)
    if row.kind not in ("video", "animation"):
        raise ValidationFailed("This visual is not a video.")
    bundle = brand_service.load_bundle(ctx, post.brand_id)
    known = {size.key for size in bundle.design.sizes}
    unknown = [key for key in body.size_keys if key not in known]
    if unknown:
        raise ValidationFailed(f"This brand has no size {', '.join(unknown)}.")
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        refuse_if_archived(post)
        refuse_while_working(session, ctx, post_id)
        direction = dict(post.direction or {})
        direction["export_sizes"] = list(dict.fromkeys(body.size_keys))
        post.direction = direction
        return_to_draft(session, ctx, post, "spec_edit")
        if row.kind == "animation":
            job_id = runner.enqueue(session, ctx, "produce_animation", {"post_id": post_id, "model": False},
                                    subject=("post", post_id))
        else:
            job_id = runner.enqueue(session, ctx, "render_post", {"post_id": post_id, "asset_id": asset_id},
                                    subject=("post", post_id))
        post.job_id = job_id
    runner.dispatch(job_id)
    return job_id
