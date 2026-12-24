"""Caption edit, spec check and edit, option select, refine and regenerate."""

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
    slide_spec,
    spec_for,
)

WORKING = "The agent is still working on this post."


def _audit(ctx, post_id: str) -> list[tuple[str, dict]]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.AuditEvent).where(models.AuditEvent.subject_id == post_id)
                               .order_by(models.AuditEvent.created_at)).all()
        return [(row.action, row.data) for row in rows]


def _asset(ctx, asset_id: str) -> models.Asset:
    with tenant_session(ctx) as session:
        return session.get(models.Asset, asset_id)


# --- captions -------------------------------------------------------------------------------------------

def test_editing_a_caption_saves_the_text_recomputes_limit_flags_and_adds_a_revision(alpha, wiring, jobs,
                                                                                    client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    with tenant_session(alpha) as session:
        session.scalar(select(models.PostCaption).where(models.PostCaption.channel == "x")).flags = ["Stale flag."]
    text = "<img src=x onerror=alert(1)> " + "long " * 60

    response = client_as(alpha).put(f"/api/posts/{seeded.id}/captions/x", json={"text": text})

    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    x = detail["captions"][1]
    assert x["text"] == text and x["chars"] == len(text)
    assert x["flags"] == [f"This caption has {len(text)} characters; X allows 280."]
    assert detail["captions"][0]["text"].endswith("#Focus #DeepWork")       # the other channel is untouched
    assert detail["revision"] == 2 and detail["flags_count"] == 1
    revisions = client_as(alpha).get(f"/api/posts/{seeded.id}/revisions").json()["data"]["items"]
    assert (revisions[0]["kind"], revisions[0]["summary"]) == ("edit", "Edited the X caption")
    assert jobs.calls == []                                                 # a manual edit never calls the model

    shorter = client_as(alpha).put(f"/api/posts/{seeded.id}/captions/x", json={"text": "Short now."})
    assert shorter.json()["data"]["captions"][1]["flags"] == []


def test_more_than_thirty_hashtags_flag_an_instagram_caption(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, channels=("instagram",))
    text = "Tags " + " ".join(f"#tag{n}" for n in range(31))

    detail = client_as(alpha).put(f"/api/posts/{seeded.id}/captions/instagram", json={"text": text}).json()["data"]

    assert detail["captions"][0]["flags"] == ["This caption has 31 hashtags; Instagram allows 30."]


def test_saving_the_same_caption_adds_no_revision(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    same = "Fewer meetings, more shipping on x. #Focus #DeepWork"

    detail = client_as(alpha).put(f"/api/posts/{seeded.id}/captions/x", json={"text": same}).json()["data"]

    assert detail["revision"] == 1 and detail["status"] == "approved"


def test_editing_an_approved_post_returns_it_to_draft_and_records_it(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", override_reason="Checked by hand, fine.")

    detail = client_as(alpha).put(f"/api/posts/{seeded.id}/captions/linkedin",
                                  json={"text": "Changed after approval."}).json()["data"]

    assert detail["status"] == "draft" and detail["approval"] is None
    row = post_row(alpha, seeded.id)
    assert (row.approved_by, row.approved_at, row.override_reason) == (None, None, None)
    assert ("post.status", {"from": "approved", "to": "draft", "reason": "caption_edit"}) in _audit(alpha, seeded.id)


def test_bad_caption_edits_are_refused(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api = client_as(alpha)

    assert api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "   "}).status_code == 422
    assert api.put(f"/api/posts/{seeded.id}/captions/x", json={}).status_code == 422
    assert api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "ok", "score": 10}).status_code == 422
    assert api.put(f"/api/posts/{seeded.id}/captions/mastodon", json={"text": "ok"}).status_code == 422
    assert api.put(f"/api/posts/{seeded.id}/captions/instagram", json={"text": "ok"}).status_code == 404
    assert api.put("/api/posts/po_missing/captions/x", json={"text": "ok"}).status_code == 404
    assert api.get(f"/api/posts/{seeded.id}").json()["data"]["revision"] == 1


