"""Step ``collect`` of ``learn_notes``: the edit pairs of the brand's posts approved since the last run. No model.

A pair is one approved post: what the agent made (the newest ``generated`` revision before the approval) beside
what was approved (the ``status`` revision that approved it), plus the refine instructions the team gave the
post (its succeeded ``refine_post`` jobs). Only what changed is kept: the captions whose text differs and the
headlines of the selected visual when they differ. A post with no change and no instruction is not a pair, but
it still counts in the evidence total ("7 of 9 posts": 9 approved posts were looked at).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from content0.agent.learning.notes import APPROVED, approved_time
from content0.agent.prompt_loader import quick_instructions
from content0.channels import CHANNELS
from content0.db.models import Brand, Job, Post, PostCaption, PostRevision
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.tenancy.context import TenantContext

MAX_POSTS = 120                 # approved posts looked at in one run (newest first)
MAX_PAIRS = 90                  # pairs sent to the model in one run: at most 3 calls of 30
MAX_INSTRUCTIONS = 5            # refine instructions kept per post (newest)
TEXT_CHARS = 1200               # of one caption version shown to the model
HEADLINE_CHARS = 200
INSTRUCTION_CHARS = 300


@dataclass
class CaptionChange:
    channel: str
    agent: str
    approved: str


@dataclass
class EditPair:
    """One approved post: what the agent made against what the team approved."""

    post_id: str
    title: str
    format: str
    captions: list[CaptionChange] = field(default_factory=list)
    headlines: tuple[list[str], list[str]] | None = None      # (agent, approved), only when they differ
    instructions: list[str] = field(default_factory=list)


@dataclass
class Collected:
    brand_name: str
    since: dt.datetime | None
    examined: list[str]                  # ids of every approved post looked at (the evidence total)
    pairs: list[EditPair]

    @property
    def total(self) -> int:
        return len(self.examined)


def _same(left: str, right: str) -> bool:
    return " ".join(left.split()) == " ".join(right.split())


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def headlines_of(spec: Any) -> list[str]:
    """The headlines of one visual spec (image, carousel slides, video scenes), tolerant of any shape."""
    if not isinstance(spec, dict):
        return []
    if isinstance(spec.get("slides"), list):
        slides = spec["slides"]
    elif isinstance(spec.get("scenes"), list):
        slides = [scene.get("slide") for scene in spec["scenes"] if isinstance(scene, dict)]
    else:
        slides = [spec]
    return [_clip(str(slide.get("headline") or ""), HEADLINE_CHARS) for slide in slides
            if isinstance(slide, dict) and str(slide.get("headline") or "").strip()]


def _selected_headlines(snapshot: dict[str, Any]) -> list[str]:
    assets = [asset for asset in snapshot.get("assets") or [] if isinstance(asset, dict)]
    selected = snapshot.get("selected_asset_id")
    chosen = next((asset for asset in assets if asset.get("id") == selected), None)
    chosen = chosen or next((asset for asset in assets if asset.get("selected")), None)
    return headlines_of(chosen.get("spec")) if chosen else []


def _captions(snapshot: dict[str, Any]) -> dict[str, str]:
    return {str(item.get("channel")): str(item.get("text") or "") for item in snapshot.get("captions") or []
            if isinstance(item, dict) and item.get("channel")}


def _instruction(job_input: dict[str, Any]) -> str:
    request = job_input.get("request") if isinstance(job_input.get("request"), dict) else {}
    target = request.get("target")
    channel = request.get("channel")
    where = (f"{CHANNELS[channel].label} caption" if target == "caption" and channel in CHANNELS
             else "visual" if target == "asset" else "post")
    said = " ".join(str(request.get("instruction") or "").split())
    quick = quick_instructions().get(str(request.get("quick") or ""), "")
    text = " ".join(part for part in (quick, said) if part)
    return f"({where}) {_clip(text, INSTRUCTION_CHARS)}" if text else ""


def last_run_start(ctx: TenantContext, brand_id: str, current_job_id: str | None) -> dt.datetime | None:
    """When the brand's last succeeded ``learn_notes`` run started (posts approved after it are new)."""
    with tenant_session(ctx) as session:
        query = select(Job.started_at, Job.created_at).where(
            Job.kind == "learn_notes", Job.subject_type == "brand", Job.subject_id == brand_id,
            Job.status == "succeeded")
        if current_job_id:
            query = query.where(Job.id != current_job_id)
        row = session.execute(query.order_by(Job.created_at.desc()).limit(1)).first()
    if row is None:
        return None
    return row.started_at or row.created_at


