"""Refine by instruction, re-render after a manual edit, restore: through the API with the fake LLM and
the fake renderer."""

from __future__ import annotations

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.llm.client import LLMUnavailable
from tests.fakes import replies_production as replies
from tests.integration.agent.conftest import Studio


def _revisions(studio: Studio, post_id: str) -> list[tuple[int, str]]:
    items = studio.client.get(f"/api/posts/{post_id}/revisions").json()["data"]["items"]
    return [(item["number"], item["kind"]) for item in items]


def test_refining_one_caption_rewrites_only_that_channel_and_records_a_revision(studio: Studio) -> None:
    detail, _job = studio.produce()
    before = {caption["channel"]: caption["text"] for caption in detail["captions"]}

    started = studio.post(f"/api/posts/{detail['id']}/refine", {"target": "caption", "channel": "x",
                                                                "instruction": "", "quick": "shorter"})
    job, after = studio.job(started["job_id"]), studio.detail(detail["id"])

    assert job["status"] == "succeeded" and job["result"] == {"post_id": detail["id"], "revision": 2}
    assert [step["key"] for step in job["steps"]] == ["context", "rewrite", "save"]
    by_channel = {caption["channel"]: caption for caption in after["captions"]}
    assert by_channel["x"]["text"] == "Shorter. 42% of teams ship faster. #Focus"
    assert by_channel["x"]["review_notes"] == "Revised: Cut it to one line" and by_channel["x"]["score"] == 8
    assert by_channel["linkedin"]["text"] == before["linkedin"]
    prompt = studio.llm.prompts("refine_caption")[0]
    assert "Make it noticeably shorter and tighter" in prompt          # the quick instruction's fixed sentence
    assert before["x"] in prompt and before["linkedin"] not in prompt
    assert "[K1]" in prompt                                            # a fresh search over text + instruction
    assert _revisions(studio, detail["id"])[0] == (2, "refine")
    assert after["job"] is None and studio.row(detail["id"]).job_id is None


def test_refining_all_captions_takes_one_call_and_flags_a_text_over_the_limit(studio: Studio) -> None:
    detail, _job = studio.produce(channels=["linkedin", "x"])
    studio.llm.replies["refine_caption"] = replies.refine_caption_reply("Story time. " * 30, "Told as a story")

    started = studio.post(f"/api/posts/{detail['id']}/refine",
                          {"target": "captions", "instruction": "Tell it as <i>a story</i>"})
    after = studio.detail(detail["id"])

    assert studio.job(started["job_id"])["status"] == "succeeded"
    assert len(studio.llm.calls_for("refine_caption")) == 1
    assert "Tell it as <i>a story</i>" in studio.llm.prompts("refine_caption")[0]
    by_channel = {caption["channel"]: caption for caption in after["captions"]}
    assert by_channel["linkedin"]["flags"] == []
    assert len(by_channel["x"]["flags"]) == 1 and "X allows 280" in by_channel["x"]["flags"][0]


def test_a_refine_that_fails_leaves_the_post_exactly_as_it_was(studio: Studio) -> None:
    detail, _job = studio.produce()
    studio.llm.replies["refine_caption"] = LLMUnavailable("The gateway did not answer.")
    studio.llm.replies["refine_design"] = {"spec": {"headline": "x", "visual": {"type": "pie"}}, "note": ""}
    studio.llm.replies["design_fix"] = {"spec": {"headline": "x", "visual": {"type": "pie"}}, "note": ""}
    asset_id = detail["assets"][0]["id"]

    captions = studio.post(f"/api/posts/{detail['id']}/refine", {"target": "captions", "instruction": "shorter"})
    visual = studio.post(f"/api/posts/{detail['id']}/refine",
                         {"target": "asset", "asset_id": asset_id, "instruction": "make it a pie chart"})

    failed = studio.job(captions["job_id"])
    assert failed["status"] == "failed" and failed["error"]["code"] == "llm_unavailable"
    assert failed["error"]["message"] == "The gateway did not answer."
    broken = studio.job(visual["job_id"])
    assert broken["status"] == "failed" and broken["error"]["code"] == "design_failed"
    after = studio.detail(detail["id"])
    assert after["captions"] == detail["captions"] and after["assets"] == detail["assets"]
    assert after["revision"] == 1 and after["job"] is None


def test_redesigning_a_visual_by_instruction_replaces_its_renditions_and_bumps_its_version(studio: Studio) -> None:
    detail, _job = studio.produce(direction={"visual_type": "hero_number"})
    asset = detail["assets"][0]
    old_urls = [slide["image"]["url"] for rendition in asset["renditions"] for slide in rendition["slides"]]
    studio.llm.replies["refine_design"] = {
        "spec": replies.quote_slide("One call less each week", "Protect the time to build"),
        "note": "A quote instead of the number.\nThe figure moved to the caption."}

    started = studio.post(f"/api/posts/{detail['id']}/refine",
                          {"target": "asset", "asset_id": asset["id"], "instruction": "Make it a quote"})
    job, after = studio.job(started["job_id"]), studio.detail(detail["id"])

    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]] == ["context", "design", "render", "preflight", "save"]
    changed = after["assets"][0]
    assert (changed["id"], changed["version"], changed["status"]) == (asset["id"], 2, "ready")
    assert changed["spec"]["visual"]["type"] == "quote"        # the instruction outranks the first visual type
    assert changed["spec"]["series_label"] == "Field notes"    # what code fixed is kept
    assert changed["design_note"].startswith("A quote instead of the number.")
    assert _revisions(studio, detail["id"])[0] == (2, "redesign")
    prompt = studio.llm.prompts("refine_design")[0]
    assert "Make it a quote" in prompt and "Fewer meetings ship faster" in prompt
    new_urls = [slide["image"]["url"] for rendition in changed["renditions"] for slide in rendition["slides"]]
    assert set(new_urls).isdisjoint(old_urls)
    assert all(studio.client.get(url).status_code == 404 for url in old_urls)
    assert all(studio.client.get(url).status_code == 200 for url in new_urls)


