"""P4-X: a LinkedIn page's analytics export (Analytics -> Content -> Export) imported into a LinkedIn property.

LinkedIn's file is XLS or XLSX (a CSV saved from it works too). Its headers vary by date and language setting, so
columns are matched tolerantly by their normalised names, and the answer says which were found and which were
ignored (A220). The header row is the first row (in the first sheets) that names a post link; LinkedIn puts a
note above it. Each data row becomes a property item (text, link, date), so it counts as "already said" and
reaches planning like pasted history; its numbers are kept on the item (``property_item.metrics``). Importing again
updates rows in place, matched by post link. Rows that cannot be read are reported by line, in plain words.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from typing import Any

from content0.errors import ValidationFailed

MAX_ROWS = 5000
MAX_BYTES = 20 * 1024 * 1024
HELP = ("On LinkedIn, open your page as an admin -> Analytics -> Content -> Export, pick the period, and download "
        "the file. Upload it here as it is (XLS, XLSX or CSV).")

# normalised header -> field. Normalising: lower case, letters and digits only.
ALIASES: dict[str, str] = {
    "postlink": "link", "posturl": "link", "link": "link", "url": "link", "updatelink": "link", "permalink": "link",
    "posttitle": "text", "title": "text", "posttext": "text", "updatetext": "text", "text": "text",
    "commentary": "text", "content": "text", "post": "text",
    "createddate": "date", "date": "date", "postdate": "date", "posteddate": "date", "created": "date",
    "publisheddate": "date", "postedat": "date",
    "posttype": "post_type", "contenttype": "content_type", "type": "post_type",
    "impressions": "impressions", "views": "views", "videoviews": "views", "clicks": "clicks", "ctr": "ctr",
    "clickthroughrate": "ctr", "likes": "reactions", "reactions": "reactions", "comments": "comments",
    "reposts": "shares", "shares": "shares", "follows": "follows", "engagementrate": "engagement_rate",
}
COUNTS = ("impressions", "views", "clicks", "reactions", "comments", "shares", "follows")
RATES = ("ctr", "engagement_rate")
LABELS = {"link": "post link", "text": "post text", "date": "date", "post_type": "post type",
          "content_type": "content type", "engagement_rate": "engagement rate", "ctr": "CTR"}


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


@dataclass
class ExportRow:
    line: int
    link: str
    text: str
    published: dt.datetime | None
    kind: str | None
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedExport:
    rows: list[ExportRow]
    errors: list[tuple[int, str]]
    found: list[str]                # fields matched, in plain words
    ignored: list[str]              # headers in the file that content0 does not use


def _sheets(data: bytes, filename: str) -> list[list[list[Any]]]:
    """Every sheet as rows of cell values (strings, numbers, dates)."""
    name = filename.lower()
    if data[:4] == b"PK\x03\x04" or name.endswith(".xlsx"):
        import openpyxl

        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001 - any broken file is "cannot be read"
            raise ValidationFailed("This XLSX file could not be read. Download the export again.") from exc
        return [[list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets]
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.endswith(".xls"):
        import xlrd

        try:
            book = xlrd.open_workbook(file_contents=data)
        except Exception as exc:  # noqa: BLE001
            raise ValidationFailed("This XLS file could not be read. Download the export again.") from exc
        sheets = []
        for sheet in book.sheets():
            rows = []
            for index in range(sheet.nrows):
                values = []
                for cell in sheet.row(index):
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        values.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                    else:
                        values.append(cell.value)
                rows.append(values)
            sheets.append(rows)
        return sheets
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    if "," not in text and ";" not in text and "\t" not in text:
        raise ValidationFailed("Upload the LinkedIn export as XLS, XLSX or CSV.")
    # the separator is read off the lines, not guessed from the texts: posts hold commas and line breaks of their own
    head = [line for line in text.splitlines() if line.strip()][:15]
    separator = max(",;\t", key=lambda mark: max((line.count(mark) for line in head if _names_link(line, mark)),
                                                 default=-1))
    return [[row for row in csv.reader(io.StringIO(text), delimiter=separator)]]


def _names_link(line: str, separator: str) -> bool:
    return any(_field(cell.strip().strip('"')) == "link" for cell in line.split(separator))


# Headers with extra words ("Click through rate (CTR)", "Impressions (organic)"): the first part found wins.
CONTAINS: tuple[tuple[str, str], ...] = (
    ("ctr", "ctr"), ("clickthrough", "ctr"), ("engagementrate", "engagement_rate"), ("postlink", "link"),
    ("posturl", "link"), ("posttitle", "text"), ("createddate", "date"), ("posttype", "post_type"),
    ("contenttype", "content_type"), ("impressions", "impressions"), ("videoviews", "views"), ("views", "views"),
    ("clicks", "clicks"), ("likes", "reactions"), ("reactions", "reactions"), ("comments", "comments"),
    ("reposts", "shares"), ("shares", "shares"), ("follows", "follows"),
)


def _field(cell: Any) -> str | None:
    name = _norm(cell)
    if not name:
        return None
    if name in ALIASES:
        return ALIASES[name]
    return next((value for part, value in CONTAINS if part in name), None)


def _header(rows: list[list[Any]]) -> tuple[int, dict[int, str], list[str]] | None:
    for index, row in enumerate(rows[:15]):
        mapped: dict[int, str] = {}
        for column, cell in enumerate(row):
            name = _field(cell)
            if name and name not in mapped.values():
                mapped[column] = name
        if "link" in mapped.values():
            ignored = [str(cell).strip() for column, cell in enumerate(row)
                       if str(cell or "").strip() and column not in mapped]
            return index, mapped, ignored
    return None


def _number(value: Any, *, rate: bool = False) -> float | int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "").replace(" ", "")
        percent = text.endswith("%")
        text = text.rstrip("%").strip()
        try:
            number = float(text)
        except ValueError:
            raise ValueError(f"{value!r} is not a number") from None
        if percent:
            number /= 100
    if number < 0:
        raise ValueError(f"{value!r} is below zero")
    if rate:
        return round(number / 100 if number > 1 else number, 6)
    return int(round(number))


def _date(value: Any) -> dt.datetime | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, dt.datetime):
        found = value
    elif isinstance(value, dt.date):
        found = dt.datetime(value.year, value.month, value.day, 12)
    else:
        text = str(value).strip()
        found = None
        for pattern in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                        "%b %d, %Y", "%d %b %Y"):
            try:
                found = dt.datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
        if found is None:
            raise ValueError(f"{text!r} is not a date (for example 12/20/2026 or 2026-12-20)")
        if found.hour == 0 and found.minute == 0:
            found = found.replace(hour=12)
    return found if found.tzinfo else found.replace(tzinfo=dt.UTC)


def parse(data: bytes, filename: str) -> ParsedExport:
    if not data:
        raise ValidationFailed("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ValidationFailed("The file is larger than 20 MB.")
    for sheet in _sheets(data, filename):
        found = _header(sheet)
        if found is None:
            continue
        start, mapped, ignored = found
        if any(re.match(r"^https?://", name) for name in ignored):      # "Post URL | https://…": a report, not a list
            raise ValidationFailed("This is LinkedIn's report of one post, not the list of the page's posts.",
                                   hint=HELP)
        rows: list[ExportRow] = []
        errors: list[tuple[int, str]] = []
        seen: set[str] = set()
        for offset, values in enumerate(sheet[start + 1:], start=start + 2):
            cells = {name: values[column] if column < len(values) else None for column, name in mapped.items()}
            if not any(str(value or "").strip() for value in cells.values()):
                continue
            if len(rows) >= MAX_ROWS:
                errors.append((offset, f"Only {MAX_ROWS} posts are read at a time."))
                break
            link = str(cells.get("link") or "").strip()
            if not re.match(r"^https?://", link):
                errors.append((offset, "This row has no post link (an address starting with https://)."))
                continue
            if link.rstrip("/") in seen:
                errors.append((offset, "This post link is in the file twice; the first row was used."))
                continue
            try:
                published = _date(cells.get("date"))
                metrics = {name: _number(cells.get(name)) for name in COUNTS if name in cells}
                metrics.update({name: _number(cells.get(name), rate=True) for name in RATES if name in cells})
            except ValueError as exc:
                errors.append((offset, f"This row could not be read: {exc}."))
                continue
            seen.add(link.rstrip("/"))
            kind = str(cells.get("content_type") or cells.get("post_type") or "").strip() or None
            rows.append(ExportRow(line=offset, link=link, text=" ".join(str(cells.get("text") or "").split()),
                                  published=published, kind=kind,
                                  metrics={key: value for key, value in metrics.items() if value is not None}))
        names = list(dict.fromkeys(LABELS.get(name, name) for name in mapped.values()))
        return ParsedExport(rows=rows, errors=errors, found=names, ignored=ignored)
    raise ValidationFailed("No column with the post links was found. Upload the posts export from your page's "
                           "Analytics -> Content -> Export.", hint=HELP)


def item_format(kind: str | None) -> str | None:
    """LinkedIn's post or content type, as content0's format when it says one."""
    value = _norm(kind)
    if "video" in value:
        return "video"
    if "document" in value or "carousel" in value or "pdf" in value:
        return "carousel"
    if "image" in value or "photo" in value:
        return "image"
    return None
