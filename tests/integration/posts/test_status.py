"""Status rules with roles and the approval override (api.md › Status rules)."""

from __future__ import annotations

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from tests.unit.posts.helpers import make_brand, post_row, seed_post

REASON = "The footer source is confirmed by legal."


def _move(api, post_id: str, status: str, **extra):
    return api.post(f"/api/posts/{post_id}/status", json={"status": status, **extra})


def _audit(ctx, post_id: str) -> list[tuple[str, dict]]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.AuditEvent).where(models.AuditEvent.subject_id == post_id)
                               .order_by(models.AuditEvent.created_at)).all()
        return [(row.action, row.data) for row in rows]


def test_a_post_goes_from_draft_through_review_to_approved_and_back(alpha, wiring, jobs, client_as, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(editor, wiring, brand_id)

    submitted = _move(client_as(editor), seeded.id, "in_review")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["data"]["status"] == "in_review"
    assert submitted.json()["data"]["allowed_transitions"] == ["draft"]      # an editor cannot approve

    as_admin = client_as(alpha).get(f"/api/posts/{seeded.id}").json()["data"]
    assert as_admin["allowed_transitions"] == ["draft", "approved", "changes_requested", "archived"]
    approved = _move(client_as(alpha), seeded.id, "approved")
    assert approved.status_code == 200, approved.text
    data = approved.json()["data"]
    assert data["status"] == "approved" and data["allowed_transitions"] == ["draft", "archived"]
    assert data["approval"]["by"] == alpha.actor.sub and data["approval"]["at"].endswith("Z")
    assert "override_reason" not in data["approval"]

    back = _move(client_as(editor), seeded.id, "draft")
    assert back.json()["data"]["status"] == "draft" and back.json()["data"]["approval"] is None
    assert back.json()["data"]["revision"] == 4
    history = client_as(editor).get(f"/api/posts/{seeded.id}/revisions").json()["data"]["items"]
    assert [(r["kind"], r["summary"]) for r in history[:3]] == [
        ("status", "Returned to draft"), ("status", "Approved"), ("status", "Submitted for review")]
    assert [data for action, data in _audit(alpha, seeded.id) if action == "post.status"] == [
        {"from": "draft", "to": "in_review"}, {"from": "in_review", "to": "approved"},
        {"from": "approved", "to": "draft"}]


def test_transitions_outside_the_table_are_refused(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    draft = seed_post(alpha, wiring, brand_id)
    approved = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)

    for post_id, target in ((draft.id, "approved"), (draft.id, "draft"), (approved.id, "in_review"),
                            (approved.id, "approved")):
        response = _move(api, post_id, target)
        assert response.status_code == 409, (post_id, target)
        assert response.json()["error"]["code"] == "conflict"
    assert _move(api, draft.id, "published").status_code == 409     # Phase 4: a status, reached by publishing
    assert _move(api, draft.id, "posted").status_code == 422
    assert _move(api, "po_missing", "in_review").status_code == 404
    assert post_row(alpha, draft.id).status == "draft" and post_row(alpha, draft.id).revision == 1


def test_an_editor_cannot_approve_even_with_a_reason(alpha, wiring, jobs, client_as, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    passing = seed_post(alpha, wiring, brand_id, status="in_review")
    flagged = seed_post(alpha, wiring, brand_id, status="in_review", passed=False)

    for post_id, extra in ((passing.id, {}), (flagged.id, {"override_reason": REASON})):
        response = _move(client_as(editor), post_id, "approved", **extra)
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "forbidden"
        assert post_row(alpha, post_id).status == "in_review"


def test_approving_with_a_failed_check_needs_a_written_reason_which_is_stored_and_shown(alpha, wiring, jobs,
                                                                                       client_as, make_ctx):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review", passed=False)
    api = client_as(alpha)

    without = _move(api, seeded.id, "approved")
    assert without.status_code == 409
    assert without.json()["error"]["code"] == "conflict"
    assert without.json()["error"]["details"] == {"needs_override": True, "failed_slides": 2}
    assert _move(api, seeded.id, "approved", override_reason="too short").status_code == 422
    assert _move(api, seeded.id, "approved", override_reason="x" * 501).status_code == 422
    assert _move(api, seeded.id, "approved", override_reason=" " * 12).status_code == 409
    assert post_row(alpha, seeded.id).status == "in_review"

    reason = '<b>Legal</b> confirmed the "source" line.'
    approved = _move(api, seeded.id, "approved", override_reason=reason)

    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["approval"]["override_reason"] == reason
    assert post_row(alpha, seeded.id).override_reason == reason
    viewer = client_as(make_ctx("alpha", "viewer")).get(f"/api/posts/{seeded.id}").json()["data"]
    assert viewer["approval"]["override_reason"] == reason and viewer["allowed_transitions"] == []
    assert ("post.approval_override", {"reason": reason, "failed_slides": 2}) in _audit(alpha, seeded.id)
    history = client_as(alpha).get(f"/api/posts/{seeded.id}/revisions").json()["data"]["items"]
    assert history[0]["summary"] == f"Approved with a failed check: {reason}"


def test_a_reason_given_for_a_post_whose_checks_pass_is_not_stored(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="in_review")

    approved = _move(client_as(alpha), seeded.id, "approved", override_reason=REASON)

    assert approved.status_code == 200 and "override_reason" not in approved.json()["data"]["approval"]


def test_a_post_without_a_rendered_selected_visual_cannot_be_submitted_or_approved(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    no_visual = seed_post(alpha, wiring, brand_id, with_assets=False)
    failed = seed_post(alpha, wiring, brand_id, asset_status="failed")
    failed_in_review = seed_post(alpha, wiring, brand_id, status="in_review", asset_status="failed")
    api = client_as(alpha)

    for post_id, target, extra in ((no_visual.id, "in_review", {}), (failed.id, "in_review", {}),
                                   (failed_in_review.id, "approved", {"override_reason": REASON})):
        response = _move(api, post_id, target, **extra)
        assert response.status_code == 409, response.text
        assert "visual" in response.json()["error"]["message"]
    assert api.get(f"/api/posts/{failed_in_review.id}").json()["data"]["allowed_transitions"] == [
        "draft", "changes_requested", "archived"]


def test_a_flagged_visual_can_be_submitted(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, passed=False)

    assert _move(client_as(alpha), seeded.id, "in_review").status_code == 200
