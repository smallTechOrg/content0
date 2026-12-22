"""What production reads from learning (architecture.md › Internal interfaces › Phase 2).

Slice P2-0 landed these as placeholders; slice P2-E filled in the bodies and kept the signatures. They are called
from ``agent/steps/context.py`` in a worker thread (sync, ``tenant_session`` inside). Every query is bounded and
runs inside the caller's tenant, so another tenant's notes and posts never reach a prompt.
"""

from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import case, func, select

from content0.clock import utc_now
from content0.contracts.base import Channel
from content0.contracts.brand import ExamplePost
from content0.db.models import BrandMemory, Post, PostCaption
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext

MAX_NOTES = 8
MAX_EXAMPLES = 4
OPENINGS_DAYS = 30
MAX_OPENINGS = 20               # "already used" lines handed to a prompt
OPENING_CHARS = 140
SCAN_POSTS = 40                 # newest approved posts read to pick examples and openings from
APPROVED = ("approved", "scheduled", "published")   # Phase 4: scheduled and published posts count too

_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def approved_time():  # noqa: ANN201 - a SQL expression
    """When a post was approved (``approved_at``; ``updated_at`` for rows from before the column was set)."""
    return func.coalesce(Post.approved_at, Post.updated_at)


def enabled_notes(ctx: TenantContext, brand_id: str) -> list[str]:
    """The texts of the brand's enabled ``brand_memory`` notes, kind ``preference`` first, at most
    ``MAX_NOTES``. They reach prompts under "WHAT THIS TEAM PREFERS" (agent.md › Direction block)."""
    kind_order = case((BrandMemory.kind == "preference", 0), else_=1)
    with tenant_session(ctx) as session:
        texts = session.scalars(
            select(BrandMemory.text)
            .where(BrandMemory.brand_id == brand_id, BrandMemory.enabled.is_(True))
            .order_by(kind_order, BrandMemory.updated_at.desc(), BrandMemory.id)
            .limit(MAX_NOTES)
        ).all()
    return [" ".join(text.split()) for text in texts if text and text.strip()]


def _approved_captions(ctx: TenantContext, brand_id: str, channels: list[str] | None,
                       since: dt.datetime | None = None) -> list[tuple[str, str]]:
    """(channel, text) of the captions of the brand's newest approved posts, newest post first."""
    with tenant_session(ctx) as session:
        posts = select(Post.id, approved_time().label("at")).where(Post.brand_id == brand_id,
                                                                   Post.status.in_(APPROVED))
        if since is not None:
            posts = posts.where(approved_time() >= since)
        rows = session.execute(posts.order_by(approved_time().desc(), Post.id).limit(SCAN_POSTS)).all()
        order = {row.id: index for index, row in enumerate(rows)}
        if not order:
            return []
        captions = select(PostCaption.post_id, PostCaption.channel, PostCaption.text).where(
            PostCaption.post_id.in_(list(order)))
        if channels is not None:
            captions = captions.where(PostCaption.channel.in_(channels))
        found = session.execute(captions).all()
    ordered = sorted(found, key=lambda row: (order[row.post_id], row.channel))
    return [(row.channel, row.text.strip()) for row in ordered if row.text and row.text.strip()]


def approved_examples(ctx: TenantContext, brand_id: str, channels: list[Channel],
                      limit: int = MAX_EXAMPLES) -> list[ExamplePost]:
    """Captions of the brand's approved (later also published) posts on these channels, newest first.

    A100: the channels share ``limit`` in turn (the newest example of each channel, then the next newest of
    each, ...), so a post for two channels sees examples of both; the result is newest first."""
    wanted = list(dict.fromkeys(channels))
    if not wanted or limit <= 0:
        return []
    found = _approved_captions(ctx, brand_id, wanted)
    queues: dict[str, list[tuple[int, str]]] = {channel: [] for channel in wanted}
    seen: set[str] = set()
    for rank, (channel, text) in enumerate(found):
        key = " ".join(text.lower().split())
        if key in seen:
            continue
        seen.add(key)
        queues[channel].append((rank, text))
    chosen: list[tuple[int, str, str]] = []
    while len(chosen) < limit and any(queues.values()):
        for channel in wanted:
            if queues[channel] and len(chosen) < limit:
                rank, text = queues[channel].pop(0)
                chosen.append((rank, channel, text))
    chosen.sort(key=lambda item: item[0])
    return [ExamplePost(channel=channel, text=text) for _rank, channel, text in chosen]  # type: ignore[arg-type]


def opening_of(text: str) -> str:
    """The opening line of a caption: its first non-empty line, cut at the first sentence end when long."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if len(first) > OPENING_CHARS:
        sentence = _SENTENCE_END.split(first, maxsplit=1)[0]
        first = sentence if len(sentence) <= OPENING_CHARS else first[:OPENING_CHARS - 1].rstrip() + "…"
    return first


def used_openings(ctx: TenantContext, brand_id: str, days: int = OPENINGS_DAYS) -> list[str]:
    """The opening lines of the brand's approved posts of the last ``days`` days: "already used"."""
    since = utc_now() - dt.timedelta(days=max(0, days))
    openings: list[str] = []
    seen: set[str] = set()
    for _channel, text in _approved_captions(ctx, brand_id, None, since):
        opening = opening_of(text)
        key = " ".join(opening.lower().split())
        if len(key) < 3 or key in seen:
            continue
        seen.add(key)
        openings.append(opening)
        if len(openings) >= MAX_OPENINGS:
            break
    return openings
