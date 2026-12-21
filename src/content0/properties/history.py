"""Social post history by paste or CSV (A68). Parsing is pure: every post becomes a ``HistoryPost`` or an
``ImportLineError`` with its 1-based line number, so one malformed row never stops the rest.

Paste: posts are separated by a line that holds only ``---``; a post whose first line is a date (``YYYY-MM-DD``)
takes it as its date, and a line that is only a URL is its link. CSV: a header row with ``date`` and ``text``,
optionally ``link`` and ``format``; the header is line 1. In a CSV every row needs a valid date (A93).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass

from content0.contracts.properties import ImportLineError

FORMATS = ("image", "carousel", "video")
_DATE_LINE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_URL_LINE = re.compile(r"^https?://\S+$", re.I)
MAX_POST_CHARS = 20_000


@dataclass
class HistoryPost:
    line: int
    text: str
    published_on: dt.date | None
    link: str | None
    format: str | None


def _date(value: str) -> dt.date | None:
    """``YYYY-MM-DD`` or an ISO 8601 date and time (its date part). None when it is neither."""
    value = value.strip()
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        pass
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def parse_paste(text: str) -> tuple[list[HistoryPost], list[ImportLineError]]:
    posts: list[HistoryPost] = []
    errors: list[ImportLineError] = []
    block: list[tuple[int, str]] = []

    def close() -> None:
        lines = [(number, line) for number, line in block if line.strip()]
        block.clear()
        if not lines:
            return
        start = lines[0][0]
        published: dt.date | None = None
        first = lines[0][1].strip()
        if _DATE_LINE.match(first):
            published = _date(first)
            if published is None:
                errors.append(ImportLineError(line=start, message=f"{first} is not a real date."))
                return
            lines = lines[1:]
        link: str | None = None
        kept: list[str] = []
        for _number, line in lines:
            if link is None and _URL_LINE.match(line.strip()):
                link = line.strip()
            else:
                kept.append(line.rstrip())
        body = "\n".join(kept).strip()
        if not body:
            errors.append(ImportLineError(line=start, message="This post has no text."))
            return
        posts.append(HistoryPost(line=start, text=body[:MAX_POST_CHARS], published_on=published, link=link,
                                 format=None))

    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == "---":
            close()
        else:
            block.append((number, line))
    close()
    return posts, errors


def parse_csv(text: str) -> tuple[list[HistoryPost], list[ImportLineError]]:
    """Rows of a CSV export. A row with a missing or invalid field is reported with its line number."""
    posts: list[HistoryPost] = []
    errors: list[ImportLineError] = []
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    try:
        header = next(reader)
    except (StopIteration, csv.Error):
        return [], [ImportLineError(line=1, message="The file is empty.")]
    columns = {name.strip().lower(): index for index, name in enumerate(header)}
    if "date" not in columns or "text" not in columns:
        return [], [ImportLineError(line=1, message="The header must name the columns date and text.")]
    previous_end = reader.line_num
    while True:
        start = previous_end + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            errors.append(ImportLineError(line=start, message=f"This row cannot be read ({exc})."))
            previous_end = reader.line_num
            continue
        previous_end = reader.line_num
        if not any(cell.strip() for cell in row):
            continue

        def cell(name: str, row: list[str] = row) -> str:
            index = columns.get(name)
            return row[index].strip() if index is not None and index < len(row) else ""

        if len(row) > len(header):
            errors.append(ImportLineError(line=start, message=f"This row has {len(row)} fields; the header has "
                                                              f"{len(header)}."))
            continue
        published = _date(cell("date"))
        if published is None:
            shown = cell("date") or "nothing"
            errors.append(ImportLineError(line=start, message=f"The date is {shown}; use YYYY-MM-DD."))
            continue
        body = cell("text")
        if not body:
            errors.append(ImportLineError(line=start, message="The text is empty."))
            continue
        link = cell("link") or None
        if link and not _URL_LINE.match(link):
            errors.append(ImportLineError(line=start, message="The link is not a web address."))
            continue
        kind = cell("format").lower() or None
        if kind is not None and kind not in FORMATS:
            errors.append(ImportLineError(line=start, message="The format must be image, carousel or video."))
            continue
        posts.append(HistoryPost(line=start, text=body[:MAX_POST_CHARS], published_on=published, link=link,
                                 format=kind))
    return posts, errors


def title_of(text: str) -> str:
    """The first line of a post, shortened: the item's title."""
    first = " ".join((text.strip().splitlines() or [""])[0].split())
    return first if len(first) <= 120 else first[:117].rstrip() + "..."
