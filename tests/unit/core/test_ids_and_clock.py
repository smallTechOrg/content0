from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

from content0.clock import ensure_utc, iso_z, utc_now
from content0.ids import new_id


def test_an_id_is_its_prefix_plus_twenty_base32_characters() -> None:
    value = new_id("po_")
    assert re.fullmatch(r"po_[a-z2-7]{20}", value)


def test_ids_do_not_repeat() -> None:
    assert len({new_id("x_") for _ in range(2000)}) == 2000


def test_now_is_timezone_aware_utc() -> None:
    now = utc_now()
    assert now.tzinfo is not None and now.utcoffset() == timedelta(0)


def test_timestamps_serialise_as_iso_8601_ending_in_z() -> None:
    assert iso_z(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02T03:04:05Z"
    plus_two = timezone(timedelta(hours=2))
    assert iso_z(datetime(2026, 1, 2, 5, 4, 5, tzinfo=plus_two)) == "2026-01-02T03:04:05Z"


def test_naive_datetimes_are_taken_as_utc() -> None:
    assert ensure_utc(datetime(2026, 1, 2)).tzinfo is UTC
