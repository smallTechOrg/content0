"""POST /api/posts, the detail of a produced post, title, delete and history."""

from __future__ import annotations

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.posts import service
from tests.unit.posts.helpers import (
    design_for_posts,
    install_deps,
    make_brand,
    post_row,
    running_job,
    seed_post,
)

XSS = '<script>alert(1)</script> "onerror=alert(2) 42% of teams'


def _create_body(brand_id: str, **over):
    return {"brand_id": brand_id, "topic": "42% of teams ship faster with fewer meetings",
            "channels": ["linkedin", "x"], "format": "auto", **over}


def test_creating_a_post_stores_a_draft_row_and_submits_one_production_job(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    direction = {"angle": "Proof first", "visual_type": "hero_number", "mode": "light",
                 "sizes": {"x": "wide"}, "slide_count": 5}

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id, direction=direction))

    assert response.status_code == 202, response.text
    data = response.json()["data"]
    assert set(data) == {"post_id", "job_id"}
    assert jobs.calls == [("produce_post", "alpha", {"post_ids": [data["post_id"]]})]
    row = post_row(alpha, data["post_id"])
    assert (row.status, row.requested_format, row.format, row.channels) == ("draft", "auto", "image", ["linkedin", "x"])
    assert row.direction == direction
    assert row.created_by == alpha.actor.sub
    assert row.job_id == data["job_id"]
    job = client_as(alpha).get(f"/api/jobs/{data['job_id']}").json()["data"]
    assert job["kind"] == "produce_post" and job["subject"] == {"type": "post", "id": data["post_id"]}

    detail = client_as(alpha).get(f"/api/posts/{data['post_id']}").json()["data"]
    assert detail["title"] == "42% of teams ship faster with fewer meetings"
    assert detail["status"] == "draft" and detail["working"] is False
    assert detail["captions"] == [] and detail["assets"] == [] and detail["plan"] is None
    assert detail["preflight"] is None and "thumbnail" not in detail
    assert detail["direction"] == direction
    assert detail["brand_version"] == 1 and detail["revision"] == 0
    assert detail["allowed_transitions"] == ["archived"]   # nothing rendered yet: it cannot be submitted (A70)
    assert detail["approval"] is None


def test_a_long_topic_gives_a_short_title_and_markup_in_the_topic_stays_text(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    topic = XSS + " " + "word " * 60

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id, topic=topic))

    detail = client_as(alpha).get(f"/api/posts/{response.json()['data']['post_id']}").json()["data"]
    assert detail["topic"] == topic
    assert detail["title"].startswith("<script>alert(1)</script>") and len(detail["title"]) <= 80


def test_a_video_post_keeps_the_requested_format(alpha, wiring, jobs, client_as, monkeypatch, tmp_path):
    brand_id = make_brand(alpha, wiring)
    monkeypatch.setattr(service, "ffmpeg_path", lambda settings: tmp_path / "ffmpeg")

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id, format="video"))

    assert response.status_code == 202
    row = post_row(alpha, response.json()["data"]["post_id"])
    assert (row.requested_format, row.format) == ("video", "video")


def test_video_is_refused_up_front_when_ffmpeg_is_missing(alpha, wiring, jobs, client_as, monkeypatch):
    brand_id = make_brand(alpha, wiring)
    monkeypatch.setattr(service, "ffmpeg_path", lambda settings: None)

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id, format="video"))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "video_unavailable"
    assert "ffmpeg" in response.json()["error"]["hint"]
    assert jobs.calls == []


def test_a_brand_without_a_saved_version_is_not_ready(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring, ready=False)

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id))

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "brand_not_ready"
    assert error["details"]["has_version"] is False and error["details"]["ready"] is False
    assert jobs.calls == []
    with tenant_session(alpha) as session:
        assert session.scalars(select(models.Post)).all() == []


def test_creating_is_refused_when_the_llm_gateway_is_not_configured(alpha, jobs, client_as):
    wiring = install_deps(llm_configured=False)
    brand_id = make_brand(alpha, wiring)

    response = client_as(alpha).post("/api/posts", json=_create_body(brand_id))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "llm_not_configured"
    assert jobs.calls == []


