"""Tenant isolation and role checks over every route of the posts slice."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from content0.contracts.api import PostFilters, StatusChange
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import NotFound
from content0.posts import library, pack, service, status
from tests.unit.posts.helpers import make_brand, post_row, seed_post, slide_spec


def _routes(post_id: str, asset_id: str) -> list[tuple[str, str, dict | None]]:
    """Every route that names a post: (method, path, JSON body)."""
    post, asset = f"/api/posts/{post_id}", f"/api/posts/{post_id}/assets/{asset_id}"
    return [
        ("get", post, None),
        ("patch", post, {"title": "Taken over"}),
        ("delete", post, None),
        ("put", f"{post}/captions/x", {"text": "Taken over"}),
        ("post", f"{asset}/check", {"spec": slide_spec()}),
        ("put", f"{asset}/spec", {"mode": "light"}),
        ("post", f"{asset}/select", None),
        ("post", f"{post}/refine", {"target": "captions", "quick": "shorter"}),
        ("post", f"{post}/regenerate", {"direction": {"angle": "Other"}}),
        ("post", f"{post}/status", {"status": "draft"}),
        ("get", f"{post}/revisions", None),
        ("get", f"{post}/revisions/1", None),
        ("post", f"{post}/revisions/1/restore", None),
        ("get", f"{post}/pack", None),
        ("get", f"{post}/pack.zip", None),
        ("get", f"{post}/pack.zip?channel=x", None),
    ]


READS = {("get", ""), ("get", "/revisions"), ("get", "/revisions/1"), ("get", "/pack"), ("get", "/pack.zip"),
         ("get", "/pack.zip?channel=x")}


def _snapshot(ctx, post_id: str) -> tuple:
    with tenant_session(ctx) as session:
        post = session.get(models.Post, post_id)
        captions = sorted((c.channel, c.text) for c in session.scalars(select(models.PostCaption)).all())
        assets = sorted((a.id, a.mode, a.selected) for a in session.scalars(select(models.Asset)).all())
        return (post.title, post.status, post.revision, post.direction, post.job_id, captions, assets,
                len(session.scalars(select(models.Job)).all()))


def test_beta_cannot_read_edit_download_or_zip_a_post_of_alpha(alpha, beta, wiring, jobs, client_as):
    alpha_brand = make_brand(alpha, wiring)
    make_brand(beta, wiring, name="Beta Co")
    seeded = seed_post(alpha, wiring, alpha_brand, status="approved", options=2)
    before = _snapshot(alpha, seeded.id)
    file_url = client_as(alpha).get(f"/api/posts/{seeded.id}/pack").json()["data"]["channels"][0]["files"][0][
        "file"]["url"]

    for asset_id in seeded.asset_ids:
        for method, path, body in _routes(seeded.id, asset_id):
            response = client_as(beta).request(method, path, json=body)

            assert response.status_code == 404, (method, path, response.text)
            assert response.json()["error"]["code"] == "not_found"
            assert seeded.id not in response.text and "alpha" not in response.text
    assert client_as(beta).get(file_url).status_code == 404
    assert client_as(beta).get("/api/posts").json()["data"] == {"items": [], "total": 0}
    for query in (f"brand_id={alpha_brand}", "q=meetings", "q=Focus", "channel=x", "status=approved"):
        assert client_as(beta).get(f"/api/posts?{query}").json()["data"]["total"] == 0, query
    assert _snapshot(alpha, seeded.id) == before
    assert jobs.calls == []
    assert client_as(alpha).get(f"/api/posts/{seeded.id}/pack").status_code == 200     # alpha still has it


def test_beta_cannot_use_a_brand_reference_or_asset_of_alpha(alpha, beta, wiring, jobs, client_as):
    alpha_brand = make_brand(alpha, wiring)
    beta_brand = make_brand(beta, wiring, name="Beta Co")
    alpha_post = seed_post(alpha, wiring, alpha_brand)
    beta_post = seed_post(beta, wiring, beta_brand)
    reference = client_as(alpha).post("/api/references", json={
        "brand_id": alpha_brand, "kind": "text", "title": "Private", "text": "Alpha's unreleased numbers"})
    reference_id = reference.json()["data"]["id"]
    body = {"topic": "A topic of our own", "channels": ["x"], "format": "image"}
    api = client_as(beta)

    assert api.post("/api/posts", json={**body, "brand_id": alpha_brand}).status_code == 404
    borrowed = api.post("/api/posts", json={**body, "brand_id": beta_brand,
                                            "direction": {"reference_ids": [reference_id]}})
    assert borrowed.status_code == 422 and "Private" not in borrowed.text
    assert api.post("/api/references", json={"brand_id": alpha_brand, "kind": "text", "title": "t",
                                             "text": "x"}).status_code == 404
    assert api.post("/api/references/upload", data={"brand_id": alpha_brand},
                    files={"file": ("note.txt", b"hello", "text/plain")}).status_code == 404
    # an asset of alpha addressed through beta's own post
    for method, route, payload in (("put", "spec", {"mode": "light"}), ("post", "check", {"mode": "light"}),
                                   ("post", "select", None)):
        response = api.request(method, f"/api/posts/{beta_post.id}/assets/{alpha_post.asset_id}/{route}", json=payload)
        assert response.status_code == 404, route
    refine = api.post(f"/api/posts/{beta_post.id}/refine",
                      json={"target": "asset", "asset_id": alpha_post.asset_id, "quick": "shorter"})
    assert refine.status_code == 404
    assert jobs.calls == []
    with tenant_session(beta) as session:
        assert session.scalars(select(models.Reference)).all() == []
        assert [p.id for p in session.scalars(select(models.Post)).all()] == [beta_post.id]


def test_the_services_are_isolated_without_the_http_layer(alpha, beta, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")

    assert library.list_posts(beta, PostFilters(q="meetings")).total == 0
    assert library.list_posts(alpha, PostFilters(q="meetings")).total == 1
    for call in (lambda: service.get_post(beta, seeded.id),
                 lambda: service.set_caption(beta, seeded.id, "x", "Taken over"),
                 lambda: service.select_asset(beta, seeded.id, seeded.asset_id),
                 lambda: service.delete_post(beta, seeded.id),
                 lambda: service.list_revisions(beta, seeded.id),
                 lambda: status.change_status(beta, seeded.id, StatusChange(status="draft")),
                 lambda: pack.build_pack(beta, seeded.id),
                 lambda: pack.build_pack_zip(beta, seeded.id, None, files=wiring.files)):
        with pytest.raises(NotFound):
            call()
    assert post_row(alpha, seeded.id).status == "approved"


def test_a_viewer_reads_everything_and_changes_nothing(alpha, wiring, jobs, client_as, make_ctx):
    viewer = make_ctx("alpha", "viewer")
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", options=2)
    before = _snapshot(alpha, seeded.id)
    prefix = f"/api/posts/{seeded.id}"

    for method, path, body in _routes(seeded.id, seeded.asset_ids[1]):
        response = client_as(viewer).request(method, path, json=body)

        if (method, path.removeprefix(prefix)) in READS:
            assert response.status_code == 200, (method, path, response.text)
        else:
            assert response.status_code == 403, (method, path, response.text)
            assert response.json()["error"]["code"] == "forbidden"
    api = client_as(viewer)
    assert api.get("/api/posts").json()["data"]["total"] == 1
    create = api.post("/api/posts", json={"brand_id": brand_id, "topic": "A new topic", "channels": ["x"],
                                          "format": "image"})
    assert create.status_code == 403
    assert api.post("/api/references", json={"brand_id": brand_id, "kind": "text", "title": "t",
                                             "text": "x"}).status_code == 403
    assert api.post("/api/references/upload", data={"brand_id": brand_id},
                    files={"file": ("note.txt", b"hello", "text/plain")}).status_code == 403
    assert _snapshot(alpha, seeded.id) == before and jobs.calls == []
    with tenant_session(alpha) as session:
        assert session.scalars(select(models.Reference)).all() == []


def test_an_editor_can_do_everything_but_approve(alpha, wiring, jobs, client_as, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2, passed=False)
    api = client_as(editor)
    post, asset = f"/api/posts/{seeded.id}", f"/api/posts/{seeded.id}/assets/{seeded.asset_ids[1]}"

    assert api.patch(post, json={"title": "Edited"}).status_code == 200
    assert api.put(f"{post}/captions/x", json={"text": "Edited"}).status_code == 200
    assert api.post(f"{asset}/check", json={"spec": slide_spec()}).status_code == 200
    assert api.post(f"{asset}/select").status_code == 200
    assert api.put(f"{asset}/spec", json={"mode": "light"}).status_code == 202
    assert api.post(f"{post}/refine", json={"target": "captions", "quick": "cta"}).status_code == 202
    assert api.post(f"{post}/regenerate", json={"direction": {}}).status_code == 202
    assert api.post(f"{post}/revisions/1/restore").status_code == 202
    assert api.post(f"{post}/status", json={"status": "in_review"}).status_code == 200
    plain = api.post(f"{post}/status", json={"status": "approved"})
    override = api.post(f"{post}/status", json={"status": "approved",
                                                "override_reason": "I am sure this is fine."})
    assert plain.status_code == 403 and override.status_code == 403
    assert post_row(alpha, seeded.id).status == "in_review" and post_row(alpha, seeded.id).override_reason is None
    assert api.post(f"{post}/status", json={"status": "draft"}).status_code == 200
