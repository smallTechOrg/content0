"""A70: an archived post is read-only until restored; comments stay allowed (A82). Review fix 1 and 4."""

from __future__ import annotations

from sqlalchemy import func, select

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from tests.unit.posts.helpers import make_brand, post_row, seed_post, slide_spec

ARCHIVED = "This post is archived. Restore it to change it."
WORKING = "The agent is still working on this post."


def _counts(ctx, post_id: str) -> tuple[int, int]:
    with tenant_session(ctx) as session:
        revisions = session.scalar(select(func.count()).select_from(models.PostRevision)
                                   .where(models.PostRevision.post_id == post_id))
        jobs = session.scalar(select(func.count()).select_from(models.Job))
        return revisions, jobs


def test_every_write_route_refuses_an_archived_post_and_changes_nothing(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2)
    api = client_as(alpha)
    assert api.post(f"/api/posts/{seeded.id}/status", json={"status": "archived"}).status_code == 200
    before = _counts(alpha, seeded.id)
    title = post_row(alpha, seeded.id).title

    attempts = [
        api.patch(f"/api/posts/{seeded.id}", json={"title": "A new name"}),
        api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "Changed while archived."}),
        api.put(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/spec", json={"spec": slide_spec("Changed")}),
        api.post(f"/api/posts/{seeded.id}/assets/{seeded.asset_ids[1]}/select"),
        api.post(f"/api/posts/{seeded.id}/refine", json={"target": "captions", "quick": "cta"}),
        api.post(f"/api/posts/{seeded.id}/regenerate", json={"direction": {}}),
        api.post(f"/api/posts/{seeded.id}/revisions/1/restore"),
    ]

    for response in attempts:
        assert response.status_code == 409, (response.request.url, response.text)
        error = response.json()["error"]
        assert (error["code"], error["message"], error["hint"]) == (
            "conflict", ARCHIVED, "Restore it from the archive first.")
    assert _counts(alpha, seeded.id) == before
    assert jobs.calls == []
    row = post_row(alpha, seeded.id)
    assert (row.status, row.title) == ("archived", title)


def test_an_archived_post_still_takes_comments_and_can_be_restored_then_edited(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api = client_as(alpha)
    api.post(f"/api/posts/{seeded.id}/status", json={"status": "archived"})

    comment = api.post(f"/api/review/posts/{seeded.id}/comments", json={"body": "Why was this archived?"})
    assert comment.status_code == 201, comment.text

    restored = api.post(f"/api/posts/{seeded.id}/status", json={"status": "draft"})
    assert restored.status_code == 200 and restored.json()["data"]["status"] == "draft"
    edited = api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "Back in business."})
    assert edited.status_code == 200, edited.text


def test_a_batch_job_producing_the_post_blocks_a_revision_restore(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    with tenant_session(alpha) as session:
        job = models.Job(kind="produce_post", status="running", input={}, steps=[], usage={},
                         subject_type="batch", subject_id="bt_x", created_by_sub=alpha.actor.sub,
                         created_by_role=alpha.role, started_at=utc_now(), heartbeat_at=utc_now())
        session.add(job)
        session.flush()
        session.get(models.Post, seeded.id).job_id = job.id
    before = _counts(alpha, seeded.id)

    response = client_as(alpha).post(f"/api/posts/{seeded.id}/revisions/1/restore")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["message"] == WORKING
    assert _counts(alpha, seeded.id) == before and jobs.calls == []
