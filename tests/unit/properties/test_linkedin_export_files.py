"""P4-X: the files people really upload: a CSV with whole post texts, and LinkedIn's report of a single post."""

from __future__ import annotations

import csv
import io

import openpyxl
import pytest

from content0.errors import ValidationFailed
from content0.properties import linkedin_export

LINK = "https://www.linkedin.com/feed/update/urn:li:activity:{}"
TEXT = 'Three lessons, one mistake; and a "quote".\n\nLine two, with commas, and more.\n\nLine three.'


@pytest.mark.parametrize("separator", [",", ";", "\t"])
def test_a_csv_with_line_breaks_and_commas_in_the_texts_is_read(separator: str) -> None:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=separator)
    writer.writerow(["Post link", "Created date", "Post title"])
    for number in range(3):
        writer.writerow([LINK.format(7541812462757785600 + number), "2026-12-24", TEXT])
    parsed = linkedin_export.parse(out.getvalue().encode(), "posts.csv")
    assert not parsed.errors and len(parsed.rows) == 3
    assert parsed.rows[0].text == " ".join(TEXT.split())
    assert parsed.rows[0].published is not None and parsed.rows[0].published.date().isoformat() == "2026-12-24"


def test_the_report_of_a_single_post_is_refused_in_plain_words() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    for row in (["Post URL", "https://www.linkedin.com/posts/someone_a-post-share-7539209246727356417-37_w"],
                ["Post Date", "Dec 17, 2026"], ["Impressions", 120], [None, None],
                ["Link in the post", None], ["https://example.com/a-page", 3]):
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    with pytest.raises(ValidationFailed) as caught:
        linkedin_export.parse(out.getvalue(), "SinglePostAnalytics_Someone_1.xlsx")
    assert "one post" in caught.value.message
