"""The review workflow over HTTP: submit, request changes with a comment, resubmit, approve; the author and
the admins are notified; the notifications survive a restart (review-workflow.md › Phase 2 criteria)."""

from __future__ import annotations

from content0.db.engine import reset_engine
from tests.unit.posts.helpers import make_brand, post_row, running_job, seed_post
from tests.unit.review.helpers import seen, status_audit


def _move(api, post_id, status, **extra):
    return api.post(f"/api/posts/{post_id}/status", json={"status": status, **extra})


def _ask(api, post_id, **body):
    return api.post(f"/api/review/posts/{post_id}/request-changes", json=body)


def test_a_post_goes_through_review_with_changes_requested_and_everyone_involved_hears_of_it(
        alpha, wiring, jobs, client_as, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    seen(alpha, editor)
    seeded = seed_post(editor, wiring, make_brand(alpha, wiring), channels=("linkedin", "x"))

    # 1. the editor submits: the admin is told
    assert _move(client_as(editor), seeded.id, "in_review").status_code == 200
    inbox = client_as(alpha).get("/api/notifications").json()["data"]
    assert inbox["total"] == 1
    note = inbox["items"][0]
    assert (note["kind"], note["subject_type"], note["subject_id"], note["read"]) == (
        "submitted", "post", seeded.id, False)
    assert note["title"] == 'Ed-1 submitted "Fewer meetings" for review.' and note["actor_name"] == "Ed-1"

    # 2. the admin requests changes with a comment on the X caption
    asked = _ask(client_as(alpha), seeded.id, comment="  The 42% needs a source. ",
                 anchor={"kind": "caption", "channel": "x"})
    assert asked.status_code == 200, asked.text
    detail = asked.json()["data"]
    assert detail["status"] == "changes_requested" and detail["revision"] == 3
    assert detail["allowed_transitions"] == ["in_review", "draft", "archived"]
    thread = client_as(editor).get(f"/api/review/posts/{seeded.id}/comments").json()["data"]
    assert thread["total"] == 1
    request = thread["items"][0]
    assert (request["kind"], request["body"], request["anchor"], request["revision"], request["resolved"]) == (
        "change_request", "The 42% needs a source.", {"kind": "caption", "channel": "x"}, 2, False)
    history = client_as(editor).get(f"/api/posts/{seeded.id}/revisions").json()["data"]["items"]
    assert (history[0]["kind"], history[0]["summary"]) == ("status", "Changes requested")

    # 3. the author sees it
    assert client_as(editor).get("/api/notifications/unread-count").json()["data"] == {"unread": 1}
    mine = client_as(editor).get("/api/notifications").json()["data"]["items"]
    assert [(n["kind"], n["body"]) for n in mine] == [("changes_requested", "The 42% needs a source.")]
    assert mine[0]["title"] == 'Alpha-Admin requested changes on "Fewer meetings".'

    # 4. the editor fixes the caption (it stays changes_requested), resolves the comment and resubmits
    edited = client_as(editor).put(f"/api/posts/{seeded.id}/captions/x", json={"text": "42% (Survey 2026)."})
    assert edited.json()["data"]["status"] == "changes_requested"
    resolved = client_as(editor).post(f"/api/review/comments/{request['id']}/resolve", json={})
    assert resolved.json()["data"]["resolved"] is True and resolved.json()["data"]["resolved_by"] == "ed-1"
    assert _move(client_as(editor), seeded.id, "in_review").json()["data"]["status"] == "in_review"

    # 5. the admin approves: the author is told
    approved = _move(client_as(alpha), seeded.id, "approved")
    assert approved.json()["data"]["status"] == "approved"
    kinds = [n["kind"] for n in client_as(editor).get("/api/notifications").json()["data"]["items"]]
    assert kinds == ["approved", "changes_requested"]                       # newest first
    assert status_audit(alpha, seeded.id) == [
        {"from": "draft", "to": "in_review"}, {"from": "in_review", "to": "changes_requested"},
        {"from": "changes_requested", "to": "in_review"}, {"from": "in_review", "to": "approved"}]
    admin_kinds = [n["kind"] for n in client_as(alpha).get("/api/notifications").json()["data"]["items"]]
    assert admin_kinds == ["submitted", "submitted"]

    # 6. after a restart everything is still there; marking read sticks
    reset_engine()
    api = client_as(editor)
    assert api.get("/api/notifications/unread-count").json()["data"] == {"unread": 2}
    assert api.post("/api/notifications/read", json={"all": True}).json()["data"] == {"marked": 2}
    assert api.get("/api/notifications?unread=true").json()["data"] == {"items": [], "total": 0}
    assert api.get("/api/notifications").json()["data"]["total"] == 2


def test_requesting_changes_without_a_comment_is_refused(alpha, wiring, jobs, client_as):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    api = client_as(alpha)

    for body in ({}, {"comment": ""}, {"comment": "ok"}, {"comment": "     "}, {"comment": "x" * 2001}):
        response = _ask(api, seeded.id, **body)
        assert response.status_code == 422, (body, response.text)
        assert response.json()["error"]["code"] == "validation_error"
    refused = _move(api, seeded.id, "changes_requested")
    assert refused.status_code == 409 and "comment" in refused.json()["error"]["message"]
    assert post_row(alpha, seeded.id).status == "in_review"
    assert api.get(f"/api/review/posts/{seeded.id}/comments").json()["data"]["total"] == 0


def test_changes_can_be_requested_only_on_a_post_in_review_without_a_running_job(alpha, beta, wiring, jobs,
                                                                                    client_as):
    brand_id = make_brand(alpha, wiring)
    draft = seed_post(alpha, wiring, brand_id)
    busy = seed_post(alpha, wiring, brand_id, status="in_review")
    running_job(alpha, busy.id)
    api = client_as(alpha)

    assert _ask(api, draft.id, comment="Needs a source.").status_code == 409
    working = _ask(api, busy.id, comment="Needs a source.")
    assert working.status_code == 409
    assert working.json()["error"]["message"] == "The agent is still working on this post."
    assert _ask(api, "po_missing", comment="Needs a source.").status_code == 404
    in_review = seed_post(alpha, wiring, brand_id, status="in_review")
    assert _ask(client_as(beta), in_review.id, comment="Needs a source.").status_code == 404
    bad_anchor = _ask(client_as(alpha), in_review.id, comment="Needs a source.",
                      anchor={"kind": "caption", "channel": "instagram"})
    assert bad_anchor.status_code == 422
    assert post_row(alpha, in_review.id).status == "in_review"
    assert api.get(f"/api/review/posts/{in_review.id}/comments").json()["data"]["total"] == 0


def test_an_archived_post_leaves_the_library_and_comes_back_as_a_draft(alpha, wiring, jobs, client_as, make_ctx):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="approved")
    assert _move(client_as(make_ctx("alpha", "editor")), seeded.id, "archived").status_code == 403

    api = client_as(alpha)                  # the same client, now as the admin
    archived = _move(api, seeded.id, "archived")
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["status"] == "archived"
    assert api.get("/api/posts").json()["data"]["total"] == 0
    assert api.get("/api/posts?status=archived").json()["data"]["total"] == 1
    assert _move(api, seeded.id, "draft").json()["data"]["status"] == "draft"
    assert api.get("/api/posts").json()["data"]["total"] == 1
