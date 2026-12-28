"""Pipeline step ``review``: a separate editor scores, fact-checks and rewrites weak drafts. One pass.

The review never fails the run: a caption whose review cannot complete is kept as written, with a flag.
"""

from __future__ import annotations

from pydantic import Field

from content0.agent import blocks
from content0.agent.state import PostState, Run
from content0.agent.steps.draft import CaptionItem, item_ids
from content0.channels import channel_info
from content0.llm.client import LLMInvalidOutput
from content0.posts.service import limit_flags

REVIEW_BATCH = 3
UNREVIEWED_FLAG = "The editor review did not complete for this caption: read it carefully before approving"


class _Review(blocks.Reply):
    id: str
    draft_score: int | float | None = None
    unsupported_claims: list[str] = Field(default_factory=list)
    revised: str | None = None
    final_score: int | float | None = None
    final_unsupported_claims: list[str] = Field(default_factory=list)
    notes: str = ""


class _ReviewReply(blocks.Reply):
    captions: list[_Review]


def score_of(value: object) -> int | None:
    try:
        return max(1, min(10, int(round(float(value)))))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def review_items(posts: list[PostState]) -> list[list[CaptionItem]]:
    """The written captions, a post's channels together, at most three per call."""
    groups: list[list[CaptionItem]] = []
    for post in posts:
        items: list[CaptionItem] = [(post, channel) for channel in post.request.channels
                                    if channel in post.captions and post.captions[channel].text]
        groups.extend(items[index:index + REVIEW_BATCH] for index in range(0, len(items), REVIEW_BATCH))
    return groups


async def review_batch(run: Run, items: list[CaptionItem]) -> None:
    post = items[0][0]
    ids = item_ids(items)
    listing = "\n\n".join(
        f"### CAPTION {item_id} for {channel_info(channel).label}: {len(post.captions[channel].text)} characters, "
        f"limit {channel_info(channel).caption_limit}\n{post.captions[channel].text}"
        for item_id, (_, channel) in ids.items())
    reply: _ReviewReply = await blocks.ask(run, post.bundle, "review", {
        "context": blocks.writing_context(post),
        "platform_rules": blocks.platform_rules(post.bundle, [channel for _, channel in items]),
        "captions": listing,
    }, schema=_ReviewReply, fast=True, temperature=0.3)
    by_id = {review.id.strip().lower(): review for review in reply.captions}
    if len(ids) == 1 and len(reply.captions) == 1:
        by_id.setdefault("c1", reply.captions[0])
    if any(item_id not in by_id for item_id in ids):
        raise LLMInvalidOutput("The editor skipped some captions.")
    for item_id, (_, channel) in ids.items():
        review, caption = by_id[item_id], post.captions[channel]
        revised = (review.revised or "").strip()
        changed = bool(revised) and revised != caption.text
        if changed:
            caption.text = revised
        caption.draft_score = score_of(review.draft_score)
        caption.score = score_of(review.final_score if review.final_score is not None else review.draft_score)
        caption.review_notes = review.notes.strip()
        claims = review.final_unsupported_claims if changed else (review.final_unsupported_claims
                                                                 or review.unsupported_claims)
        caption.flags = [*caption.flags,
                         *(f"Unverified claim: {claim.strip()}" for claim in claims if claim.strip())]


def keep_unreviewed(item: CaptionItem, _error: Exception) -> None:
    post, channel = item
    caption = post.captions[channel]
    caption.score = None
    caption.draft_score = None
    if UNREVIEWED_FLAG not in caption.flags:
        caption.flags = [*caption.flags, UNREVIEWED_FLAG]


def apply_platform_checks(post: PostState) -> None:
    """Platform limits from ``channels.py`` become flags."""
    for channel, caption in post.captions.items():
        if not caption.text:
            continue
        known = set(caption.flags)
        caption.flags = [*caption.flags, *(flag for flag in limit_flags(channel, caption.text) if flag not in known)]
