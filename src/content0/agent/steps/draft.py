"""Pipeline step ``draft``: one caption per channel, a post's channels in one call."""

from __future__ import annotations

from content0.agent import blocks
from content0.agent.state import PostState, Run
from content0.channels import channel_info
from content0.contracts.base import Channel
from content0.contracts.production import CaptionDraft
from content0.llm.client import LLMInvalidOutput

DRAFT_BATCH = 3
CaptionItem = tuple[PostState, Channel]       # the unit of the draft and review steps


class _Caption(blocks.Reply):
    id: str
    text: str
    why: str = ""


class _DraftReply(blocks.Reply):
    captions: list[_Caption]


def caption_items(posts: list[PostState]) -> list[list[CaptionItem]]:
    """Groups of at most three captions; a post's channels stay together."""
    groups: list[list[CaptionItem]] = []
    for post in posts:
        items: list[CaptionItem] = [(post, channel) for channel in post.request.channels]
        groups.extend(items[index:index + DRAFT_BATCH] for index in range(0, len(items), DRAFT_BATCH))
    return groups


def item_ids(items: list[CaptionItem]) -> dict[str, CaptionItem]:
    return {f"c{number}": item for number, item in enumerate(items, start=1)}


async def draft_batch(run: Run, items: list[CaptionItem]) -> None:
    """The captions of one post (all, or one after a split). Raises ``LLMError`` when one is missing."""
    post = items[0][0]
    ids = item_ids(items)
    listing = "\n".join(
        f"### CAPTION {item_id} for {channel_info(channel).label} (at most {channel_info(channel).caption_limit} "
        "characters)" for item_id, (_, channel) in ids.items())
    reply: _DraftReply = await blocks.ask(run, post.bundle, "draft", {
        "context": blocks.writing_context(post),
        "platform_rules": blocks.platform_rules(post.bundle, [channel for _, channel in items]),
        "captions": listing,
    }, schema=_DraftReply, temperature=0.85)
    by_id = {caption.id.strip().lower(): caption for caption in reply.captions}
    if len(ids) == 1 and len(reply.captions) == 1:
        by_id.setdefault("c1", reply.captions[0])
    if any(item_id not in by_id or not by_id[item_id].text.strip() for item_id in ids):
        raise LLMInvalidOutput("The writer skipped some captions.")
    for item_id, (_, channel) in ids.items():
        written = by_id[item_id]
        post.captions[channel] = CaptionDraft(channel=channel, text=written.text.strip(), why=written.why.strip())


def flag_missing_caption(item: CaptionItem, _error: Exception) -> None:
    """A caption that could not be written is kept as an empty caption with a flag."""
    post, channel = item
    post.captions[channel] = CaptionDraft(channel=channel, text="", flags=[
        f"The caption could not be written for {channel_info(channel).label}: use Refine."])


def close_draft(post: PostState) -> None:
    """A post with no caption at all fails (``draft_failed``)."""
    if post.alive and not any(caption.text for caption in post.captions.values()):
        post.fail("draft_failed", "No caption could be written for this post.",
                  "Try again, or change the direction and regenerate.")
