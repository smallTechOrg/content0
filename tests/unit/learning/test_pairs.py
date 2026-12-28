"""Step ``collect``: pairs of (agent version, approved version) and refine instructions since the last run."""

from __future__ import annotations

import datetime as dt

import pytest

from content0.agent.learning.pairs import collect, headlines_of
from content0.clock import utc_now
from content0.errors import NotFound
from content0.tenancy.context import TenantContext
from tests.unit.learning import helpers

NOW = utc_now()


def test_a_pair_holds_only_what_changed_and_the_refine_instructions_in_order(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    edited = helpers.post(alpha, brand_id, agent={"linkedin": helpers.AGENT, "x": "Same on X"},
                          approved={"linkedin": helpers.EDITED, "x": "Same  on X"},
                          headlines=(["Ship faster with fewer meetings and calmer weeks"], ["Ship faster"]),
                          refines=["Make it shorter", "Drop the second hashtag"])
    untouched = helpers.post(alpha, brand_id)
    found = collect(alpha, brand_id)
    assert found.total == 2 and set(found.examined) == {edited, untouched}
    assert [pair.post_id for pair in found.pairs] == [edited]
    pair = found.pairs[0]
    assert [(change.channel, change.agent, change.approved) for change in pair.captions] == [
        ("linkedin", helpers.AGENT, helpers.EDITED)]                       # whitespace-only change on X is no change
    assert pair.headlines == (["Ship faster with fewer meetings and calmer weeks"], ["Ship faster"])
    assert pair.instructions == ["(LinkedIn company page caption) Make it shorter",
                                 "(LinkedIn company page caption) Drop the second hashtag"]


def test_a_refined_post_without_a_visible_edit_is_still_a_pair(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    helpers.post(alpha, brand_id, refines=["Less salesy"])
    assert [pair.instructions for pair in collect(alpha, brand_id).pairs] == [["(LinkedIn company page caption) "
                                                                               "Less salesy"]]


def test_only_posts_approved_since_the_last_succeeded_run_are_collected(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    old = helpers.edited_posts(alpha, brand_id, 2, start=NOW - dt.timedelta(days=10))
    helpers.learn_job(alpha, brand_id, status="failed", started_at=NOW - dt.timedelta(days=1))
    helpers.learn_job(alpha, brand_id, started_at=NOW - dt.timedelta(days=5))
    new = helpers.edited_posts(alpha, brand_id, 3, start=NOW - dt.timedelta(days=2))
    helpers.post(alpha, brand_id, agent={"linkedin": "a"}, approved={"linkedin": "b"}, status="draft")
    found = collect(alpha, brand_id)
    assert set(found.examined) == set(new) and not set(found.examined) & set(old)
    assert [pair.post_id for pair in found.pairs] == list(reversed(new))   # newest first


def test_collect_is_bounded_and_isolated(alpha: TenantContext, beta: TenantContext,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from content0.agent.learning import pairs

    brand_id = helpers.brand(alpha)
    helpers.edited_posts(alpha, brand_id, 5)
    monkeypatch.setattr(pairs, "MAX_PAIRS", 3)
    assert len(collect(alpha, brand_id).pairs) == 3
    with pytest.raises(NotFound):
        collect(beta, brand_id)


def test_headlines_are_read_from_every_kind_of_visual() -> None:
    assert headlines_of({"headline": "One"}) == ["One"]
    assert headlines_of({"slides": [{"headline": "A"}, {"headline": ""}, "junk"]}) == ["A"]
    assert headlines_of({"scenes": [{"slide": {"headline": "S1"}}, {"hold_ms": 1}]}) == ["S1"]
    assert headlines_of(None) == [] and headlines_of({"slides": "x"}) == []
