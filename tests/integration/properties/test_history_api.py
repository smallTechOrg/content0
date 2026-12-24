"""Social post history by CSV and paste (A68): line-numbered errors, duplicates, indexing, coverage input."""

from __future__ import annotations

from content0.properties.context import already_said
from tests.integration.properties.conftest import Desk, fixture_bytes

PASTE = """2026-12-01
Fewer meetings, more shipping: our release cycle went from 14 days to 3.
https://www.linkedin.com/posts/northwind-1
---
We automated 120 test scenarios. The suite runs in 11 minutes.
---
2026-13-45
A post with a date that does not exist.
---
https://www.linkedin.com/posts/only-a-link
---

2026-11-20
Our testers now lead accessibility reviews.
"""


def _social(desk: Desk) -> dict:
    return desk.add(kind="linkedin", url="https://www.linkedin.com/company/northwind")


def test_a_csv_of_25_posts_lists_25_items_and_reports_the_malformed_row_by_its_line(desk: Desk) -> None:
    prop = _social(desk)
    text = fixture_bytes("history.csv").decode()
    result = desk.call("POST", f"/api/properties/{prop['id']}/history", json={"format": "csv", "text": text})["data"]
    assert result["imported"] == 25 and result["skipped_duplicates"] == 0
    assert result["errors"] == [{"line": 15, "message": "The date is 12/31/2026; use YYYY-MM-DD."}]
    listed = desk.items(prop["id"], limit=50)
    assert listed["total"] == 25 and len(listed["items"]) == 25
    assert desk.prop(prop["id"])["item_count"] == 25
    dates = [item["published_at"] for item in listed["items"]]
    assert dates == sorted(dates, reverse=True)
    seven = next(item for item in listed["items"] if item["url"] == "https://linkedin.example/posts/7")
    assert seven["origin"] == "csv" and seven["format"] == "video" and seven["published_at"] == "2026-11-08T12:00:00Z"
    assert seven["title"] == 'Post 7: a note with a comma, and a "quote" inside.'
    detail = desk.call("GET", f"/api/properties/{prop['id']}/items/{seven['id']}")["data"]
    assert detail["text"].endswith("It runs over two lines.")

    again = desk.call("POST", f"/api/properties/{prop['id']}/history", json={"format": "csv", "text": text})["data"]
    assert again["imported"] == 0 and again["skipped_duplicates"] == 25 and len(again["errors"]) == 1
    assert desk.items(prop["id"])["total"] == 25


def test_pasted_history_takes_dates_and_links_and_reports_bad_posts(desk: Desk) -> None:
    prop = _social(desk)
    result = desk.call("POST", f"/api/properties/{prop['id']}/history", json={"format": "paste", "text": PASTE})["data"]
    assert result["imported"] == 3
    assert result["errors"] == [{"line": 7, "message": "2026-13-45 is not a real date."},
                                {"line": 10, "message": "This post has no text."}]
    items = desk.items(prop["id"])["items"]
    assert [(item["published_at"], item["url"]) for item in items] == [
        ("2026-12-01T12:00:00Z", "https://www.linkedin.com/posts/northwind-1"),
        ("2026-11-20T12:00:00Z", None),
        (None, None),
    ]
    assert items[0]["title"].startswith("Fewer meetings") and items[0]["origin"] == "paste"
    found = already_said(desk.ctx, desk.brand_id, "release cycle days")
    assert found and found[0].item_id == items[0]["id"] and found[0].property_name == "northwind"


def test_a_csv_without_the_needed_header_and_a_website_history_are_refused(desk: Desk) -> None:
    prop = _social(desk)
    result = desk.call("POST", f"/api/properties/{prop['id']}/history",
                       json={"format": "csv", "text": "when,body\n2026-12-01,Hello\n"})["data"]
    assert result == {"imported": 0, "skipped_duplicates": 0,
                      "errors": [{"line": 1, "message": "The header must name the columns date and text."}]}
    desk.feed()
    blog = desk.add(url="https://northwind.example/feed.xml")
    refused = desk.call("POST", f"/api/properties/{blog['id']}/history",
                        json={"format": "csv", "text": "date,text\n2026-12-01,Hello\n"}, expect=409)
    assert refused["error"]["code"] == "conflict"
    desk.call("POST", f"/api/properties/{prop['id']}/history", json={"format": "tsv", "text": "x"}, expect=422)
