"""Hashtag reading and the notes of the ready-to-post pack."""

from __future__ import annotations

import pytest

from content0.posts.pack import extract_hashtags
from content0.posts.service import limit_flags


def test_hashtags_are_read_in_order_and_once_whatever_their_case():
    assert extract_hashtags("Ship faster. #DevTools #AI #devtools") == ["#DevTools", "#AI"]


@pytest.mark.parametrize(("text", "expected"), [
    ("", []),
    ("No tags at all.", []),
    ("#start and #end", ["#start", "#end"]),
    ("#snake_case #with2digits #2026goals", ["#snake_case", "#with2digits", "#2026goals"]),
    ("Line one #one\nline two\t#two,#three.", ["#one", "#two", "#three"]),
    ("(#brackets) \"#quoted\" #dash-ed", ["#brackets", "#quoted", "#dash"]),
    ("We are #1 and issue #42 is closed", []),
    ("See https://example.com/page#section and mail a#b", []),
    ("Entity &#39; and &#x27; are not tags", []),
    ("# alone, ## double, #", []),
    ("#Ünïcode #日本語 #café", ["#Ünïcode", "#日本語", "#café"]),
    ("#AI #ai #Ai #AI", ["#AI"]),
    ("#a#b", ["#a"]),
    ("<script>#xss</script>", ["#xss"]),
])
def test_hashtag_edge_cases(text, expected):
    assert extract_hashtags(text) == expected


def test_a_caption_within_the_limits_has_no_flags():
    assert limit_flags("x", "y" * 280) == []
    assert limit_flags("linkedin", "y" * 3000) == []
    assert limit_flags("instagram", " ".join(f"#t{n}x" for n in range(30))) == []


def test_a_caption_over_a_limit_is_flagged_with_the_numbers():
    assert limit_flags("x", "y" * 281) == ["This caption has 281 characters; X allows 280."]
    assert limit_flags("linkedin", "y" * 3001) == [
        "This caption has 3001 characters; LinkedIn company page allows 3000."]
    over = "y" * 2201 + " " + " ".join(f"#t{n}x" for n in range(31))
    assert limit_flags("instagram", over) == [
        f"This caption has {len(over)} characters; Instagram allows 2200.",
        "This caption has 31 hashtags; Instagram allows 30."]
    assert limit_flags("x", " ".join(f"#t{n}" for n in range(40))) == []       # X has no hashtag limit