def test_every_write_is_refused_while_the_agent_is_working(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2)
    running_job(alpha, seeded.id)
    post, asset = f"/api/posts/{seeded.id}", f"/api/posts/{seeded.id}/assets/{seeded.asset_ids[1]}"
    writes = [
        ("patch", post, {"title": "New"}),
        ("delete", post, None),
        ("put", f"{post}/captions/x", {"text": "New text"}),
        ("put", f"{asset}/spec", {"mode": "light"}),
        ("post", f"{asset}/select", None),
        ("post", f"{post}/refine", {"target": "captions", "instruction": "Make it shorter"}),
        ("post", f"{post}/regenerate", {"direction": {"angle": "Other"}}),
        ("post", f"{post}/status", {"status": "in_review"}),
        ("post", f"{post}/revisions/1/restore", None),
    ]
    api = client_as(alpha)
    for method, path, body in writes:
        response = api.request(method, path, json=body)

        assert response.status_code == 409, (method, path, response.text)
        assert response.json()["error"] == {"code": "conflict", "message": WORKING}
    assert jobs.calls == []
    assert api.get(post).status_code == 200                                 # reading still works


# --- spec check and edit --------------------------------------------------------------------------------

def test_the_check_route_names_the_broken_brand_rule_without_saving_or_rendering(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring, design=design_for_posts(max_words=6))
    seeded = seed_post(alpha, wiring, brand_id)
    long_spec = slide_spec("Ship faster with far fewer meetings and much more focus every single week")
    api = client_as(alpha)

    broken = api.post(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/check", json={"spec": long_spec})
    fine = api.post(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/check", json={"spec": slide_spec("Ship faster")})

    assert broken.status_code == 200, broken.text
    violations = broken.json()["data"]["violations"]
    assert [v["rule"] for v in violations] == ["max_words"]
    assert set(violations[0]) == {"rule", "message"} and "limit is 6" in violations[0]["message"]
    assert fine.json()["data"] == {"violations": []}
    assert _asset(alpha, seeded.asset_id).spec["headline"] == "Ship faster with fewer meetings"
    assert jobs.calls == [] and api.get(f"/api/posts/{seeded.id}").json()["data"]["revision"] == 1


def test_a_number_that_is_not_in_the_copy_is_reported_by_the_check(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)

    response = client_as(alpha).post(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/check",
                                     json={"spec": slide_spec(value="97%")})

    assert "numbers_match" in [v["rule"] for v in response.json()["data"]["violations"]]


def test_saving_a_spec_that_breaks_a_brand_rule_stores_it_and_submits_a_render(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring, design=design_for_posts(max_words=6))
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    long_spec = slide_spec("Ship faster with far fewer meetings and <b>much</b> more focus every week")

    response = client_as(alpha).put(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/spec",
                                    json={"spec": long_spec, "mode": "light", "sizes": {"x": "square"}})

    assert response.status_code == 202, response.text
    job_id = response.json()["data"]["job_id"]
    assert jobs.calls == [("render_post", "alpha", {"post_id": seeded.id, "asset_id": seeded.asset_id})]
    assert client_as(alpha).get(f"/api/jobs/{job_id}").json()["data"]["kind"] == "render_post"
    asset = _asset(alpha, seeded.asset_id)
    assert asset.spec["headline"] == long_spec["headline"] and asset.mode == "light"
    row = post_row(alpha, seeded.id)
    assert row.direction == {"sizes": {"x": "square"}}
    assert row.status == "draft" and row.job_id == job_id
    assert ("post.status", {"from": "approved", "to": "draft", "reason": "spec_edit"}) in _audit(alpha, seeded.id)


def test_a_mode_change_alone_keeps_the_spec_and_submits_a_render(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)

    response = client_as(alpha).put(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/spec", json={"mode": "light"})

    assert response.status_code == 202
    asset = _asset(alpha, seeded.asset_id)
    assert asset.mode == "light" and asset.spec == slide_spec()
    assert jobs.of("render_post") == [{"post_id": seeded.id, "asset_id": seeded.asset_id}]


def test_a_structurally_invalid_spec_edit_is_refused_and_nothing_is_rendered(alpha, wiring, jobs, client_as):
    design = design_for_posts()
    design["visuals"]["allowed"] = [v for v in design["visuals"]["allowed"] if v["type"] != "quote"]
    brand_id = make_brand(alpha, wiring, design=design)
    image = seed_post(alpha, wiring, brand_id)
    carousel = seed_post(alpha, wiring, brand_id, kind="carousel")
    quote = {**slide_spec(), "visual": {"type": "quote", "text": "Fewer meetings."}}
    unknown_type = {**slide_spec(), "visual": {"type": "pie_chart", "value": "1"}}
    cases = [
        (image, {"mode": "neon"}, "mode"),
        (image, {"sizes": {"x": "billboard"}}, "sizes.x"),
        (image, {"sizes": {"instagram": "square"}}, "sizes.instagram"),
        (image, {"spec": quote}, "spec.0.visual.type"),
        (image, {"spec": spec_for("carousel", 3)}, "spec"),
        (image, {}, ""),
        (carousel, {"spec": slide_spec()}, "spec"),
    ]
    api = client_as(alpha)
    for seeded, body, path in cases:
        for route, method in (("spec", "put"), ("check", "post")):
            response = api.request(method, f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/{route}", json=body)

            assert response.status_code == 422, (body, route, response.text)
            error = response.json()["error"]
            assert error["code"] == "validation_error" and error["details"]["issues"][0]["path"] == path
    schema_level = [
        (image, {"spec": unknown_type}),
        (carousel, {"spec": spec_for("carousel", 11)}),
        (image, {"spec": {**slide_spec(), "headline": "x" * 141}}),
        (image, {"spec": slide_spec(), "extra": True}),
    ]
    for seeded, body in schema_level:
        response = api.put(f"/api/posts/{seeded.id}/assets/{seeded.asset_id}/spec", json=body)
        assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error", body
    assert jobs.calls == []
    assert _asset(alpha, image.asset_id).spec == slide_spec() and _asset(alpha, image.asset_id).mode == "dark"
    assert post_row(alpha, image.id).revision == 1


def test_an_asset_of_another_post_is_not_found(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    one, other = seed_post(alpha, wiring, brand_id), seed_post(alpha, wiring, brand_id)
    api = client_as(alpha)

    assert api.put(f"/api/posts/{one.id}/assets/{other.asset_id}/spec", json={"mode": "light"}).status_code == 404
    assert api.post(f"/api/posts/{one.id}/assets/{other.asset_id}/check", json={"mode": "light"}).status_code == 404
    assert api.post(f"/api/posts/{one.id}/assets/{other.asset_id}/select").status_code == 404
    assert api.post(f"/api/posts/{one.id}/assets/as_missing/select").status_code == 404
    assert jobs.calls == []


# --- option select ----------------------------------------------------------------------------------------

def test_selecting_the_other_option_switches_the_selection_and_adds_a_revision(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, options=2, status="approved")
    api = client_as(alpha)

    detail = api.post(f"/api/posts/{seeded.id}/assets/{seeded.asset_ids[1]}/select").json()["data"]

    assert [a["selected"] for a in detail["assets"]] == [False, True]
    assert detail["revision"] == 2 and detail["status"] == "draft"
    assert detail["thumbnail"]["id"] == detail["assets"][1]["renditions"][0]["slides"][0]["image"]["id"]
    again = api.post(f"/api/posts/{seeded.id}/assets/{seeded.asset_ids[1]}/select").json()["data"]
    assert again["revision"] == 2                                           # already selected: nothing changes
    history = api.get(f"/api/posts/{seeded.id}/revisions").json()["data"]["items"]
    assert history[0]["summary"] == "Selected design option 2"


# --- refine and regenerate --------------------------------------------------------------------------------

def test_refining_submits_one_refine_job_with_the_request(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)

    one = api.post(f"/api/posts/{seeded.id}/refine", json={"target": "caption", "channel": "x", "quick": "shorter",
                                                            "instruction": ""})
    visual = api.post(f"/api/posts/{seeded.id}/refine",
                      json={"target": "asset", "asset_id": seeded.asset_id, "instruction": "Lead with the number"})

    assert one.status_code == 202 and visual.status_code == 202, (one.text, visual.text)
    first, second = jobs.of("refine_post")
    assert first["post_id"] == seeded.id
    assert first["request"]["target"] == "caption" and first["request"]["channel"] == "x"
    assert first["request"]["quick"] == "shorter"
    assert second["request"]["asset_id"] == seeded.asset_id
    assert second["request"]["instruction"] == "Lead with the number"
    assert post_row(alpha, seeded.id).status == "draft"                     # A13: the approval is withdrawn
    assert api.get(f"/api/jobs/{one.json()['data']['job_id']}").json()["data"]["kind"] == "refine_post"


def test_bad_refine_requests_are_refused(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api, path = client_as(alpha), f"/api/posts/{seeded.id}/refine"

    assert api.post(path, json={"target": "caption", "instruction": "Shorter please"}).status_code == 422
    assert api.post(path, json={"target": "asset", "instruction": "Shorter please"}).status_code == 422
    assert api.post(path, json={"target": "captions", "instruction": "x"}).status_code == 422
    assert api.post(path, json={"target": "captions", "instruction": "y" * 1001}).status_code == 422
    assert api.post(path, json={"target": "captions", "quick": "funnier"}).status_code == 422
    wrong_channel = api.post(path, json={"target": "caption", "channel": "instagram", "quick": "shorter"})
    assert wrong_channel.status_code == 422
    assert wrong_channel.json()["error"]["details"]["issues"][0]["path"] == "channel"
    assert api.post(path, json={"target": "asset", "asset_id": "as_missing", "quick": "shorter"}).status_code == 404
    assert api.post("/api/posts/po_missing/refine", json={"target": "captions", "quick": "cta"}).status_code == 404
    assert jobs.calls == []


def test_refining_needs_a_configured_llm(alpha, jobs, client_as):
    wiring = install_deps(llm_configured=False)
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")

    response = client_as(alpha).post(f"/api/posts/{seeded.id}/refine", json={"target": "captions", "quick": "cta"})

    assert response.status_code == 409 and response.json()["error"]["code"] == "llm_not_configured"
    assert jobs.calls == [] and post_row(alpha, seeded.id).status == "approved"


def test_regenerating_stores_the_new_direction_and_submits_production_for_this_post(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    direction = {"angle": "Lead with the customer", "mode": "light", "sizes": {"instagram": "square"}}

    response = client_as(alpha).post(f"/api/posts/{seeded.id}/regenerate",
                                     json={"direction": direction, "format": "carousel",
                                           "channels": ["instagram", "linkedin"]})

    assert response.status_code == 202, response.text
    assert jobs.calls == [("produce_post", "alpha", {"post_ids": [seeded.id]})]
    row = post_row(alpha, seeded.id)
    assert row.direction == direction and row.channels == ["instagram", "linkedin"]
    assert (row.requested_format, row.format, row.status) == ("carousel", "carousel", "draft")
    assert row.job_id == response.json()["data"]["job_id"]


def test_regenerating_with_only_a_direction_keeps_format_and_channels(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)

    response = client_as(alpha).post(f"/api/posts/{seeded.id}/regenerate", json={"direction": {}})

    assert response.status_code == 202
    row = post_row(alpha, seeded.id)
    assert (row.direction, row.channels, row.format) == ({}, ["linkedin", "x"], "image")


def test_bad_regenerate_requests_are_refused(alpha, wiring, jobs, client_as, monkeypatch):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api, path = client_as(alpha), f"/api/posts/{seeded.id}/regenerate"
    monkeypatch.setattr(service, "ffmpeg_path", lambda settings: None)

    assert api.post(path, json={}).status_code == 422
    assert api.post(path, json={"direction": {"mode": "neon"}}).status_code == 422
    assert api.post(path, json={"direction": {}, "channels": ["x", "x"]}).status_code == 422
    assert api.post(path, json={"direction": {}, "channels": []}).status_code == 422
    assert api.post(path, json={"direction": {"sizes": {"instagram": "square"}}}).status_code == 422
    video = api.post(path, json={"direction": {}, "format": "video"})
    assert video.status_code == 409 and video.json()["error"]["code"] == "video_unavailable"
    assert api.post("/api/posts/po_missing/regenerate", json={"direction": {}}).status_code == 404
    assert jobs.calls == [] and post_row(alpha, seeded.id).direction == {}
