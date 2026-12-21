"""Comments over HTTP (viewer and above, text kept as text), the role matrix of the review routes, and the
caller-only notification inbox."""

from __future__ import annotations

from tests.unit.posts.helpers import make_brand, post_row, seed_post
from tests.unit.review.helpers import notifications_of

XSS = '<script>alert("x")</script><img src=x onerror=alert(1)> & "quotes"'


def test_a_viewer_comments_but_cannot_change_status_resolve_or_request_changes(alpha, wiring, jobs, client_as,
                                                                                 make_ctx):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    viewer = client_as(make_ctx("alpha", "viewer", "vi-1"))

    made = viewer.post(f"/api/review/posts/{seeded.id}/comments",
                       json={"body": "Love the hook.", "anchor": {"kind": "slide", "asset_id": seeded.asset_id,
                                                                  "slide_index": 0}})
    assert made.status_code == 201, made.text
    comment = made.json()["data"]
    assert (comment["author_sub"], comment["author_name"], comment["kind"], comment["parent_id"]) == (
        "vi-1", "Vi-1", "comment", None)
    for method, path, body in (
            ("POST", f"/api/posts/{seeded.id}/status", {"status": "draft"}),
            ("POST", f"/api/posts/{seeded.id}/status", {"status": "approved"}),
            ("POST", f"/api/review/posts/{seeded.id}/request-changes", {"comment": "Change it."}),
            ("POST", f"/api/review/comments/{comment['id']}/resolve", {}),
            ("POST", "/api/review/bulk-approve", {"post_ids": [seeded.id]})):
        response = viewer.request(method, path, json=body)
        assert response.status_code == 403, (path, response.text)
        assert response.json()["error"]["code"] == "forbidden"
    assert viewer.get("/api/review/queue").json()["data"]["total"] == 1
    assert post_row(alpha, seeded.id).status == "in_review"


def test_an_editor_cannot_approve_or_request_changes_but_resolves_comments(alpha, wiring, jobs, client_as,
                                                                            make_ctx):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), status="in_review")
    editor = client_as(make_ctx("alpha", "editor", "ed-1"))
    made = editor.post(f"/api/review/posts/{seeded.id}/comments", json={"body": "Fixed the source."})
    assert made.status_code == 201

    for path, body in ((f"/api/posts/{seeded.id}/status", {"status": "approved"}),
                       (f"/api/posts/{seeded.id}/status", {"status": "archived"}),
                       (f"/api/review/posts/{seeded.id}/request-changes", {"comment": "Change it."}),
                       ("/api/review/bulk-approve", {"post_ids": [seeded.id]})):
        assert editor.post(path, json=body).status_code == 403, path
    resolved = editor.post(f"/api/review/comments/{made.json()['data']['id']}/resolve", json={"resolved": True})
    assert resolved.status_code == 200 and resolved.json()["data"]["resolved"] is True
    assert post_row(alpha, seeded.id).status == "in_review"


def test_a_script_in_a_comment_is_stored_and_returned_as_plain_text(alpha, wiring, jobs, client_as, make_ctx):
    author = make_ctx("alpha", "editor", "ed-1")
    seeded = seed_post(author, wiring, make_brand(alpha, wiring), status="in_review")
    api = client_as(make_ctx("alpha", "viewer", "vi-1"))

    made = api.post(f"/api/review/posts/{seeded.id}/comments", json={"body": XSS})
    assert made.status_code == 201 and made.headers["content-type"].startswith("application/json")
    assert made.json()["data"]["body"] == XSS
    listed = api.get(f"/api/review/posts/{seeded.id}/comments").json()["data"]["items"]
    assert [item["body"] for item in listed] == [XSS]
    inbox = client_as(author).get("/api/notifications").json()["data"]["items"]
    assert inbox[0]["kind"] == "commented" and inbox[0]["body"] == XSS
    assert inbox[0]["title"] == 'Vi-1 commented on "Fewer meetings".'


def test_comment_requests_are_validated_and_isolated(alpha, beta, wiring, jobs, client_as):
    seeded = seed_post(alpha, wiring, make_brand(alpha, wiring), channels=("linkedin",))
    api = client_as(alpha)
    path = f"/api/review/posts/{seeded.id}/comments"
    for body in ({"body": ""}, {"body": "x" * 2001}, {"body": "Hi", "anchor": {"kind": "caption"}},
                 {"body": "Hi", "anchor": {"kind": "caption", "channel": "x"}},
                 {"body": "Hi", "anchor": {"kind": "slide", "asset_id": seeded.asset_id, "slide_index": 21}},
                 {"body": "Hi", "anchor": {"kind": "post", "channel": "linkedin"}}):
        assert api.post(path, json=body).status_code == 422, body
    made = api.post(path, json={"body": "Fine"}).json()["data"]

    other = client_as(beta)
    assert other.get(path).status_code == 404
    assert other.post(path, json={"body": "Peek"}).status_code == 404
    assert other.post(f"/api/review/comments/{made['id']}/resolve", json={}).status_code == 404
    assert client_as(alpha).get(path).json()["data"]["total"] == 1


def test_the_inbox_is_the_callers_own_and_marking_read_ignores_other_peoples_ids(alpha, beta, wiring, jobs,
                                                                                  client_as, make_ctx):
    author = make_ctx("alpha", "editor", "ed-1")
    seeded = seed_post(author, wiring, make_brand(alpha, wiring))
    for number in range(3):
        client_as(make_ctx("alpha", "viewer", f"vi-{number}")).post(
            f"/api/review/posts/{seeded.id}/comments", json={"body": f"Comment {number}"})
    # ed-1 got 3; vi-0 got 2 (from vi-1, vi-2); vi-1 got 1 (from vi-2)
    mine = notifications_of(alpha, "ed-1")
    theirs = notifications_of(alpha, "vi-0")
    assert (len(mine), len(theirs), len(notifications_of(alpha, "vi-1"))) == (3, 2, 1)

    api = client_as(author)
    page = api.get("/api/notifications?limit=2").json()["data"]
    assert page["total"] == 3 and [n["body"] for n in page["items"]] == ["Comment 2", "Comment 1"]
    assert api.get("/api/notifications?limit=2&offset=2").json()["data"]["items"][0]["body"] == "Comment 0"
    marked = api.post("/api/notifications/read", json={"ids": [mine[0].id, theirs[0].id, "nt_missing"]})
    assert marked.json()["data"] == {"marked": 1}
    assert api.post("/api/notifications/read", json={"ids": [mine[0].id]}).json()["data"] == {"marked": 0}
    assert api.get("/api/notifications/unread-count").json()["data"] == {"unread": 2}
    assert [n["read"] for n in api.get("/api/notifications").json()["data"]["items"]] == [False, False, True]
    assert client_as(make_ctx("alpha", "viewer", "vi-0")).get(
        "/api/notifications/unread-count").json()["data"] == {"unread": 2}
    for body in ({}, {"ids": [], "all": False}, {"ids": [mine[1].id], "all": True}):
        assert client_as(author).post("/api/notifications/read", json=body).status_code == 422, body
    assert client_as(beta).get("/api/notifications").json()["data"] == {"items": [], "total": 0}
    beta_as_ed = make_ctx("beta", "editor", "ed-1")                       # same person, another tenant
    assert client_as(beta_as_ed).get("/api/notifications/unread-count").json()["data"] == {"unread": 0}
    assert client_as(beta_as_ed).post("/api/notifications/read", json={"all": True}).json()["data"] == {"marked": 0}
    assert client_as(author).get("/api/notifications/unread-count").json()["data"] == {"unread": 2}