def collect(ctx: TenantContext, brand_id: str, *, job_id: str | None = None) -> Collected:
    """The pairs of the brand's posts approved since the last succeeded run (newest first, bounded)."""
    since = last_run_start(ctx, brand_id, job_id)
    with tenant_session(ctx) as session:
        brand = session.get(Brand, brand_id)
        if brand is None:
            raise NotFound("This brand does not exist.")
        query = select(Post).where(Post.brand_id == brand_id, Post.status.in_(APPROVED))
        if since is not None:
            query = query.where(approved_time() > since)
        posts = session.scalars(query.order_by(approved_time().desc(), Post.id).limit(MAX_POSTS)).all()
        ids = [post.id for post in posts]
        if not ids:
            return Collected(brand_name=brand.name, since=since, examined=[], pairs=[])
        revisions: dict[str, list[PostRevision]] = {}
        for revision in session.scalars(
                select(PostRevision).where(PostRevision.post_id.in_(ids),
                                           PostRevision.kind.in_(("generated", "status")))
                .order_by(PostRevision.post_id, PostRevision.number)):
            revisions.setdefault(revision.post_id, []).append(revision)
        current: dict[str, dict[str, str]] = {}
        for caption in session.scalars(select(PostCaption).where(PostCaption.post_id.in_(ids))):
            current.setdefault(caption.post_id, {})[caption.channel] = caption.text or ""
        refines: dict[str, list[Job]] = {}
        for job in session.scalars(
                select(Job).where(Job.kind == "refine_post", Job.subject_type == "post", Job.subject_id.in_(ids),
                                  Job.status == "succeeded").order_by(Job.created_at.desc())):
            refines.setdefault(job.subject_id or "", []).append(job)

        pairs: list[EditPair] = []
        for post in posts:
            pair = _pair(post, revisions.get(post.id, []), current.get(post.id, {}), refines.get(post.id, []))
            if pair is not None and len(pairs) < MAX_PAIRS:
                pairs.append(pair)
        return Collected(brand_name=brand.name, since=since, examined=ids, pairs=pairs)


def _pair(post: Post, revisions: list[PostRevision], current: dict[str, str], refines: list[Job]) -> EditPair | None:
    approvals = [rev for rev in revisions if rev.kind == "status" and (rev.snapshot or {}).get("status") == "approved"]
    approval = approvals[-1] if approvals else None
    approved_snapshot = (approval.snapshot or {}) if approval else {}
    approved_captions = _captions(approved_snapshot) if approval else dict(current)
    limit_number = approval.number if approval else None
    generated = [rev for rev in revisions if rev.kind == "generated"
                 and (limit_number is None or rev.number < limit_number)]
    approved_at = approval.created_at if approval else post.approved_at

    instructions = [text for text in (_instruction(job.input or {}) for job in refines
                                      if approved_at is None or job.created_at <= approved_at) if text]
    instructions = list(dict.fromkeys(instructions))[:MAX_INSTRUCTIONS]
    instructions.reverse()                                   # oldest first: the order they were given in

    pair = EditPair(post_id=post.id, title=_clip(post.title or post.topic or "", 200), format=post.format,
                    instructions=instructions)
    if generated:
        agent = generated[-1].snapshot or {}
        agent_captions = _captions(agent)
        order = list(post.channels or []) or sorted(approved_captions)
        for channel in order:
            before, after = agent_captions.get(channel), approved_captions.get(channel)
            if before is None or after is None or _same(before, after):
                continue
            pair.captions.append(CaptionChange(channel=channel, agent=_clip(before, TEXT_CHARS),
                                               approved=_clip(after, TEXT_CHARS)))
        before_lines = _selected_headlines(agent)
        after_lines = _selected_headlines(approved_snapshot) if approval else []
        if approval and before_lines and after_lines and before_lines != after_lines:
            pair.headlines = (before_lines, after_lines)
    if not (pair.captions or pair.headlines or pair.instructions):
        return None
    return pair
