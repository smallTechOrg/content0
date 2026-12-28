"""The arithmetic of coverage targets and the search index helpers."""

from __future__ import annotations

import datetime as dt

import pytest

from content0.contracts.brand import Pillar
from content0.properties.coverage import pillar_shares, weekday_count
from content0.properties.index import bm25_rank, content_hash, topics_of


@pytest.mark.parametrize(("pillars", "expected"), [
    ([], {None: 1.0}),
    ([Pillar(name="A", share=0.5), Pillar(name="B", share=0.3), Pillar(name="C")], {"A": 0.5, "B": 0.3, "C": 0.2}),
    ([Pillar(name="A"), Pillar(name="B")], {"A": 0.5, "B": 0.5}),
    ([Pillar(name="A", share=0.8), Pillar(name="B", share=0.8)], {"A": 0.5, "B": 0.5}),
    ([Pillar(name="A", share=0.2), Pillar(name="B", share=0.2)], {"A": 0.5, "B": 0.5}),
    ([Pillar(name="A", share=1.0), Pillar(name="B")], {"A": 1.0, "B": 0.0}),
])
def test_pillar_shares(pillars: list[Pillar], expected: dict) -> None:
    assert pillar_shares(pillars) == pytest.approx(expected)


def test_weekday_count_matches_a_walk_over_the_days() -> None:
    start = dt.date(2026, 12, 3)
    for length in (1, 6, 7, 30, 90):
        end = start + dt.timedelta(days=length - 1)
        for weekday in range(7):
            walked = sum(1 for n in range(length) if (start + dt.timedelta(days=n)).weekday() == weekday)
            assert weekday_count(start, end, weekday) == walked
    assert weekday_count(start, start - dt.timedelta(days=1), 0) == 0


def test_index_helpers() -> None:
    assert content_hash("https://a", "x") != content_hash(None, "x") and len(content_hash(None, "x")) == 64
    assert topics_of("release release cycle cycle cycle meetings", ["Delivery", "delivery", " Culture "]) == [
        "Delivery", "Culture"]
    assert topics_of("release release cycle cycle cycle meetings") == ["cycle", "release", "meetings"]
    ranked = bm25_rank("release cycle", ["release cycle days", "accessibility testers", "cycle"])
    assert [index for _score, index in ranked] == [0, 2]
    assert bm25_rank("the and", ["release"]) == []
