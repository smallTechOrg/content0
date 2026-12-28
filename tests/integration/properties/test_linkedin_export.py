"""P4-X: a LinkedIn page analytics export (Analytics -> Content -> Export) into a LinkedIn property.

The export is synthetic but shaped like LinkedIn's: a note row above the headers, LinkedIn's header names, Excel
dates, percentages for the rates. Nothing is fetched from LinkedIn."""

from __future__ import annotations

import datetime as dt
import io

from openpyxl import Workbook

from content0.properties.context import already_said
from tests.integration.properties.conftest import Desk

HEADERS = ["Post title", "Post link", "Post type", "Campaign name", "Posted by", "Created date", "Audience",
           "Impressions", "Views", "Clicks", "Click through rate (CTR)", "Likes", "Comments", "Reposts", "Follows",
           "Engagement rate", "Content Type"]
PAGE = "https://www.linkedin.com/feed/update/urn:li:activity:"


def row(n: int, title: str, impressions: int, likes: int, *, kind: str = "Image", day: int = 1) -> list:
    return [title, f"{PAGE}{7000 + n}", "Organic", "", "Northwind Studio", dt.datetime(2026, 11, day, 9, 30),
            "All followers", impressions, "", 12 + n, f"{(12 + n) / impressions * 100:.2f}%", likes, 3 + n,
            n, 0, f"{(likes + 3 + n + n) / impressions * 100:.2f}%", kind]


def export(rows: list[list], *, note: bool = True) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "All posts"
    if note:
        sheet.append(["Post data for the period 2026-11-01 to 2026-11-30. Data is updated daily."])
    sheet.append(HEADERS)
    for values in rows:
        sheet.append(values)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def upload(desk: Desk, data: bytes, name: str = "northwind_content.xlsx", expect: int = 200, **form) -> dict:
    response = desk.client.post("/api/properties/linkedin-export", data=form,
                                files={"file": (name, data, "application/octet-stream")})
    assert response.status_code == expect, response.text
    return response.json()


FIRST = [
    row(1, "58% of studios filled more classes after adding online booking. #Studios", 1840, 96, day=3),
    row(2, "Three things we learned running 40 pilates classes a week", 920, 21, kind="Document", day=10),
    row(3, "Behind the scenes: our booking app in 30 seconds", 2600, 140, kind="Video", day=17),
    ["Broken row", "not a link", "Organic", "", "", dt.datetime(2026, 11, 20), "", 10, "", 1, "1%", 1, 0, 0, 0,
     "1%", "Image"],
    row(5, "A row with a bad number", 10, 0, day=21)[:7] + ["lots"] + [""] * 9,
]


def test_an_export_becomes_items_with_numbers_and_counts_as_already_said(desk: Desk) -> None:
    result = upload(desk, export(FIRST), brand_id=desk.brand_id)["data"]

    assert (result["imported"], result["updated"]) == (3, 0)
    assert [error["line"] for error in result["errors"]] == [6, 7]
    assert "no post link" in result["errors"][0]["message"]
    assert "'lots' is not a number" in result["errors"][1]["message"]
    assert {"post link", "post text", "date", "impressions", "views", "clicks", "CTR", "reactions", "comments",
            "shares", "follows", "engagement rate", "post type", "content type"} <= set(result["columns_found"])
    assert {"Campaign name", "Posted by", "Audience"} <= set(result["columns_ignored"])
    prop = desk.prop(result["property_id"])
    assert prop["kind"] == "linkedin"
    items = {item["url"]: item for item in desk.items(result["property_id"], limit=50)["items"]}
    first = items[f"{PAGE}7001"]
    assert first["origin"] == "export" and first["published_at"].startswith("2026-11-03")
    assert first["metrics"]["impressions"] == 1840 and first["metrics"]["reactions"] == 96
    assert first["metrics"]["shares"] == 1 and abs(first["metrics"]["ctr"] - 13 / 1840) < 1e-4
    assert items[f"{PAGE}7002"]["format"] == "carousel" and items[f"{PAGE}7003"]["format"] == "video"
    said = already_said(desk.ctx, desk.brand_id, "studios filled more classes online booking")
    assert any(hit.url == f"{PAGE}7001" for hit in said)


def test_importing_again_updates_rows_in_place_by_link(desk: Desk) -> None:
    first = upload(desk, export(FIRST[:3]), brand_id=desk.brand_id)["data"]
    later = [row(1, "58% of studios filled more classes after adding online booking. #Studios", 3100, 180, day=3),
             row(4, "A new post this week", 500, 9, day=24)]

    again = upload(desk, export(later), property_id=first["property_id"])["data"]

    assert (again["imported"], again["updated"]) == (1, 1)
    items = {item["url"]: item for item in desk.items(first["property_id"], limit=50)["items"]}
    assert len(items) == 4
    assert items[f"{PAGE}7001"]["metrics"]["impressions"] == 3100
    assert items[f"{PAGE}7001"]["metrics"]["reactions"] == 180


def test_a_csv_with_other_header_names_is_read_too(desk: Desk) -> None:
    prop = desk.add(kind="linkedin", url="https://www.linkedin.com/company/northwind")
    text = ("Update text,Update link,Date,Impressions,Reactions,Comments,Shares\n"
            f"Our first post,{PAGE}9001,12/01/2026,\"1,200\",40,5,2\n")
    result = upload(desk, text.encode(), "export.csv", property_id=prop["id"])["data"]
    assert (result["imported"], result["errors"]) == (1, [])
    item = desk.items(prop["id"])["items"][0]
    assert item["metrics"]["impressions"] == 1200 and item["published_at"].startswith("2026-12-01")


def test_files_that_are_not_an_export_are_refused_in_plain_words(desk: Desk) -> None:
    blog = desk.add()
    book = Workbook()
    book.active.append(["Title", "Impressions"])
    book.active.append(["A post", 10])
    out = io.BytesIO()
    book.save(out)
    wrong = upload(desk, out.getvalue(), property_id=blog["id"], expect=422)
    assert "No column with the post links" in wrong["error"]["message"]
    into_blog = upload(desk, export(FIRST[:1]), property_id=blog["id"], expect=409)
    assert "LinkedIn property" in into_blog["error"]["message"]
    assert upload(desk, b"", "empty.xlsx", brand_id=desk.brand_id, expect=422)
