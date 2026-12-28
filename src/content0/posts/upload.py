"""P4-U: content made elsewhere (in Claude, a design tool, a phone) uploaded as a post.

A person (or Claude through MCP) hands over finished files and the caption; they become a post with an asset of the
usual kind, so review, approval, the calendar slot, the pack and publishing work unchanged (A202):

- one image -> an image post; two to ten images, or a PDF (with or without images) -> a carousel; one MP4 -> a video;
- images are stored as PNG; a carousel gets a PDF for LinkedIn (the uploaded one, else built from the images); a
  video gets a poster frame and a GIF from ffmpeg;
- nothing is rendered again. The checks that apply to finished files run as warnings, never failures: size or ratio
  per channel (the brand's sizes and the platform's usual ones), slides of one size, the channel's number of images,
  caption length and hashtags (A203);
- the visual of an uploaded post is replaced by uploading again (``attach``), never by the model or the renderer:
  regenerate, refine of the visual, the spec editor, "Make a video" and the video editor refuse it (A204).
"""

from __future__ import annotations

import base64
import datetime as dt
import io
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageDraw, UnidentifiedImageError
from pypdf import PdfReader
from sqlalchemy import select

from content0.channels import CHANNELS, channel_info
from content0.clock import utc_now
from content0.contracts.preflight import PreflightReport, RuleResult
from content0.contracts.specs import CarouselSpec, QuoteVisual, Scene, SlideSpec, VideoSpec
from content0.db.models import (
    Asset,
    AssetExport,
    AssetRendition,
    AuditEvent,
    Brand,
    BrandVersion,
    CalendarSlot,
    Post,
    PostCaption,
)
from content0.db.session import tenant_session
from content0.errors import Conflict, NotFound, ValidationFailed
from content0.logging import get_logger
from content0.posts.pack import HASHTAG
from content0.tenancy.context import TenantContext, require_role

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from content0.storage.files import FileStore

log = get_logger(__name__)

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_VIDEO_BYTES = 200 * 1024 * 1024
MAX_IMAGES = 10
MIN_SIDE = 320
RATIO_TOLERANCE = 0.03
UPLOADED = "This post was uploaded, so its visual is the files you gave. Upload new files to replace them."
# The ratios each platform takes as a single image or slide (width / height), besides the brand's own sizes.
PLATFORM_RATIOS: dict[str, list[tuple[str, float]]] = {
    "linkedin": [("1:1", 1.0), ("4:5", 0.8), ("1.91:1", 1.91), ("9:16", 9 / 16)],
    "x": [("16:9", 16 / 9), ("1:1", 1.0), ("4:5", 0.8)],
    "instagram": [("1:1", 1.0), ("4:5", 0.8), ("1.91:1", 1.91), ("9:16", 9 / 16)],
}


@dataclass
class Incoming:
    """One file as it arrived: its name, bytes and the type the sender said (may be empty)."""

    name: str
    data: bytes
    mime: str = ""


@dataclass
class _Image:
    png: bytes
    width: int
    height: int


@dataclass
class _Parsed:
    kind: str                         # image | carousel | video
    images: list[_Image]
    pdf: bytes | None = None
    pdf_pages: int = 0
    video: bytes | None = None


# --- reading the files -------------------------------------------------------------------------------------------

def _sniff(item: Incoming) -> str:
    head = item.data[:16]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[4:8] == b"ftyp":
        return "video"
    return "image"


def _image(item: Incoming) -> _Image:
    if len(item.data) > MAX_IMAGE_BYTES:
        raise ValidationFailed(f"{item.name} is larger than 20 MB.")
    try:
        with Image.open(io.BytesIO(item.data)) as opened:
            opened.load()
            frame = opened.convert("RGBA") if opened.mode in ("RGBA", "LA", "P") else opened.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationFailed(f"{item.name} is not an image, a PDF or an MP4 video.",
                               hint="Upload PNG, JPEG or WebP images, a PDF, or one MP4.") from exc
    if min(frame.size) < MIN_SIDE:
        raise ValidationFailed(f"{item.name} is {frame.width} × {frame.height} px; each side needs at least "
                               f"{MIN_SIDE} px.")
    out = io.BytesIO()
    frame.save(out, format="PNG", optimize=True)
    return _Image(png=out.getvalue(), width=frame.width, height=frame.height)