def test_a_direction_naming_what_the_brand_does_not_have_is_refused(alpha, wiring, jobs, client_as):
    design = design_for_posts()
    design["visuals"]["allowed"] = [v for v in design["visuals"]["allowed"] if v["type"] != "quote"]
    brand_id = make_brand(alpha, wiring, design=design)
    cases = {
        "visual type": {"visual_type": "quote"},
        "mode": {"mode": "neon"},
        "size": {"sizes": {"linkedin": "billboard"}},
        "channel": {"sizes": {"instagram": "square"}},
    }
    for label, direction in cases.items():
        response = client_as(alpha).post("/api/posts", json=_create_body(brand_id, direction=direction))

        assert response.status_code == 422, label
        error = response.json()["error"]
        assert error["code"] == "validation_error"
        assert error["details"]["issues"][0]["path"].startswith("direction."), label
    assert jobs.calls == []


def test_malformed_create_bodies_are_refused(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    bad = [
        _create_body(brand_id, topic="ab"),
        _create_body(brand_id, channels=[]),
        _create_body(brand_id, channels=["linkedin", "linkedin"]),
        _create_body(brand_id, channels=["mastodon"]),
        _create_body(brand_id, format="poster"),
        _create_body(brand_id, tenant="beta"),
        _create_body(brand_id, direction={"slide_count": 11}),
        {"brand_id": brand_id},
    ]
    for body in bad:
        response = client_as(alpha).post("/api/posts", json=body)
        assert response.status_code == 422, body
        assert response.json()["error"]["code"] == "validation_error"
    unknown = client_as(alpha).post("/api/posts", json=_create_body(brand_id, tenant="beta"))
    assert "tenant" in unknown.json()["error"]["message"]
    assert client_as(alpha).post("/api/posts", json=_create_body("br_missing")).status_code == 404
    assert jobs.calls == []


def test_references_of_the_brand_are_accepted_and_others_refused(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    other_brand = make_brand(alpha, wiring, name="Other Co")
    api = client_as(alpha)
    mine = api.post("/api/references", json={"brand_id": brand_id, "kind": "text", "title": "Survey",
                                              "text": "42% of teams"}).json()["data"]["id"]
    theirs = api.post("/api/references", json={"brand_id": other_brand, "kind": "text", "title": "Other",
                                                "text": "Something else"}).json()["data"]["id"]

    accepted = api.post("/api/posts", json=_create_body(brand_id, direction={"reference_ids": [mine]}))
    refused = api.post("/api/posts", json=_create_body(brand_id, direction={"reference_ids": [mine, theirs]}))

    assert accepted.status_code == 202
    assert post_row(alpha, accepted.json()["data"]["post_id"]).direction == {"reference_ids": [mine]}
    assert refused.status_code == 422
    assert theirs in refused.json()["error"]["message"]


def test_the_detail_of_an_image_post_carries_captions_assets_files_and_checks(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2, passed=False,
                       captions={"linkedin": XSS, "x": "x" * 300})
    with tenant_session(alpha) as session:
        caption = session.scalar(select(models.PostCaption).where(models.PostCaption.channel == "x"))
        caption.flags = ["Over the limit.", "An unsupported claim."]

    response = client_as(alpha).get(f"/api/posts/{seeded.id}")

    assert response.status_code == 200
    detail = response.json()["data"]
    assert detail["brand_name"] == "Example Co" and detail["format"] == "image"
    assert [c["channel"] for c in detail["captions"]] == ["linkedin", "x"]
    linkedin, x = detail["captions"]
    assert linkedin["text"] == XSS and linkedin["chars"] == len(XSS) and linkedin["limit"] == 3000
    assert (x["chars"], x["limit"], x["score"], x["draft_score"]) == (300, 280, 8, 6)
    assert detail["flags_count"] == 2
    assert [(a["option_index"], a["selected"], a["status"]) for a in detail["assets"]] == [
        (0, True, "flagged"), (1, False, "flagged")]
    first = detail["assets"][0]
    assert first["spec"]["visual"] == {"type": "hero_number", "value": "42%", "caption": "of teams"}
    assert [(r["size_key"], r["label"], r["width"], r["height"], r["channels"]) for r in first["renditions"]] == [
        ("portrait", "Portrait 4:5", 1080, 1350, ["linkedin"]), ("wide", "Wide 16:9", 1600, 900, ["x"])]
    slide = first["renditions"][0]["slides"][0]
    assert slide["index"] == 0 and slide["preflight"]["passed"] is False
    assert slide["preflight"]["checked_at"].endswith("Z")
    assert first["renditions"][0]["preflight"] == {"passed": False, "failed": 1, "warned": 0}
    assert detail["preflight"] == {"passed": False, "failed": 2, "warned": 0}
    assert detail["thumbnail"] == slide["image"]
    assert slide["image"]["url"] == f"/api/files/{slide['image']['id']}" and slide["image"]["mime"] == "image/png"
    stored = client_as(alpha).get(slide["image"]["url"])
    assert stored.content == seeded.files[(seeded.asset_id, "portrait", 0)]
    assert detail["revision"] == 1 and detail["job"] is None
    assert detail["allowed_transitions"] == ["in_review", "archived"]      # an admin may archive (A70)
    assert detail["created_at"].endswith("Z") and detail["updated_at"].endswith("Z")


def test_channels_with_one_size_share_a_rendition(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, channels=("linkedin", "instagram"), sizes={"instagram": "portrait"})

    renditions = client_as(alpha).get(f"/api/posts/{seeded.id}").json()["data"]["assets"][0]["renditions"]

    assert [(r["size_key"], r["channels"]) for r in renditions] == [("portrait", ["linkedin", "instagram"])]


def test_a_carousel_has_its_slides_in_order_and_a_pdf_and_a_video_has_its_exports(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    carousel = seed_post(alpha, wiring, brand_id, kind="carousel", slides=5)
    video = seed_post(alpha, wiring, brand_id, kind="video", slides=2)
    api = client_as(alpha)

    carousel_rendition = api.get(f"/api/posts/{carousel.id}").json()["data"]["assets"][0]["renditions"][0]
    video_rendition = api.get(f"/api/posts/{video.id}").json()["data"]["assets"][0]["renditions"][1]

    assert [slide["index"] for slide in carousel_rendition["slides"]] == [0, 1, 2, 3, 4]
    assert carousel_rendition["pdf"]["mime"] == "application/pdf" and "video" not in carousel_rendition
    assert api.get(carousel_rendition["pdf"]["url"]).content == carousel.exports[("portrait", "pdf")]
    info = video_rendition["video"]
    assert (info["duration_ms"], info["fps"], info["motion_source"]) == (8000, 30, "preset")
    assert info["notes"] == ["Default motion was used."]
    assert api.get(info["mp4"]["url"]).content == video.exports[("wide", "mp4")]
    assert api.get(info["gif"]["url"]).content == video.exports[("wide", "gif")]
    assert info["poster"]["mime"] == "image/png" and len(video_rendition["slides"]) == 2
    assert "pdf" not in video_rendition


def test_a_failed_asset_shows_its_error_and_an_unreadable_spec_does_not_break_the_page(alpha, wiring, jobs,
                                                                                      client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2)
    with tenant_session(alpha) as session:
        first, second = (session.get(models.Asset, asset_id) for asset_id in seeded.asset_ids)
        first.status = "failed"
        first.error = {"code": "render_failed", "message": "The image could not be rendered.", "hint": "Retry."}
        second.spec = {"nothing": "usable"}

    detail = client_as(alpha).get(f"/api/posts/{seeded.id}").json()["data"]

    first, second = detail["assets"]
    assert first["status"] == "failed"
    assert first["error"] == {"code": "render_failed", "message": "The image could not be rendered.", "hint": "Retry."}
    assert second["status"] == "failed" and second["error"]["code"] == "spec_unreadable"
    assert detail["allowed_transitions"] == ["archived"]


def test_a_running_job_is_reported_on_the_post(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    job_id = running_job(alpha, seeded.id)

    detail = client_as(alpha).get(f"/api/posts/{seeded.id}").json()["data"]

    assert detail["working"] is True
    assert detail["job"] == {"id": job_id, "kind": "refine_post", "status": "running"}
    assert detail["allowed_transitions"] == []


def test_an_unknown_post_is_not_found(alpha, wiring, client_as):
    response = client_as(alpha).get("/api/posts/po_missing")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_renaming_a_post_changes_only_its_title(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)

    renamed = api.patch(f"/api/posts/{seeded.id}", json={"title": "  A   <b>better</b> title "})

    assert renamed.status_code == 200
    data = renamed.json()["data"]
    assert data["title"] == "A <b>better</b> title"
    assert data["status"] == "approved" and data["revision"] == 1
    assert api.patch(f"/api/posts/{seeded.id}", json={"title": ""}).status_code == 422
    assert api.patch(f"/api/posts/{seeded.id}", json={"topic": "other"}).status_code == 422


def test_history_lists_revisions_newest_first_and_shows_a_snapshot(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api = client_as(alpha)
    api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "A new caption for X"})

    listed = api.get(f"/api/posts/{seeded.id}/revisions").json()["data"]
    first = api.get(f"/api/posts/{seeded.id}/revisions/1").json()["data"]

    assert listed["total"] == 2
    assert [(r["number"], r["kind"]) for r in listed["items"]] == [(2, "edit"), (1, "generated")]
    assert listed["items"][0]["created_by"] == alpha.actor.sub and listed["items"][0]["created_at"].endswith("Z")
    assert first["number"] == 1 and first["kind"] == "generated"
    assert {"channel": "x", "text": "Fewer meetings, more shipping on x. #Focus #DeepWork"} in first["captions"]
    assert first["assets"][0]["id"] == seeded.asset_id and first["assets"][0]["mode"] == "dark"
    assert first["assets"][0]["spec"]["headline"] == "Ship faster with fewer meetings"
    assert api.get(f"/api/posts/{seeded.id}/revisions/9").status_code == 404
    assert api.get(f"/api/posts/{seeded.id}/revisions?limit=1&offset=1").json()["data"]["items"][0]["number"] == 1


def test_restoring_a_revision_brings_back_its_captions_and_submits_a_render(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)
    api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "A new caption for X"})

    response = api.post(f"/api/posts/{seeded.id}/revisions/1/restore")

    assert response.status_code == 202
    assert jobs.of("render_post") == [{"post_id": seeded.id, "asset_id": None}]
    detail = api.get(f"/api/posts/{seeded.id}").json()["data"]
    assert detail["captions"][1]["text"] == "Fewer meetings, more shipping on x. #Focus #DeepWork"
    assert detail["revision"] == 3 and detail["status"] == "draft"
    assert api.post(f"/api/posts/{seeded.id}/revisions/99/restore").status_code == 404


def test_an_editor_deletes_an_own_draft_and_only_an_admin_deletes_anything_else(alpha, wiring, jobs, client_as,
                                                                                make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    brand_id = make_brand(alpha, wiring)
    own = seed_post(editor, wiring, brand_id)
    own_in_review = seed_post(editor, wiring, brand_id, status="in_review")
    foreign = seed_post(alpha, wiring, brand_id)
    file_url = client_as(editor).get(f"/api/posts/{own.id}").json()["data"]["thumbnail"]["url"]

    assert client_as(editor).delete(f"/api/posts/{foreign.id}").status_code == 403
    assert client_as(editor).delete(f"/api/posts/{own_in_review.id}").status_code == 403
    deleted = client_as(editor).delete(f"/api/posts/{own.id}")

    assert deleted.status_code == 200 and deleted.json()["data"] == {"deleted": True}
    assert client_as(editor).get(f"/api/posts/{own.id}").status_code == 404
    assert client_as(editor).get(file_url).status_code == 404
    with tenant_session(alpha) as session:
        assert session.scalars(select(models.Asset).where(models.Asset.post_id == own.id)).all() == []
        assert session.scalars(select(models.PostCaption).where(models.PostCaption.post_id == own.id)).all() == []
        assert session.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "post.deleted",
                                                              models.AuditEvent.subject_id == own.id)) is not None
    assert client_as(alpha).delete(f"/api/posts/{own_in_review.id}").status_code == 200
    assert client_as(alpha).delete(f"/api/posts/{foreign.id}").status_code == 200
    assert client_as(alpha).delete(f"/api/posts/{foreign.id}").status_code == 404
