"""The ready-to-post pack of an approved post: pure assembly from stored rows and files (no LLM, no
render, nothing persisted) (A58)."""

from __future__ import annotations

import io
import re
import time
import zipfile

from sqlalchemy import select

from content0.channels import CHANNELS, channel_info
from content0.contracts.api import ChannelPack, FileRef, PackFile, PostPack, Rendition
from content0.contracts.base import Channel
from content0.db.models import Asset
from content0.db.session import tenant_session
from content0.errors import Conflict, ValidationFailed
from content0.logging import get_logger
from content0.posts.revisions import WORKING_MESSAGE
from content0.posts.service import (
    HASHTAG,
    asset_file_ids,
    captions_of,
    file_refs_in,
    is_working,
    post_row,
    rendition_views,
)
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

NOT_APPROVED = "Approve this post to get its ready-to-post pack."
VISUAL_FAILED = "The selected visual of this post did not render. Render it again, then approve the post."
FILES_MISSING = "Some files of this post's visual are missing. Render it again, then approve the post."
PDF_NOTE = "Post the PDF as a document."
PADDING_NOTE = "The video was exported with one pixel of padding in the ground colour, to give it an even size."
_TEXT_ENCODING = "utf-8"


def _unavailable(message: str) -> Conflict:
    return Conflict("pack_not_available", message)


def extract_hashtags(text: str) -> list[str]:
    """"#" + letters, digits, "_"; in order; repeats dropped case-insensitively.

    A tag needs at least one character that is not a digit ("#1" is a rank, not a hashtag), and a "#"
    inside a word, an HTML entity or a web address is not a hashtag."""
    seen: set[str] = set()
    found: list[str] = []
    for tag in HASHTAG.findall(text or ""):
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            found.append(tag)
    return found


_SENTENCE = re.compile(r"(?<=[.!?…])\s+")
ELLIPSIS = "…"


def fit_caption(caption: str, channel: str) -> str:
    """A191: the caption as the channel takes it. Unchanged when it fits the channel's characters and hashtags;
    otherwise the hashtags (at most the channel's number) go on one last line and the text before them is cut
    at the last sentence, else word, that fits, ending with "…". The approved caption itself never changes."""
    info = channel_info(channel)
    tags = extract_hashtags(caption)
    too_many = info.hashtag_limit is not None and len(HASHTAG.findall(caption)) > info.hashtag_limit
    if len(caption) <= info.caption_limit and not too_many:
        return caption
    lines = caption.rstrip().splitlines()
    while lines and (not lines[-1].strip() or all(word.startswith("#") for word in lines[-1].split())):
        lines.pop()                                     # trailing lines of hashtags only
    body = "\n".join(lines).rstrip()
    if too_many and info.hashtag_limit is not None:     # hashtags inside the text beyond the limit go
        for tag in extract_hashtags(body)[info.hashtag_limit:]:
            body = re.sub(rf"\s?{re.escape(tag)}(?![\w])", "", body, flags=re.IGNORECASE)
    keep = tags[: info.hashtag_limit] if info.hashtag_limit is not None else tags
    in_body = {tag.casefold() for tag in extract_hashtags(body)}
    tag_line = " ".join(tag for tag in keep if tag.casefold() not in in_body)
    while tag_line and len(tag_line) > info.caption_limit // 3:   # tags never take more than a third
        tag_line = tag_line.rsplit(" ", 1)[0] if " " in tag_line else ""
    room = info.caption_limit - (len(tag_line) + 2 if tag_line else 0)
    if len(body) > room:
        cut = ""
        for sentence in _SENTENCE.split(body):
            candidate = f"{cut} {sentence}".strip() if cut else sentence
            if len(candidate) > room:
                break
            cut = candidate
        if not cut:
            words = body[: max(0, room - 1)].rsplit(None, 1)[0] if " " in body[: room - 1] else body[: room - 1]
            cut = words.rstrip(" ,;:-") + ELLIPSIS
        body = cut
    return f"{body}\n\n{tag_line}" if tag_line else body