def _pdf_pages(item: Incoming) -> int:
    if len(item.data) > MAX_PDF_BYTES:
        raise ValidationFailed(f"{item.name} is larger than 50 MB.")
    try:
        return len(PdfReader(io.BytesIO(item.data)).pages)
    except Exception as exc:  # noqa: BLE001 - any parse failure is "not a PDF we can use"
        raise ValidationFailed(f"{item.name} could not be read as a PDF.") from exc


def parse(files: list[Incoming]) -> _Parsed:
    """Decide the post's format from the files, or refuse in plain words."""
    if not files:
        raise ValidationFailed("Add the files of the post: images, a PDF, or one MP4 video.")
    kinds = [_sniff(item) for item in files]
    videos = [item for item, kind in zip(files, kinds, strict=True) if kind == "video"]
    pdfs = [item for item, kind in zip(files, kinds, strict=True) if kind == "pdf"]
    if videos:
        if len(files) != 1:
            raise ValidationFailed("A video post takes one MP4 file and nothing else.")
        if len(videos[0].data) > MAX_VIDEO_BYTES:
            raise ValidationFailed(f"{videos[0].name} is larger than 200 MB.")
        return _Parsed(kind="video", images=[], video=videos[0].data)
    if len(pdfs) > 1:
        raise ValidationFailed("Upload one PDF per post.")
    images = [_image(item) for item, kind in zip(files, kinds, strict=True) if kind == "image"]
    if len(images) > MAX_IMAGES:
        raise ValidationFailed(f"A carousel takes at most {MAX_IMAGES} images.")
    if pdfs:
        pages = _pdf_pages(pdfs[0])
        return _Parsed(kind="carousel", images=images, pdf=pdfs[0].data, pdf_pages=pages)
    return _Parsed(kind="image" if len(images) == 1 else "carousel", images=images)


def _ffmpeg() -> Path:
    from content0.deps import get_deps
    from content0.render.export import FFMPEG_MISSING_REASON, ffmpeg_path

    found = ffmpeg_path(get_deps().settings)
    if found is None:
        raise Conflict("video_unavailable", "Videos cannot be uploaded on this machine yet.",
                       hint=FFMPEG_MISSING_REASON)
    return found


def _video_parts(data: bytes) -> tuple[_Image, bytes, int]:
    """(poster frame from the middle, GIF preview, duration in ms) of an MP4, through ffmpeg."""
    binary = str(_ffmpeg())
    with tempfile.TemporaryDirectory(prefix="content0-upload-") as folder:
        source = Path(folder) / "in.mp4"
        source.write_bytes(data)
        probe = subprocess.run([binary, "-hide_banner", "-i", str(source)], capture_output=True,  # noqa: S603
                               stdin=subprocess.DEVNULL, timeout=60, check=False)
        found = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr)
        if not found:
            raise ValidationFailed("This MP4 could not be read.", hint="Export it again as H.264 MP4.")
        hours, minutes, seconds = int(found.group(1)), int(found.group(2)), float(found.group(3))
        duration_ms = int((hours * 3600 + minutes * 60 + seconds) * 1000)
        poster, gif = Path(folder) / "poster.png", Path(folder) / "preview.gif"
        middle = f"{max(0.0, duration_ms / 2000):.2f}"
        for arguments in (["-ss", middle, "-i", str(source), "-frames:v", "1", str(poster)],
                          ["-t", "10", "-i", str(source), "-vf", "fps=10,scale=480:-2:flags=lanczos", "-loop", "0",
                           str(gif)]):
            done = subprocess.run([binary, "-hide_banner", "-loglevel", "error", "-y", *arguments],  # noqa: S603
                                  capture_output=True, stdin=subprocess.DEVNULL, timeout=300, check=False)
            if done.returncode != 0:
                raise ValidationFailed("This MP4 could not be read.", hint="Export it again as H.264 MP4.")
        frame = _image(Incoming(name="poster.png", data=poster.read_bytes()))
        return frame, gif.read_bytes(), duration_ms


