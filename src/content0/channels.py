"""Platform facts. Channels are content targets only: content0 calls no network API (A52)."""

from __future__ import annotations

from dataclasses import dataclass

from content0.contracts.base import Channel


@dataclass(frozen=True)
class ChannelInfo:
    key: Channel
    label: str
    caption_limit: int          # characters
    hashtag_limit: int | None   # None = no platform limit
    max_images: int             # images in one multi-image post
    document_carousel: bool     # a carousel is posted as a PDF document


CHANNELS: dict[str, ChannelInfo] = {
    "linkedin": ChannelInfo("linkedin", "LinkedIn company page", 3000, None, 20, True),
    "x": ChannelInfo("x", "X", 280, None, 4, False),
    "instagram": ChannelInfo("instagram", "Instagram", 2200, 30, 10, False),
}
CHANNEL_ORDER: tuple[Channel, ...] = ("linkedin", "x", "instagram")


def channel_info(channel: str) -> ChannelInfo:
    return CHANNELS[channel]


def caption_limit(channel: str) -> int:
    return CHANNELS[channel].caption_limit