def _rendition_for(channel: str, renditions: list[Rendition], sizes: dict[str, str]) -> Rendition:
    """The rendition a channel uses (A06): the one rendered for it, else the size the direction names."""
    for rendition in renditions:
        if channel in rendition.channels:
            return rendition
    for rendition in renditions:
        if rendition.size_key == sizes.get(channel):
            return rendition
    return renditions[0]


def _files(kind: str, channel: str, rendition: Rendition, *, pdf_only: bool = False) -> list[PackFile]:
    named: list[tuple[str, str, FileRef]] = []
    if kind == "carousel" and pdf_only and rendition.pdf is not None:     # P4-U: a PDF uploaded without images
        named.append(("carousel.pdf", "document", rendition.pdf))
    elif kind == "image":
        named.append(("image.png", "image", rendition.slides[0].image))
    elif kind == "carousel":
        named.extend((f"slide-{number:02d}.png", "slide", slide.image)
                     for number, slide in enumerate(rendition.slides, start=1))
        if channel_info(channel).document_carousel and rendition.pdf is not None:
            named.append(("carousel.pdf", "document", rendition.pdf))
    else:
        if rendition.video is None:
            raise _unavailable(FILES_MISSING)
        named.append(("video.mp4", "video", rendition.video.mp4))
        named.append(("video.gif", "gif", rendition.video.gif))
    return [PackFile(name=name, role=role, index=index, file=ref)  # type: ignore[arg-type]
            for index, (name, role, ref) in enumerate(named, start=1)]


def _notes(kind: str, channel: str, caption: str, rendition: Rendition, files: list[PackFile], *,
           padded: bool, override_reason: str | None) -> list[str]:
    info = channel_info(channel)
    notes: list[str] = []
    if not caption:
        notes.append(f"This post has no caption for {info.label}.")
    if len(caption) > info.caption_limit:
        notes.append(f"Shortened to fit {info.label}'s {info.caption_limit} characters "
                     f"(the approved caption has {len(caption)}). Check it reads well before posting.")
    if kind == "carousel":
        has_document = any(file.role == "document" for file in files)
        slides = len(rendition.slides)
        if not has_document and slides > info.max_images:
            notes.append(f"{info.label} takes up to {info.max_images} images per post; "
                         f"this carousel has {slides} slides.")
        if has_document:
            notes.append(PDF_NOTE)
    hashtags = len(HASHTAG.findall(caption))
    if info.hashtag_limit is not None and hashtags > info.hashtag_limit:
        notes.append(f"{info.label} allows up to {info.hashtag_limit} hashtags per post; "
                     f"the pack keeps the first {info.hashtag_limit} of {hashtags}.")
    if kind == "video" and padded:
        notes.append(PADDING_NOTE)
    if override_reason:
        notes.append(f"Approved with a failed check: {override_reason}")
    return notes