def _pdf_cover(pages: int, width: int = 1080, height: int = 1350) -> _Image:
    """A plain stand-in picture for a PDF uploaded without images: shown on the post page, never in the pack."""
    card = Image.new("RGB", (width, height), (241, 243, 245))
    draw = ImageDraw.Draw(card)
    draw.rectangle((60, 60, width - 60, height - 60), outline=(148, 163, 184), width=6)
    draw.text((width // 2, height // 2), f"PDF document · {pages} pages", fill=(51, 65, 85), anchor="mm",
              font_size=56)
    out = io.BytesIO()
    card.save(out, format="PNG")
    return _Image(png=out.getvalue(), width=width, height=height)


# --- the checks that apply to finished files ---------------------------------------------------------------------

def _brand_sizes(session: Session, brand: Brand) -> list[dict[str, Any]]:
    version = session.get(BrandVersion, brand.current_version_id) if brand.current_version_id else None
    sizes = (version.design_system or {}).get("sizes") if version is not None else None
    return [size for size in sizes if isinstance(size, dict)] if isinstance(sizes, list) else []


def _ratio_words(ratio: float) -> str:
    for name, value in PLATFORM_RATIOS["linkedin"] + PLATFORM_RATIOS["x"]:
        if abs(ratio - value) / value <= RATIO_TOLERANCE:
            return name
    return f"{ratio:.2f}:1"


def _check(rule: str, label: str, problems: list[str], ok: str) -> RuleResult:
    if problems:
        return RuleResult(rule=rule, label=label, status="warn", severity="warn", message=" ".join(problems))
    return RuleResult(rule=rule, label=label, status="pass", severity="warn", message=ok)


def checks(parsed: _Parsed, channels: list[str], captions: dict[str, str],
           sizes: list[dict[str, Any]]) -> PreflightReport:
    """Warnings only (A203): a person decides; nothing an uploaded file can break blocks approval."""
    pictures = parsed.images
    width, height = (pictures[0].width, pictures[0].height) if pictures else (0, 0)
    ratio_problems: list[str] = []
    if pictures:
        ratio = width / height
        for channel in channels:
            accepted = [(name, value) for name, value in PLATFORM_RATIOS.get(channel, [])]
            accepted += [(f"{size.get('width')}×{size.get('height')}", size["width"] / size["height"])
                         for size in sizes if size.get("channel") == channel and size.get("width")
                         and size.get("height")]
            if not any(abs(ratio - value) / value <= RATIO_TOLERANCE for _name, value in accepted):
                usual = ", ".join(dict.fromkeys(name for name, _value in accepted[:4]))
                ratio_problems.append(f"{channel_info(channel).label} usually takes {usual}; this is "
                                      f"{width} × {height} ({_ratio_words(ratio)}).")
    slides: list[str] = []
    if len({(item.width, item.height) for item in pictures}) > 1:
        slides.append("The slides are not all the same size; most networks crop them to the first one.")
    if parsed.kind == "carousel":
        count = len(pictures) if pictures else parsed.pdf_pages
        for channel in channels:
            info = channel_info(channel)
            if pictures and not info.document_carousel and len(pictures) > info.max_images:
                slides.append(f"{info.label} takes up to {info.max_images} images; this has {len(pictures)}.")
            if not pictures and not info.document_carousel:
                slides.append(f"{info.label} takes images, not a PDF: upload the slides as images for it.")
        if count < 2:
            slides.append("A carousel usually has two slides or more.")
    caption_problems: list[str] = []
    for channel in channels:
        info = channel_info(channel)
        text = captions.get(channel, "")
        if not text.strip():
            caption_problems.append(f"There is no caption for {info.label}.")
        elif len(text) > info.caption_limit:
            caption_problems.append(f"{info.label} allows {info.caption_limit} characters; this caption has "
                                    f"{len(text)} (the pack shortens it).")
        tags = len(HASHTAG.findall(text))
        if info.hashtag_limit is not None and tags > info.hashtag_limit:
            caption_problems.append(f"{info.label} allows {info.hashtag_limit} hashtags; this caption has {tags}.")
    results = [
        _check("upload_size", "Size for each channel", ratio_problems,
               "The size suits every chosen channel." if pictures else "A PDF keeps its own page size."),
        _check("upload_slides", "Slides", slides, "The slides suit every chosen channel.")
        if parsed.kind == "carousel" else None,
        _check("upload_caption", "Caption", caption_problems, "Every caption fits its channel."),
    ]
    return PreflightReport(passed=True, results=[item for item in results if item is not None],
                           checked_at=utc_now())


# --- building the post -------------------------------------------------------------------------------------------

def _blank_slide() -> SlideSpec:
    return SlideSpec(headline="", visual=QuoteVisual(type="quote", text=""))


def _placeholder_spec(kind: str) -> dict[str, Any]:
    """The asset's spec is a neutral placeholder: an uploaded visual has no spec, and nothing renders it."""
    if kind == "carousel":
        return CarouselSpec(slides=[_blank_slide()] * 3).model_dump(mode="json")
    if kind == "video":
        return VideoSpec(scenes=[Scene(slide=_blank_slide())]).model_dump(mode="json")
    return _blank_slide().model_dump(mode="json")


def _size_key(sizes: list[dict[str, Any]], width: int, height: int) -> str:
    for size in sizes:
        if size.get("width") == width and size.get("height") == height and size.get("key"):
            return str(size["key"])
    return f"upload-{width}x{height}"


@dataclass
class _Stored:
    """The files of an uploaded visual, already in the file store (stored before any database session opens,
    because the file store writes its own rows)."""

    kind: str
    slides: list[tuple[str, int, int]]          # (png file id, width, height) in order
    pdf: str | None = None
    pdf_uploaded: bool = False
    video: dict[str, str] | None = None         # mp4, gif, poster -> file id
    duration_ms: int = 0


def _store_parts(ctx: TenantContext, brand_id: str, parsed: _Parsed, files: FileStore) -> _Stored:
    pictures = list(parsed.images)
    extra: dict[str, bytes] = {}
    duration_ms = 0
    if parsed.kind == "video":
        poster, gif, duration_ms = _video_parts(parsed.video or b"")
        pictures = [poster]
        extra = {"mp4": parsed.video or b"", "gif": gif, "poster": poster.png}
    elif parsed.kind == "carousel" and not pictures:
        pictures = [_pdf_cover(parsed.pdf_pages)]
    slides = []
    for picture in pictures:
        stored = files.put(ctx, kind="render_png", data=picture.png, ext="png", mime="image/png",
                           brand_id=brand_id, meta={"width": picture.width, "height": picture.height})
        slides.append((stored.id, picture.width, picture.height))
    result = _Stored(kind=parsed.kind, slides=slides, duration_ms=duration_ms)
    if parsed.kind == "carousel":
        if parsed.pdf is not None:
            pdf = parsed.pdf
        else:
            from content0.render.export import build_pdf

            pdf = build_pdf([picture.png for picture in pictures])
        result.pdf = files.put(ctx, kind="render_pdf", data=pdf, ext="pdf", mime="application/pdf",
                               brand_id=brand_id).id
        result.pdf_uploaded = parsed.pdf is not None
    if parsed.kind == "video":
        result.video = {}
        for kind, ext, mime, file_kind in (("mp4", "mp4", "video/mp4", "render_mp4"),
                                           ("gif", "gif", "image/gif", "render_gif"),
                                           ("poster", "png", "image/png", "render_png")):
            result.video[kind] = files.put(ctx, kind=file_kind, data=extra[kind], ext=ext, mime=mime,  # type: ignore[arg-type]
                                           brand_id=brand_id,
                                           meta={"width": pictures[0].width, "height": pictures[0].height}).id
    return result


def _build_asset(session: Session, post: Post, stored: _Stored, report: PreflightReport) -> Asset:
    """Replace the post's visual by one selected asset made of the stored files (no render)."""
    for old in session.scalars(select(Asset).where(Asset.post_id == post.id)).all():
        session.delete(old)
    session.flush()
    _first, width, height = stored.slides[0]
    sizes = _brand_sizes(session, session.get(Brand, post.brand_id))
    size_key = _size_key(sizes, width, height)
    channels = [channel for channel in (post.channels or []) if channel in CHANNELS]
    asset = Asset(post_id=post.id, kind=stored.kind, option_index=0, selected=True, mode="upload",
                  spec=_placeholder_spec(stored.kind), design_note="Uploaded", status="ready")
    session.add(asset)
    session.flush()
    stored_report = report.model_dump(mode="json")
    for index, (file_id, slide_width, slide_height) in enumerate(stored.slides):
        session.add(AssetRendition(asset_id=asset.id, size_key=size_key, channels=channels, width=slide_width,
                                   height=slide_height, slide_index=index, png_file_id=file_id,
                                   preflight=stored_report,
                                   dom={"width": slide_width, "height": slide_height, "background": "",
                                        "mode": "upload", "size_key": size_key}))
    if stored.pdf is not None:
        session.add(AssetExport(asset_id=asset.id, size_key=size_key, kind="pdf", file_id=stored.pdf,
                                meta={"uploaded": stored.pdf_uploaded}))
    if stored.video is not None:
        meta = {"duration_ms": stored.duration_ms, "fps": 0, "motion_source": "upload", "notes": []}
        for kind, file_id in stored.video.items():
            session.add(AssetExport(asset_id=asset.id, size_key=size_key, kind=kind, file_id=file_id,
                                    meta=meta if kind == "mp4" else {}))
    return asset


def _store_originals(ctx: TenantContext, brand_id: str, incoming: list[Incoming], files: FileStore) -> list[dict]:
    kept = []
    for item in incoming:
        ext = (item.name.rsplit(".", 1)[-1] if "." in item.name else "bin")[:8]
        stored = files.put(ctx, kind="upload", data=item.data, ext=ext,
                           mime=item.mime or "application/octet-stream", brand_id=brand_id)
        kept.append({"file_id": stored.id, "name": item.name[:200], "mime": item.mime})
    return kept


def _captions(post: Post, caption: str, captions: dict[str, str] | None) -> dict[str, str]:
    given = {key: value for key, value in (captions or {}).items() if key in CHANNELS}
    return {channel: (given.get(channel) if given.get(channel) is not None else caption) or ""
            for channel in post.channels or []}


def create_post(ctx: TenantContext, *, brand_id: str, files: list[Incoming], caption: str = "",
                captions: dict[str, str] | None = None, channels: list[str] | None = None, title: str = "",
                publish_at: dt.datetime | None = None, slot_id: str | None = None,
                figma: dict[str, Any] | None = None) -> str:
    """A draft post from uploaded files. ``slot_id`` puts it on a calendar slot (its channel when none is given);
    ``publish_at`` is when it should go out once approved (A205); ``figma`` is where the files were exported from
    (A235). Returns the post id."""
    from content0.contracts.api import PostOrigin
    from content0.deps import get_deps
    from content0.posts.origin import link_origin
    from content0.posts.revisions import record_revision
    from content0.posts.service import _title_from

    require_role(ctx, "editor")
    parsed = parse(files)
    store = get_deps().files
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        if brand is None or brand.archived_at is not None:
            raise NotFound("This brand does not exist.")
    stored = _store_parts(ctx, brand_id, parsed, store)
    originals = _store_originals(ctx, brand_id, files, store)
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        slot = session.get(CalendarSlot, slot_id) if slot_id else None
        if slot_id and (slot is None or slot.brand_id != brand_id or slot.status == "removed"):
            raise NotFound("This calendar slot does not exist.")
        if slot is not None and slot.post_id:
            raise Conflict("conflict", "This calendar slot already has a post.")
        chosen = list(dict.fromkeys(channels or ([slot.channel] if slot is not None else [])))
        if not chosen:
            raise ValidationFailed("Pick at least one channel.")
        if any(channel not in CHANNELS for channel in chosen):
            raise ValidationFailed("channels: linkedin, x or instagram.")
        text = (caption or next(iter((captions or {}).values()), "") or "").strip()
        post = Post(brand_id=brand_id, brand_version_id=brand.current_version_id,
                    title=(title.strip() or _title_from(text) or "Uploaded post")[:300], topic=text,
                    format=parsed.kind, requested_format=parsed.kind, channels=chosen, direction={},
                    status="draft", created_by=ctx.actor.sub)
        session.add(post)
        session.flush()
        if slot is not None:
            link_origin(session, post, PostOrigin(slot_id=slot.id))
        texts = _captions(post, caption, captions)
        for channel, body in texts.items():
            session.add(PostCaption(post_id=post.id, channel=channel, text=body.strip()))
        report = checks(parsed, chosen, texts, _brand_sizes(session, brand))
        _build_asset(session, post, stored, report)
        post.upload = {"files": originals,
                       "publish_at": publish_at.isoformat() if publish_at else None,
                       "pdf_only": parsed.kind == "carousel" and not parsed.images,
                       **({"figma": figma} if figma else {})}
        session.add(AuditEvent(actor_sub=ctx.actor.sub, action="post.uploaded", subject_type="post",
                               subject_id=post.id, data={"files": len(files), "format": parsed.kind,
                                                         "from": "figma" if figma else "upload"}))
        record_revision(session, ctx, post.id, "generated",
                        "Added from Figma" if figma else f"Uploaded {len(files)} file(s)")
        post_id = post.id
    log.info("post_uploaded", post_id=post_id, format=parsed.kind, files=len(files))
    return post_id


def attach(ctx: TenantContext, post_id: str, files: list[Incoming], *, replace: bool = False) -> str:
    """Add files to an uploaded post (another slide), or replace them all; the visual is rebuilt from the files
    and an approved or scheduled post returns to draft (A13)."""
    from content0.deps import get_deps
    from content0.posts.revisions import record_revision
    from content0.posts.service import refuse_if_archived, refuse_while_working, return_to_draft

    require_role(ctx, "editor")
    if not files:
        raise ValidationFailed("Add at least one file.")
    store = get_deps().files
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        if post is None:
            raise NotFound("This post does not exist.")
        refuse_if_archived(post)
        refuse_while_working(session, ctx, post_id)
        if not post.upload:
            raise Conflict("conflict", "Only an uploaded post takes files.",
                           hint="Upload a new post for content made elsewhere.")
        kept = [] if replace else list(post.upload.get("files") or [])
        brand_id = post.brand_id
    previous = [Incoming(name=item["name"], data=store.read(ctx, item["file_id"]), mime=item.get("mime") or "")
                for item in kept]
    parsed = parse(previous + files)
    stored = _store_parts(ctx, brand_id, parsed, store)
    added = _store_originals(ctx, brand_id, files, store)
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        texts = {row.channel: row.text for row in session.scalars(
            select(PostCaption).where(PostCaption.post_id == post_id))}
        brand = session.get(Brand, post.brand_id)
        report = checks(parsed, list(post.channels or []), texts, _brand_sizes(session, brand))
        return_to_draft(session, ctx, post, "upload")
        _build_asset(session, post, stored, report)
        post.format = post.requested_format = parsed.kind
        post.upload = {**post.upload, "files": kept + added,
                       "pdf_only": parsed.kind == "carousel" and not parsed.images}
        record_revision(session, ctx, post_id, "edit", f"Uploaded {len(files)} more file(s)" if not replace
                        else "Replaced the uploaded files")
    return post_id


def set_publish_at(post: Post, at: dt.datetime | None) -> None:
    """Keep the planned time of an uploaded post in step with its schedule, so approving it again after an edit uses
    the latest time and never an earlier one."""
    if post.upload:
        post.upload = {**post.upload, "publish_at": at.isoformat() if at else None}


def refuse_if_uploaded(post: Post) -> None:
    """A204: the model and the renderer never touch an uploaded visual."""
    if post.upload:
        raise Conflict("conflict", UPLOADED, hint="Use \"Replace files\" on the post.")


def publish_at(post: Post) -> dt.datetime | None:
    value = (post.upload or {}).get("publish_at")
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value)
    except ValueError:
        return None


