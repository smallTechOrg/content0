"""The review queue (only the caller's tenant, filters, check summary) and bulk approve of a mixed set."""

from __future__ import annotations

from content0.db import models
from content0.db.session import tenant_session
from tests.unit.posts.helpers import make_brand, post_row, running_job, seed_post
from tests.unit.review.helpers import all_notifications, status_audit


def _submit(api, post_id):
    response = api.post(f"/api/posts/{post_id}/status", json={"status": "in_review"})
    assert response.status_code == 200, response.text


def test_the_queue_shows_only_posts_in_review_of_the_callers_tenant_oldest_submission_first(
        alpha, beta, wiring, jobs, client_as, make_ctx):
    ed1, ed2 = make_ctx("alpha", "editor", "ed-1"), make_ctx("alpha", "editor", "ed-2")
    with tenant_session(alpha) as session:
        session.add(models.AppUser(sub="ed-1", name="Edna One", role="editor"))
    first_brand, second_brand = make_brand(alpha, wiring), make_brand(alpha, wiring, "Second Co")
    later = seed_post(ed1, wiring, first_brand, title="Later", channels=("linkedin",))
    earlier = seed_post(ed2, wiring, second_brand, title="Earlier", channels=("x",), passed=False)
    seed_post(ed1, wiring, first_brand, title="Still a draft")
    seed_post(alpha, wiring, first_brand, title="Done", status="approved")
    asked = seed_post(ed1, wiring, first_brand, title="Asked", status="changes_requested")
    _submit(client_as(ed2), earlier.id)
    _submit(client_as(ed1), later.id)
    beta_post = seed_post(beta, wiring, make_brand(beta, wiring, "Beta Co"), title="Beta secret")
    _submit(client_as(beta), beta_post.id)
    client_as(make_ctx("alpha", "viewer")).post(f"/api/review/posts/{earlier.id}/comments",
                                                json={"body": "Is the figure right?"})

    queue = client_as(make_ctx("alpha", "viewer")).get("/api/review/queue").json()["data"]
    assert queue["total"] == 2
    assert [item["title"] for item in queue["items"]] == ["Earlier", "Later"]
    first, second = queue["items"]
    assert (first["author_sub"], first["author_name"], first["open_comments"]) == ("ed-2", "ed-2", 1)
    assert (second["author_sub"], second["author_name"], second["open_comments"]) == ("ed-1", "Edna One", 0)
    assert first["preflight"] == {"passed": False, "failed": 1, "warned": 0} and first["bulk_approvable"] is False
    assert second["preflight"]["passed"] is True and second["bulk_approvable"] is True
    assert first["submitted_at"].endswith("Z") and first["submitted_at"] <= second["submitted_at"]
    assert first["brand_name"] == "Second Co" and second["thumbnail"]["url"]

    api = client_as(alpha)
    def titles(query):
        return [item["title"] for item in api.get(f"/api/review/queue?{query}").json()["data"]["items"]]
    assert titles(f"brand_id={first_brand}") == ["Later"]
    assert titles("channel=x") == ["Earlier"]
    assert titles("author=ed-1") == ["Later"]
    assert titles("author=nobody") == []
    assert titles("status=changes_requested") == ["Asked"]
    assert titles("limit=1&offset=1") == ["Later"]
    assert api.get("/api/review/queue?status=approved").status_code == 422
    assert asked.id not in [item["id"] for item in api.get("/api/review/queue").json()["data"]["items"]]

    beta_queue = client_as(beta).get("/api/review/queue").json()["data"]
    assert [item["title"] for item in beta_queue["items"]] == ["Beta secret"] and beta_queue["total"] == 1
    foreign = client_as(beta).get(f"/api/review/queue?brand_id={first_brand}")
    assert foreign.status_code == 404 and "brand" in foreign.json()["error"]["message"].lower()


def test_a_post_with_a_running_job_is_listed_but_not_bulk_approvable(alpha, wiring, jobs, client_as):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    running_job(alpha, seeded.id)
    item = client_as(alpha).get("/api/review/queue").json()["data"]["items"][0]
    assert item["working"] is True and item["bulk_approvable"] is False


def test_bulk_approve_approves_only_posts_whose_checks_all_pass(alpha, beta, wiring, jobs, client_as, make_ctx):
    author = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    good = seed_post(author, wiring, brand_id, status="in_review")
    good_carousel = seed_post(author, wiring, brand_id, status="in_review", kind="carousel")
    flagged = seed_post(author, wiring, brand_id, status="in_review", passed=False)
    draft = seed_post(author, wiring, brand_id)
    busy = seed_post(author, wiring, brand_id, status="in_review")
    running_job(alpha, busy.id)
    unrendered = seed_post(author, wiring, brand_id, status="in_review", asset_status="failed")
    foreign = seed_post(beta, wiring, make_brand(beta, wiring), status="in_review")

    ids = [good.id, flagged.id, draft.id, busy.id, unrendered.id, foreign.id, "po_missing", good.id,
           good_carousel.id]
    response = client_as(alpha).post("/api/review/bulk-approve", json={"post_ids": ids})
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["approved"] == [good.id, good_carousel.id]
    reasons = {row["post_id"]: row["reason"] for row in result["skipped"]}
    assert set(reasons) == {flagged.id, draft.id, busy.id, unrendered.id, foreign.id, "po_missing"}
    assert "check failed" in reasons[flagged.id] and "check failed" in reasons[unrendered.id]
    assert reasons[draft.id] == "This post is not in review."
    assert reasons[busy.id] == "The agent is still working on this post."
    assert reasons[foreign.id] == reasons["po_missing"] == "not found"

    assert post_row(alpha, good.id).status == "approved" and post_row(alpha, good.id).approved_by == alpha.actor.sub
    assert post_row(alpha, good.id).override_reason is None
    for skipped in (flagged, draft, busy, unrendered):
        assert post_row(alpha, skipped.id).status == ("draft" if skipped is draft else "in_review")
    assert post_row(beta, foreign.id).status == "in_review"
    assert status_audit(alpha, good.id) == [{"from": "in_review", "to": "approved"}]
    assert all_notifications(alpha) == [("ed-1", "approved"), ("ed-1", "approved")]
    assert all_notifications(beta) == []


def test_bulk_approve_needs_an_admin_and_one_to_fifty_ids(alpha, wiring, jobs, client_as, make_ctx):
    good = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    editor = client_as(make_ctx("alpha", "editor"))
    assert editor.post("/api/review/bulk-approve", json={"post_ids": [good.id]}).status_code == 403
    admin = client_as(alpha)
    assert admin.post("/api/review/bulk-approve", json={"post_ids": []}).status_code == 422
    assert admin.post("/api/review/bulk-approve", json={"post_ids": [good.id] * 51}).status_code == 422
    assert post_row(alpha, good.id).status == "in_review"