def _assemble(ctx: TenantContext, post_id: str) -> PostPack:
    with tenant_session(ctx) as session:
        post = post_row(session, post_id)
        if post.status not in ("approved", "scheduled", "published") or post.approved_at is None:
            raise _unavailable(NOT_APPROVED)
        if is_working(session, ctx, post_id):
            raise _unavailable(WORKING_MESSAGE)
        selected = session.scalar(
            select(Asset).where(Asset.post_id == post_id, Asset.selected.is_(True))
            .order_by(Asset.option_index).limit(1)
        )
        if selected is None or selected.status == "failed":
            raise _unavailable(VISUAL_FAILED)
        channels = [channel for channel in (post.channels or []) if channel in CHANNELS]
        wanted = asset_file_ids([selected])
        refs = file_refs_in(session, wanted)
        renditions = rendition_views(selected, channels, refs, {})
        if not renditions or any(file_id not in refs for file_id in wanted):
            raise _unavailable(FILES_MISSING)
        padded = {row.size_key for row in selected.exports if row.kind == "mp4" and (row.meta or {}).get("padded")}
        captions = {row.channel: row.text for row in captions_of(session, post)}
        sizes = {str(key): str(value) for key, value in ((post.direction or {}).get("sizes") or {}).items()}

        packs: list[ChannelPack] = []
        for channel in channels:
            info = channel_info(channel)
            caption = captions.get(channel, "")
            fitted = fit_caption(caption, channel)
            rendition = _rendition_for(channel, renditions, sizes)
            files = _files(selected.kind, channel, rendition, pdf_only=bool((post.upload or {}).get("pdf_only")))
            packs.append(ChannelPack(
                channel=channel, label=info.label, caption=fitted, hashtags=extract_hashtags(fitted),  # type: ignore[arg-type]
                approved_caption=caption if fitted != caption else None,
                chars=len(fitted), limit=info.caption_limit, size_key=rendition.size_key,
                width=rendition.width, height=rendition.height, files=files,
                notes=_notes(selected.kind, channel, caption, rendition, files,
                             padded=rendition.size_key in padded, override_reason=post.override_reason),
                zip_url=f"/api/posts/{post.id}/pack.zip?channel={channel}",
            ))
        return PostPack(post_id=post.id, title=post.title, format=post.format, status=post.status,  # type: ignore[arg-type]
                        revision=post.revision or 0, approved_at=post.approved_at,
                        approved_by=post.approved_by or "", channels=packs,
                        zip_url=f"/api/posts/{post.id}/pack.zip")


def build_pack(ctx: TenantContext, post_id: str) -> PostPack:
    """``Conflict("pack_not_available")`` unless the post is approved, idle and its selected visual rendered."""
    started = time.monotonic()
    pack = _assemble(ctx, post_id)
    log.info("pack_built", post_id=post_id, channels=len(pack.channels),
             files=sum(len(channel.files) for channel in pack.channels),
             latency_ms=int((time.monotonic() - started) * 1000))
    return pack


def build_pack_zip(ctx: TenantContext, post_id: str, channel: Channel | None, *,
                   files: FileStore) -> tuple[str, bytes]:
    """(filename, zip bytes). Layout in api.md › Ready-to-post pack: per channel folder ``caption.txt``,
    ``hashtags.txt`` and ``notes.txt`` (each only when it has content) and every file of the pack."""
    started = time.monotonic()
    pack = _assemble(ctx, post_id)
    chosen = [item for item in pack.channels if channel is None or item.channel == channel]
    if not chosen:
        raise ValidationFailed("This post is not made for that channel.",
                               details={"channels": [item.channel for item in pack.channels]})
    stamp = pack.approved_at.timetuple()[:6]
    buffer = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buffer, "w") as archive:
        def add(name: str, data: bytes, compress: bool) -> None:
            entry = zipfile.ZipInfo(name, date_time=stamp)
            entry.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, data)

        for item in chosen:
            folder = item.channel
            add(f"{folder}/caption.txt", item.caption.encode(_TEXT_ENCODING), True)
            if item.hashtags:
                add(f"{folder}/hashtags.txt", " ".join(item.hashtags).encode(_TEXT_ENCODING), True)
            if item.notes:
                add(f"{folder}/notes.txt", ("\n".join(item.notes) + "\n").encode(_TEXT_ENCODING), True)
            for entry in item.files:
                add(f"{folder}/{entry.name}", files.read(ctx, entry.file.id), False)
                count += 1
    data = buffer.getvalue()
    name = f"{post_id}-{channel}-pack.zip" if channel else f"{post_id}-pack.zip"
    log.info("pack_built", post_id=post_id, channels=len(chosen), files=count, bytes=len(data),
             latency_ms=int((time.monotonic() - started) * 1000))
    return name, data
