"""A231: the time inside LinkedIn's ids, and matching created posts to the activity they went live as. The ids are
real ones from a public company page; their times were checked against the date LinkedIn shows."""

from __future__ import annotations

import datetime as dt

from content0.properties.linkedin_dates import Known, created_time, live_time, opening, pair, same_text

FEED = "https://www.linkedin.com/feed/update/"


def at(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.UTC)


def test_a_scheduled_post_has_two_ids_with_two_times() -> None:
    created = created_time(FEED + "urn:li:share:7533133382369771520")
    live = live_time(FEED + "urn:li:activity:7541087706014142465")
    assert created.replace(microsecond=0) == at(2026, 11, 30, 11, 42, 37)
    assert live.replace(microsecond=0) == at(2026, 12, 22, 10, 30, 15)


def test_each_kind_of_link_only_answers_for_what_it_knows() -> None:
    assert live_time(FEED + "urn:li:share:7533133382369771520") is None
    assert created_time(FEED + "urn:li:activity:7541087706014142465") is None
    assert created_time(FEED + "urn:li:ugcPost:7541228963889782785/").date() == dt.date(2026, 12, 22)
    assert live_time(FEED + "urn%3Ali%3Aactivity%3A7541087706014142465?utm=x").date() == dt.date(2026, 12, 22)
    assert live_time("https://www.linkedin.com/posts/acme_topic-activity-7541087706014142465-AbCd").day == 22
    for link in (None, "", "https://x.com/acme/status/1868000000000000000", FEED + "urn:li:activity:70001"):
        assert live_time(link) is None and created_time(link) is None


def test_openings_match_across_sources() -> None:
    assert opening("We shipped hashtag#local\n\nToday") == opening("We shipped #local Today")
    assert opening("on hashtag #local - the City") == opening("on #local - the City")
    assert same_text(opening("People feel the pressure to use AI. They don\u2019t feel it"),
                     opening("People feel the pressure to use AI. They don't feel"))
    assert not same_text(opening("AI capability isn't plateauing."), opening("AI investment more than doubled"))
    assert not same_text(opening("Hello"), opening("Hello world, this is another post"))      # too short to tell


def test_pairs_are_one_to_one_and_a_post_never_goes_live_before_it_was_created() -> None:
    same = "McKinsey's 2026 survey finds the same 6% of organisations are high performers"
    created = [Known("second", same, at(2026, 10, 31, 12, 10)), Known("first", same, at(2026, 10, 27, 10, 49)),
               Known("late", "Published before it existed? Not this one.", at(2026, 11, 20))]
    live = [Known("12 Nov", same, at(2026, 11, 12, 10, 30)), Known("5 Nov", same, at(2026, 11, 5, 10, 31)),
            Known("early", "Published before it existed? Not this one.", at(2026, 11, 1)),
            Known("other", "Something else entirely, never read", at(2026, 11, 2))]
    assert {left.of: right.of for left, right in pair(created, live)} == {"first": "5 Nov", "second": "12 Nov"}


def test_a_post_without_text_is_never_guessed() -> None:
    assert pair([Known("a", "", at(2026, 1, 1))], [Known("b", "", at(2026, 1, 2))]) == []
