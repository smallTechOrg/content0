"""``allowed_transitions`` per status, role and state of the selected visual; small service helpers."""

from __future__ import annotations

import pytest

from content0.contracts.api import StatusChange
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import Conflict, Forbidden
from content0.posts import service, status
from content0.posts.library import _like
from tests.unit.posts.helpers import make_brand, post_row, running_job, seed_post


@pytest.mark.parametrize(("post_status", "role", "expected"), [
    ("draft", "viewer", []), ("draft", "editor", ["in_review"]), ("draft", "admin", ["in_review", "archived"]),
    ("in_review", "viewer", []), ("in_review", "editor", ["draft"]),
    ("in_review", "admin", ["draft", "approved", "changes_requested", "archived"]),
    ("approved", "viewer", []), ("approved", "editor", ["draft"]), ("approved", "admin", ["draft", "archived"]),
    # Phase 2 (api.md › Status rules, A70, A80)
    ("changes_requested", "viewer", []), ("changes_requested", "editor", ["in_review", "draft"]),
    ("changes_requested", "admin", ["in_review", "draft", "archived"]),
    ("archived", "viewer", []), ("archived", "editor", []), ("archived", "admin", ["draft"]),
])
def test_allowed_transitions_follow_the_status_table(alpha, wiring, jobs, make_ctx, post_status, role, expected):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status=post_status)

    detached = post_row(alpha, seeded.id)
    assert status.allowed_transitions(make_ctx("alpha", role), detached) == expected
    with tenant_session(alpha) as session:
        attached = session.get(models.Post, seeded.id)
        assert status.allowed_transitions(make_ctx("alpha", role), attached) == expected


def test_nothing_is_allowed_while_a_job_runs_or_for_another_tenant(alpha, beta, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review")
    row = post_row(alpha, seeded.id)

    with pytest.raises(Exception, match="does not exist"):
        status.allowed_transitions(beta, row)
    running_job(alpha, seeded.id)
    assert status.allowed_transitions(alpha, row) == []
    with pytest.raises(Conflict, match="still working"):
        status.change_status(alpha, seeded.id, StatusChange(status="draft"))


def test_the_service_checks_the_role_itself(alpha, wiring, jobs, make_ctx):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review")
    viewer, editor = make_ctx("alpha", "viewer"), make_ctx("alpha", "editor")

    with pytest.raises(Forbidden):
        service.set_caption(viewer, seeded.id, "x", "Taken over")
    with pytest.raises(Forbidden):
        service.delete_post(viewer, seeded.id)
    with pytest.raises(Forbidden):
        status.change_status(viewer, seeded.id, StatusChange(status="draft"))
    with pytest.raises(Forbidden):
        status.change_status(editor, seeded.id, StatusChange(status="approved"))
    assert post_row(alpha, seeded.id).status == "in_review"


def test_a_title_is_the_first_line_of_the_topic_cut_to_eighty_characters():
    assert service._title_from("  Why   teams ship\nfaster  ") == "Why teams ship"
    long = service._title_from("word " * 40)
    assert len(long) == 80 and long.endswith("…")
    assert service._title_from("abc") == "abc"


def test_search_patterns_escape_the_wildcards():
    assert _like("50%_off\\now") == "%50\\%\\_off\\\\now%"


def test_the_history_keeps_at_most_fifty_revisions_and_always_the_first(alpha, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)

    for number in range(55):
        service.set_caption(alpha, seeded.id, "x", f"Caption number {number}")

    items, total = service.list_revisions(alpha, seeded.id, limit=50)
    assert total == 50 and items[0].number == 56 and items[-1].number == 1
    assert service.get_post(alpha, seeded.id).revision == 56