# --- assets given as links or base64 (MCP) -----------------------------------------------------------------------

MCP_MAX_BYTES = 20 * 1024 * 1024


async def incoming_from(items: list[dict[str, Any]]) -> list[Incoming]:
    """``[{url | base64, filename?, mime?}]`` -> files; links are fetched with the safe fetcher (public http or
    https only), each at most 20 MB."""
    from content0.brands.textio import safe_fetch

    found: list[Incoming] = []
    for index, item in enumerate(items, start=1):
        name = str(item.get("filename") or f"file-{index}")
        if item.get("base64"):
            try:
                data = base64.b64decode(str(item["base64"]), validate=True)
            except ValueError as exc:
                raise ValidationFailed(f"Asset {index}: base64 could not be decoded.") from exc
        elif item.get("url"):
            _final, data, mime = await safe_fetch(str(item["url"]))
            item = {**item, "mime": item.get("mime") or mime}
        else:
            raise ValidationFailed(f"Asset {index}: give a url or base64.")
        if len(data) > MCP_MAX_BYTES:
            raise ValidationFailed(f"Asset {index} is larger than 20 MB; upload it in content0 instead.")
        found.append(Incoming(name=name, data=data, mime=str(item.get("mime") or "")))
    return found


__all__ = ["Incoming", "attach", "checks", "create_post", "incoming_from", "parse", "publish_at",
           "refuse_if_uploaded", "set_publish_at"]