def test_a_manual_edit_is_rendered_again_without_the_model_and_recorded_once(studio: Studio) -> None:
    detail, _job = studio.produce()
    asset = detail["assets"][0]
    calls_before = len(studio.llm.calls)
    edited = {**asset["spec"], "headline": "Do fewer meetings ship faster?"}

    response = studio.client.put(f"/api/posts/{detail['id']}/assets/{asset['id']}/spec",
                                 json={"spec": edited, "mode": "light", "sizes": {"x": "square"}})
    assert response.status_code == 202, response.text
    job, after = studio.job(response.json()["data"]["job_id"]), studio.detail(detail["id"])

    assert job["status"] == "succeeded" and job["result"]["revision"] == 2
    assert [step["key"] for step in job["steps"]] == ["render", "preflight", "save"]
    assert len(studio.llm.calls) == calls_before                # no model call
    changed = after["assets"][0]
    assert (changed["version"], changed["mode"], changed["status"]) == (2, "light", "flagged")
    assert changed["spec"]["headline"] == "Do fewer meetings ship faster?"     # saved as typed, then flagged
    assert [rendition["size_key"] for rendition in changed["renditions"]] == ["portrait", "square"]
    failed = [result["rule"] for result in changed["renditions"][0]["slides"][0]["preflight"]["results"]
              if result["status"] == "fail"]
    assert failed == ["question_marks"]
    assert after["assets"][1]["version"] == 1                   # the other option was not touched
    assert _revisions(studio, detail["id"])[:2] == [(2, "rerender"), (1, "generated")]


def test_restoring_a_revision_renders_every_visual_again_and_records_only_the_restore(studio: Studio) -> None:
    detail, _job = studio.produce()
    asset = detail["assets"][0]
    studio.client.put(f"/api/posts/{detail['id']}/assets/{asset['id']}/spec",
                      json={"spec": {**asset["spec"], "headline": "Edited headline"}})
    assert studio.detail(detail["id"])["revision"] == 2

    started = studio.post(f"/api/posts/{detail['id']}/revisions/1/restore")
    job, after = studio.job(started["job_id"]), studio.detail(detail["id"])

    assert job["status"] == "succeeded" and job["result"] == {"post_id": detail["id"], "revision": 3}
    assert _revisions(studio, detail["id"]) == [(3, "restore"), (2, "rerender"), (1, "generated")]
    assert after["assets"][0]["spec"]["headline"] == "Fewer meetings ship faster"
    assert [item["version"] for item in after["assets"]] == [3, 2]             # both were rendered again
    assert all(item["status"] == "ready" for item in after["assets"])
    with tenant_session(studio.ctx) as session:
        renditions = session.scalars(select(models.AssetRendition)).all()
    assert len(renditions) == 4                                  # two options, two sizes: nothing left behind


def test_a_video_edit_keeps_its_motion_and_a_redesign_writes_new_motion(studio: Studio) -> None:
    detail, _job = studio.produce(format="video", channels=["linkedin"])
    asset = detail["assets"][0]
    css = asset["spec"]["motion"]["css"]
    scenes = [{**scene, "hold_ms": 3000} for scene in asset["spec"]["scenes"]]

    response = studio.client.put(f"/api/posts/{detail['id']}/assets/{asset['id']}/spec",
                                 json={"spec": {**asset["spec"], "scenes": scenes}})
    edited = studio.detail(detail["id"])["assets"][0]

    assert studio.job(response.json()["data"]["job_id"])["status"] == "succeeded"
    assert edited["spec"]["motion"]["css"] == css and edited["status"] == "ready"
    assert edited["renditions"][0]["video"]["motion_source"] == "llm"
    assert len(studio.llm.calls_for("motion")) == 1                             # the edit asked no model

    studio.llm.replies["refine_design"] = {"spec": replies.video_reply(1), "note": "One scene.\nNothing lost."}
    started = studio.post(f"/api/posts/{detail['id']}/refine",
                          {"target": "asset", "asset_id": asset["id"], "instruction": "One scene only"})
    job, redesigned = studio.job(started["job_id"]), studio.detail(detail["id"])["assets"][0]

    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]] == ["context", "design", "render", "motion", "preflight", "save"]
    assert len(redesigned["spec"]["scenes"]) == 1 and redesigned["spec"]["motion"]["source"] == "llm"
    assert len(studio.llm.calls_for("motion")) == 2
    assert redesigned["renditions"][0]["video"]["mp4"]["mime"] == "video/mp4"
