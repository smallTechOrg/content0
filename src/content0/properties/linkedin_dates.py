"""A231: when a LinkedIn post really went live.

A LinkedIn post has two ids, and each carries a time (the id shifted right by 22 bits is milliseconds since 1970):

* ``urn:li:share`` / ``urn:li:ugcPost``: when the post was *created*. For a post scheduled in LinkedIn's own
  scheduler that is when it was scheduled, days or weeks before anybody saw it. This is the only id (and the only
  date) the posting service gives.
* ``urn:li:activity``: when it went *live*. LinkedIn's own pages show this one.

So a date read from the posting service is kept but not trusted, until a second source that names the activity
(LinkedIn's page export, or a list of the page's posts) confirms or corrects it. The two are matched by text, one to
one, and a post never goes live before it was created. Nothing here calls LinkedIn.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import unquote

URN = re.compile(r"(?:urn:li:)?(activity|share|ugcPost)[:-](\d{18,20})(?!\d)", re.I)
SLACK = dt.timedelta(minutes=5)         # the two ids of a post made on the spot are a second or so apart
MATCH_CHARS = 40                        # an export cuts the text short, so only the opening is compared
MIN_CHARS = 12
FIRST = dt.datetime(2012, 1, 1, tzinfo=dt.UTC)
LAST = dt.datetime(2100, 1, 1, tzinfo=dt.UTC)


def id_time(link: str | None, *kinds: str) -> dt.datetime | None:
    """The time inside the id a link or URN carries, for these kinds of id (any kind when none is named)."""
    wanted = {kind.lower() for kind in kinds}
    for kind, number in URN.findall(unquote(link or "")):
        if wanted and kind.lower() not in wanted:
            continue
        at = dt.datetime.fromtimestamp((int(number) >> 22) / 1000, dt.UTC)
        if FIRST < at < LAST:
            return at
    return None


def live_time(link: str | None) -> dt.datetime | None:
    """When the post went live, if the link names its activity; None for a share or ugcPost link."""
    return id_time(link, "activity")


def created_time(link: str | None) -> dt.datetime | None:
    return id_time(link, "share", "ugcPost")


def _link_key(link: str | None) -> str:
    text = unquote(link or "")
    found = URN.search(text)
    return found.group(2) if found else text.split("?")[0].rstrip("/").lower()


def same_link(left: str | None, right: str | None) -> bool:
    """Whether two links (or a link and a URN) name the same post: by its LinkedIn id, else by the address."""
    return bool(left and right) and _link_key(left) == _link_key(right)


def opening(text: str | None) -> str:
    """The start of a post, comparable across sources: letters and digits only, no case, no "hashtag" label."""
    plain = re.sub(r"hashtag\s*#", "#", unicodedata.normalize("NFKC", text or "")).casefold()
    return "".join(char for char in plain if char.isalnum())


def same_text(left: str, right: str) -> bool:
    """Whether two openings are the same post's (either may be cut short)."""
    size = min(len(left), len(right), MATCH_CHARS)
    return left == right if size < MIN_CHARS else left[:size] == right[:size]


@dataclass(frozen=True)
class Known[T]:
    """One side of the match: something with a text and the time in its id."""

    of: T
    text: str
    at: dt.datetime


def pair[T, U](created: Iterable[Known[T]], live: Iterable[Known[U]]) -> list[tuple[Known[T], Known[U]]]:
    """Each created post with the activity it went live as. The same text posted twice is paired in order: the
    first one created takes the first one that went live after it."""
    left = [(item, opening(item.text)) for item in sorted(live, key=lambda item: item.at)]
    pairs = []
    for item in sorted(created, key=lambda item: item.at):
        text = opening(item.text)
        if not text:
            continue
        found = next((index for index, (other, words) in enumerate(left)
                      if words and other.at >= item.at - SLACK and same_text(text, words)), None)
        if found is not None:
            pairs.append((item, left.pop(found)[0]))
    return pairs
