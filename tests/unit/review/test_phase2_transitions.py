"""The Phase 2 rows of the status table through the service (api.md › Status rules, A70)."""

from __future__ import annotations

import pytest

from content0.contracts.api import StatusChange
from content0.errors import Conflict, Forbidden
from content0.posts import service, status
from content0.posts.status import REQUEST_CHANGES_ONLY
from tests.unit.posts.helpers import make_brand, post_row, running_job, seed_post
from tests.unit.review.helpers import status_audit


def _move(ctx, post_id, target, reason=None):
    return status.change_status(ctx, post_id, StatusChange(status=target, override_reason=reason))


def test_changes_requested_moves_back_to_review_or_draft_for_an_editor(alpha, wiring, jobs, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    one = seed_post(editor, wiring, brand_id, status="changes_requested")
    two = seed_post(editor, wiring, brand_id, status="changes_requested")

    assert _move(editor, one.id, "in_review").status == "in_review"
    assert _move(editor, two.id, "draft").status == "draft"
    assert status_audit(alpha, one.id) == [{"from": "changes_requested", "to": "in_review"}]
    revisions, _ = service.list_revisions(alpha, one.id)
    assert (revisions[0].kind, revisions[0].summary) == ("status", "Resubmitted for review")


def test_resubmitting_needs_a_rendered_visual(alpha, wiring, jobs):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="changes_requested", asset_status="failed")
    with pytest.raises(Conflict, match="visual"):
        _move(alpha, seeded.id, "in_review")
    assert post_row(alpha, seeded.id).status == "changes_requested"


def test_the_status_route_cannot_request_changes(alpha, wiring, jobs, make_ctx):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    for who in (alpha, make_ctx("alpha", "editor")):
        with pytest.raises(Conflict) as refused:
            _move(who, seeded.id, "changes_requested")
        assert refused.value.message == REQUEST_CHANGES_ONLY
    assert post_row(alpha, seeded.id).status == "in_review"


@pytest.mark.parametrize("source", ["draft", "in_review", "changes_requested", "approved"])
def test_an_admin_archives_any_post_and_restores_it_to_draft(alpha, wiring, jobs, make_ctx, source):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status=source)
    with pytest.raises(Forbidden):
        _move(make_ctx("alpha", "editor"), seeded.id, "archived")

    archived = _move(alpha, seeded.id, "archived")
    assert archived.status == "archived" and archived.approval is None
    assert archived.allowed_transitions == ["draft"]
    with pytest.raises(Conflict):
        _move(alpha, seeded.id, "archived")
    with pytest.raises(Forbidden):
        _move(make_ctx("alpha", "editor"), seeded.id, "draft")
    assert _move(alpha, seeded.id, "draft").status == "draft"
    assert status_audit(alpha, seeded.id) == [{"from": source, "to": "archived"}, {"from": "archived", "to": "draft"}]


def test_nothing_moves_while_a_job_runs(alpha, wiring, jobs):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="changes_requested")
    running_job(alpha, seeded.id)
    for target in ("archived", "in_review", "draft"):
        with pytest.raises(Conflict, match="still working"):
            _move(alpha, seeded.id, target)


def test_a_content_edit_keeps_changes_requested_but_withdraws_an_approval(alpha, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    asked = seed_post(alpha, wiring, brand_id, status="changes_requested")
    approved = seed_post(alpha, wiring, brand_id, status="approved")

    assert service.set_caption(alpha, asked.id, "x", "Shorter now.").status == "changes_requested"
    edited = service.set_caption(alpha, approved.id, "x", "Shorter now.")
    assert edited.status == "draft" and edited.approval is None
    assert status_audit(alpha, approved.id)[-1]["to"] == "draft"
