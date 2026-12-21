"""History parsing (A68): every malformed post is reported with its 1-based line and the rest is kept."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from content0.properties import history

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "properties"


def test_the_csv_fixture_has_25_posts_and_one_malformed_row_on_line_15() -> None:
    posts, errors = history.parse_csv((FIXTURES / "history.csv").read_text())
    assert len(posts) == 25
    assert [(e.line, e.message) for e in errors] == [(15, "The date is 12/31/2026; use YYYY-MM-DD.")]
    seven = posts[6]
    assert seven.line == 8 and seven.text.endswith("two lines.") and seven.published_on == dt.date(2026, 11, 8)
    assert posts[7].line == 10                                     # the quoted post took two lines
    assert {post.format for post in posts} == {"image", "carousel", "video", None}


def test_csv_rows_are_checked_field_by_field() -> None:
    text = ("Date,Text,Link,Format\n"
            "2026-12-01,Fine,https://x.com/a,image\n"
            "2026-12-02,,https://x.com/b,image\n"
            "2026-12-03,Bad link,ftp://x.com/c,\n"
            "2026-12-04,Bad format,,reel\n"
            "2026-12-05,Too,many,fields,here\n"
            "\n"
            "2026-12-06T08:00:00Z,An ISO instant,,\n")
    posts, errors = history.parse_csv(text)
    assert [(post.line, post.text, post.published_on) for post in posts] == [
        (2, "Fine", dt.date(2026, 12, 1)), (8, "An ISO instant", dt.date(2026, 12, 6))]
    assert [(e.line, e.message) for e in errors] == [
        (3, "The text is empty."), (4, "The link is not a web address."),
        (5, "The format must be image, carousel or video."), (6, "This row has 5 fields; the header has 4.")]


def test_a_csv_without_date_and_text_columns_or_empty_is_one_error_on_line_1() -> None:
    assert history.parse_csv("when,body\n2026-01-01,Hi\n")[1][0].line == 1
    assert history.parse_csv("")[1][0].message == "The file is empty."


def test_paste_splits_on_dashes_and_takes_a_leading_date_and_a_link_line() -> None:
    text = ("2026-12-01\nFirst post\nsecond line\nhttps://example.com/p/1\n---\n"
            "No date here\n  ---  \n2026-02-30\nImpossible date\n---\n---\n\nLast one")
    posts, errors = history.parse_paste(text)
    assert [(p.line, p.text, p.published_on, p.link) for p in posts] == [
        (1, "First post\nsecond line", dt.date(2026, 12, 1), "https://example.com/p/1"),
        (6, "No date here", None, None),
        (13, "Last one", None, None),
    ]
    assert [(e.line, e.message) for e in errors] == [(8, "2026-02-30 is not a real date.")]


def test_titles_are_the_first_line_shortened() -> None:
    assert history.title_of("  Hello   world \nmore") == "Hello world"
    assert len(history.title_of("x" * 400)) == 120
