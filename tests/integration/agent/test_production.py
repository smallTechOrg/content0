"""The production pipeline through ``POST /api/posts`` with the fake LLM and the fake renderer: the happy
path, the ported failure cases (bad JSON once, truncated multi-item replies, a broken review), the
design-fix and motion loops, and what is persisted."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.errors import FontMissing, RenderError
from content0.llm.client import LLMUnavailable
from tests.fakes import replies_production as replies
from tests.integration.agent.conftest import KNOWLEDGE, TOPIC, Studio, add_knowledge, fake_design
from tests.unit.posts.helpers import make_brand

STEPS = ["context", "plan", "draft", "review", "design", "render", "preflight", "save"]


def _steps(job: dict) -> dict[str, str]:
    return {step["key"]: step["status"] for step in job["steps"]}


def test_an_image_post_is_planned_written_reviewed_designed_rendered_checked_and_saved(studio: Studio) -> None:
    detail, job = studio.produce(channels=["linkedin", "x", "instagram"])

    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]] == STEPS
    assert set(_steps(job).values()) == {"done"}
    assert job["result"] == {"post_ids": [detail["id"]], "failed": []}
    assert job["usage"]["llm_calls"] == len(studio.llm.calls) == 4          # plan, draft, review, design
    assert all(call.max_tokens >= 24000 for call in studio.llm.calls)       # room for the JSON after the thinking

    assert [caption["channel"] for caption in detail["captions"]] == ["linkedin", "x", "instagram"]
    for caption in detail["captions"]:
        assert caption["text"] and caption["chars"] <= caption["limit"]
        assert (caption["score"], caption["draft_score"], caption["flags"]) == (9, 6, [])
        assert caption["review_notes"] == "Tightened the opening."

    assert detail["format"] == "image" and detail["title"] == "Fewer meetings"
    assert detail["plan"]["key_message"] == "Teams ship faster with fewer meetings."
    assert detail["plan"]["facts"][0]["ref"] == "K1" and "42%" in detail["plan"]["facts"][0]["text"]
    assert [asset["option_index"] for asset in detail["assets"]] == [0, 1]       # process.design_options = 2
    assert [asset["selected"] for asset in detail["assets"]] == [True, False]
    first = detail["assets"][0]
    assert (first["kind"], first["status"], first["mode"], first["version"]) == ("image", "ready", "dark", 1)
    assert first["spec"]["series_label"] == "Field notes"                        # set by code from the plan
    assert first["design_note"].startswith("Hero number")
    assert {rendition["size_key"]: rendition["channels"] for rendition in first["renditions"]} == {
        "portrait": ["linkedin"], "wide": ["x"], "square": ["instagram"]}
    for rendition in first["renditions"]:
        assert rendition["preflight"] == {"passed": True, "failed": 0, "warned": 0}
        assert rendition["slides"][0]["image"]["width"] == rendition["width"]
    assert detail["preflight"]["passed"] and detail["thumbnail"]
    assert (detail["revision"], detail["job"], detail["working"]) == (1, None, False)
    assert studio.row(detail["id"]).job_id is None
    assert "in_review" in detail["allowed_transitions"]
    assert studio.renderer.sessions == 1                                         # one browser per job


def test_prompts_carry_the_facts_the_direction_and_the_brand_rules_and_no_fact_id_reaches_a_caption(
        studio: Studio) -> None:
    direction = {"angle": "Lead with the survey", "notes": "Dry tone <b>please</b>", "series_label": "Ship log",
                 "source": "Delivery survey", "basis": "1,200 product teams", "mode": "light",
                 "visual_type": "hero_number", "sizes": {"x": "square"}}
    detail, job = studio.produce(direction=direction)

    assert job["status"] == "succeeded", job
    plan_prompt = studio.llm.prompts("plan")[0]
    assert "[K1]" in plan_prompt and KNOWLEDGE[:60] in plan_prompt
    assert 'Angle: "Lead with the survey"' in plan_prompt and "CREATIVE DIRECTION (follow this first)" in plan_prompt
    assert 'Notes: "Dry tone <b>please</b>"' in studio.llm.prompts("draft")[0]       # passed through as data
    assert "FIXED BY THE REQUEST" in plan_prompt and 'series label: "Ship log"' in plan_prompt
    design_prompt = studio.llm.prompts("design_image")[0]
    assert "at most 35 words" in design_prompt and "No question mark" in design_prompt
    assert 'use "hero_number" for every design' in design_prompt and "Options to return: 1" in design_prompt
    assert "BRAND: Example Co" in studio.llm.calls[0].system

    assert len(detail["assets"]) == 1                                            # a forced visual type: one option
    asset = detail["assets"][0]
    assert asset["mode"] == "light"
    assert asset["spec"]["series_label"] == "Ship log"
    assert asset["spec"]["footer"] == {"source": "Delivery survey", "basis": "1,200 product teams"}
    assert [rendition["size_key"] for rendition in asset["renditions"]] == ["portrait", "square"]
    assert all(call[2] == "light" for call in studio.renderer.calls)
    assert detail["plan"]["attribution"] == {"source": "Delivery survey", "basis": "1,200 product teams"}
    assert all("[K1]" not in caption["text"] for caption in detail["captions"])


def test_invalid_json_once_is_repaired_and_the_run_finishes(studio: Studio) -> None:
    studio.llm.bad_json_once = True

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    plan_calls = studio.llm.calls_for("plan")
    assert [call.repair for call in plan_calls] == [False, True]
    assert "not valid JSON" in plan_calls[1].last_user
    assert len(detail["captions"]) == 2 and detail["assets"][0]["status"] == "ready"


def test_truncated_multi_item_replies_are_split_and_retried_per_caption(studio: Studio) -> None:
    studio.llm.truncate_multi = True

    detail, job = studio.produce(channels=["linkedin", "x", "instagram"])

    assert job["status"] == "succeeded", job
    drafts = studio.llm.calls_for("draft")
    assert len(drafts) == 4 and not any(call.repair for call in drafts)       # the batch, then one per caption
    assert len(studio.llm.calls_for("review")) == 4
    assert all(caption["text"] and caption["score"] == 9 and not caption["flags"] for caption in detail["captions"])


def test_a_broken_review_never_fails_the_run_and_the_captions_are_flagged(studio: Studio) -> None:
    studio.llm.review_broken = True

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    assert _steps(job)["review"] == "done"
    for caption in detail["captions"]:
        assert caption["text"] == replies.CAPTION_TEXT["LinkedIn company page" if caption["channel"] == "linkedin"
                                                       else "X"]
        assert caption["score"] is None and caption["draft_score"] is None
        assert caption["flags"] == ["The editor review did not complete for this caption: read it carefully "
                                    "before approving"]
    assert detail["assets"][0]["status"] == "ready"                            # the design still happened


def test_the_editor_s_revision_replaces_the_draft_and_unsupported_claims_and_limits_become_flags(
        studio: Studio) -> None:
    long_text = "Fewer meetings. " * 30                                          # 480 characters: over the X limit
    studio.llm.replies["review"] = replies.review_reply({"X": long_text.strip()}, claims=["9 out of 10 teams"])

    detail, _job = studio.produce()

    by_channel = {caption["channel"]: caption for caption in detail["captions"]}
    assert by_channel["x"]["text"] == long_text.strip()
    assert by_channel["x"]["flags"][0] == "Unverified claim: 9 out of 10 teams"
    assert "X allows 280" in by_channel["x"]["flags"][1]
    assert by_channel["linkedin"]["flags"] == ["Unverified claim: 9 out of 10 teams"]


def test_a_caption_that_cannot_be_written_is_flagged_and_the_other_channel_is_kept(studio: Studio) -> None:
    def draft(call):  # the batch is cut off; alone, LinkedIn works and X never does
        ids = replies.caption_ids(call)
        if len(ids) > 1 or ids[0][1] == "X":
            raise LLMUnavailable("down")
        return replies.draft_reply()(call)

    studio.llm.replies["draft"] = draft

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    by_channel = {caption["channel"]: caption for caption in detail["captions"]}
    assert by_channel["linkedin"]["text"]
    assert by_channel["x"]["text"] == ""
    assert by_channel["x"]["flags"] == ["The caption could not be written for X: use Refine."]


def test_a_post_that_cannot_be_planned_fails_the_job_and_keeps_the_post(studio: Studio) -> None:
    studio.llm.replies["plan"] = LLMUnavailable("The gateway did not answer.")

    created = studio.create()
    job, detail = studio.job(created["job_id"]), studio.detail(created["post_id"])

    assert job["status"] == "failed"
    assert job["error"]["code"] == "plan_failed" and job["error"]["message"] == "The post could not be planned."
    assert (detail["captions"], detail["assets"], detail["revision"], detail["job"]) == ([], [], 0, None)
    assert studio.row(created["post_id"]).job_id is None
    assert studio.llm.calls_for("draft") == []


def test_a_design_that_breaks_a_brand_rule_goes_back_once_with_numbered_violations(studio: Studio) -> None:
    studio.llm.replies["design_image"] = replies.design_image_reply(
        [replies.slide("Do fewer meetings ship faster?", value="57%")])
    studio.llm.replies["design_fix"] = replies.fix_reply(replies.slide("Fewer meetings ship faster"))

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    fixes = studio.llm.calls_for("design_fix")
    assert len(fixes) == 1
    assert "1. The number \"57%\" does not occur in the copy." in fixes[0].user
    assert "2. The on-image text contains a question mark." in fixes[0].user
    assert "Do fewer meetings ship faster?" in fixes[0].user                   # the previous spec is shown
    asset = detail["assets"][0]
    assert asset["spec"]["headline"] == "Fewer meetings ship faster" and asset["status"] == "ready"
    assert asset["design_note"].endswith("Shortened the headline.")


def test_a_violation_that_survives_the_fix_round_is_rendered_and_flagged_not_hidden(studio: Studio) -> None:
    question = replies.slide("Do fewer meetings ship faster?")
    studio.llm.replies["design_image"] = replies.design_image_reply([question])
    studio.llm.replies["design_fix"] = replies.fix_reply(question, "Kept it.")

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert asset["status"] == "flagged" and asset["spec"]["headline"] == "Do fewer meetings ship faster?"
    failed = [result for result in asset["renditions"][0]["slides"][0]["preflight"]["results"]
              if result["status"] == "fail"]
    assert [result["rule"] for result in failed] == ["question_marks"]
    assert len(studio.llm.calls_for("design_fix")) == 2      # once before rendering, once after preflight (1 round)
    assert detail["preflight"]["passed"] is False


def test_a_design_with_no_usable_shape_is_saved_failed_and_the_captions_are_kept(studio: Studio) -> None:
    broken = {"headline": "x" * 200, "visual": {"type": "pie_chart"}}
    studio.llm.replies["design_image"] = replies.design_image_reply([broken])
    studio.llm.replies["design_fix"] = replies.fix_reply(broken)

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    assert len(detail["captions"]) == 2 and all(caption["text"] for caption in detail["captions"])
    asset = detail["assets"][0]
    assert asset["status"] == "failed" and asset["error"]["code"] == "design_failed"
    assert asset["renditions"] == [] and asset["spec"]["visual"]["type"] == "quote"     # a valid spec is stored
    assert "required shape" in studio.llm.calls_for("design_fix")[0].user
    assert detail["allowed_transitions"] == []                                 # nothing rendered: cannot move on
    assert studio.renderer.calls == []


def test_a_design_call_that_fails_keeps_the_post_and_its_captions(studio: Studio) -> None:
    studio.llm.replies["design_image"] = LLMUnavailable("The gateway did not answer.")

    detail, job = studio.produce()

    assert job["status"] == "succeeded" and _steps(job)["render"] == "skipped"
    assert detail["assets"][0]["status"] == "failed"
    assert "The gateway did not answer." in detail["assets"][0]["error"]["message"]
    assert len(detail["captions"]) == 2 and detail["revision"] == 1


def test_a_headline_that_does_not_fit_is_sent_back_with_measurements_and_rendered_again(studio: Studio) -> None:
    long_headline = "Fewer meetings every single week let product teams ship noticeably faster"   # 4 fake lines
    studio.llm.replies["design_image"] = replies.design_image_reply([replies.slide(long_headline)])
    studio.llm.replies["design_fix"] = replies.fix_reply(replies.slide("Fewer meetings ship faster"))

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    prompt = studio.llm.calls_for("design_fix")[0].user
    assert "Headline: The headline runs over 4 lines, the limit is 3" in prompt
    assert "the headline is 4 lines at the minimum size, limit 3" in prompt and "cut it to at most" in prompt
    asset = detail["assets"][0]
    assert asset["status"] == "ready" and asset["spec"]["headline"] == "Fewer meetings ship faster"
    assert studio.renderer.count("image") == 4                                 # two sizes, rendered twice
    assert "1 design corrected" in next(step["detail"] for step in job["steps"] if step["key"] == "preflight")


def test_a_fix_that_makes_things_worse_is_not_kept(studio: Studio) -> None:
    long_headline = "Fewer meetings every single week let product teams ship noticeably faster"
    worse = replies.slide(long_headline + " and happier?")
    studio.llm.replies["design_image"] = replies.design_image_reply([replies.slide(long_headline)])
    studio.llm.replies["design_fix"] = replies.fix_reply(worse)

    detail, _job = studio.produce()

    asset = detail["assets"][0]
    assert asset["status"] == "flagged" and asset["spec"]["headline"] == long_headline
    rules = {result["rule"] for result in asset["renditions"][0]["slides"][0]["preflight"]["results"]
             if result["status"] == "fail"}
    assert rules == {"headline"}


def test_a_missing_font_fails_the_visual_with_its_code_and_keeps_the_captions(studio: Studio) -> None:
    studio.renderer.error = FontMissing("Testface Sans")

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    asset = detail["assets"][0]
    assert asset["status"] == "failed" and asset["error"]["code"] == "font_missing"
    assert asset["error"]["hint"] == "Upload it or pick a bundled font."
    assert asset["spec"]["headline"] == "Fewer meetings ship faster"           # the design is kept for a retry
    assert len(detail["captions"]) == 2


def test_a_browser_that_will_not_start_fails_every_visual_and_still_saves_the_captions(studio: Studio) -> None:
    studio.renderer.open_error = RenderError("The browser could not be started.", hint="Install Google Chrome.")

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    assert {asset["status"] for asset in detail["assets"]} == {"failed"}
    assert detail["assets"][0]["error"] == {"code": "render_failed", "message": "The browser could not be started.",
                                            "hint": "Install Google Chrome."}
    assert len(detail["captions"]) == 2 and _steps(job)["save"] == "done"


def test_a_carousel_gets_one_rendition_per_slide_and_a_pdf_per_size(studio: Studio) -> None:
    detail, job = studio.produce(format="carousel", direction={"slide_count": 4})

    assert job["status"] == "succeeded", job
    assert "Write exactly 4 slides" in studio.llm.prompts("design_carousel")[0]
    assert len(detail["assets"]) == 1
    asset = detail["assets"][0]
    assert (asset["kind"], asset["status"], len(asset["spec"]["slides"])) == ("carousel", "ready", 4)
    for rendition in asset["renditions"]:
        assert [slide["index"] for slide in rendition["slides"]] == [0, 1, 2, 3]
        assert rendition["pdf"]["mime"] == "application/pdf"
        pdf = studio.client.get(rendition["pdf"]["url"])
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-1.4")
    assert detail["format"] == "carousel"


def test_with_format_auto_the_plan_chooses_the_carousel_and_a_wrong_slide_count_goes_back(studio: Studio) -> None:
    studio.llm.replies["plan"] = replies.plan_reply(format="carousel")
    studio.llm.replies["design_carousel"] = replies.carousel_reply(3)
    studio.llm.replies["design_fix"] = {"spec": {"slides": replies.carousel_reply(5)["slides"]}, "note": "Five now."}

    detail, job = studio.produce(format="auto", direction={"slide_count": 5})

    assert job["status"] == "succeeded", job
    assert detail["format"] == "carousel" and studio.row(detail["id"]).requested_format == "auto"
    assert "The carousel has 3 slides but the request fixes 5." in studio.llm.calls_for("design_fix")[0].user
    assert len(detail["assets"][0]["spec"]["slides"]) == 5


def test_a_video_gets_model_written_motion_checked_and_exported_per_size(studio: Studio) -> None:
    detail, job = studio.produce(format="video", direction={"duration_s": 8})

    assert job["status"] == "succeeded", job
    assert [step["key"] for step in job["steps"]] == [*STEPS[:6], "motion", *STEPS[6:]]
    assert _steps(job)["motion"] == "done"
    asset = detail["assets"][0]
    assert (asset["kind"], asset["status"]) == ("video", "ready")
    assert asset["spec"]["motion"]["source"] == "llm" and "@keyframes rise" in asset["spec"]["motion"]["css"]
    holds = [scene["hold_ms"] for scene in asset["spec"]["scenes"]]
    assert sum(holds) + 2 * 1400 + 300 == 8000                                 # the duration is applied by code
    motion_prompt = studio.llm.prompts("motion")[0]
    assert 'Scene 0 (selector [data-scene="0"]' in motion_prompt and "  - headline: text" in motion_prompt
    for rendition in asset["renditions"]:
        video = rendition["video"]
        assert video["motion_source"] == "llm" and video["notes"] == []
        assert (video["duration_ms"], video["fps"]) == (6000, 30)
        assert studio.client.get(video["mp4"]["url"]).content == b"fake-mp4"
        assert studio.client.get(video["gif"]["url"]).content == b"fake-gif"
        assert video["poster"]["mime"] == "image/png"
        assert len(rendition["slides"]) == 2
        motion = [result for result in rendition["slides"][0]["preflight"]["results"] if result["rule"] == "motion"]
        assert motion[0]["status"] == "pass"
    assert len(studio.llm.calls_for("motion")) == 1 and studio.llm.calls_for("motion_fix") == []
    # the first size is checked once and its frames are reused; the second size is rendered once
    assert studio.renderer.count("video") == 2
    with tenant_session(studio.ctx) as session:
        kinds = sorted(row.kind for row in session.scalars(select(models.AssetExport)))
    assert kinds == ["gif", "gif", "html", "html", "mp4", "mp4", "poster", "poster"]


def test_motion_that_never_passes_is_retried_a_bounded_number_of_times_then_the_default_is_disclosed(
        studio: Studio) -> None:
    studio.renderer.motion_ok = lambda css: False

    detail, job = studio.produce(format="video", channels=["linkedin"])

    assert job["status"] == "succeeded", job
    assert len(studio.llm.calls_for("motion")) == 1
    fixes = studio.llm.calls_for("motion_fix")
    assert len(fixes) == studio.deps.settings.motion_fix_attempts == 2
    assert "1. static: Scene 0 shows no motion" in fixes[0].user and "@keyframes rise" in fixes[0].user
    asset = detail["assets"][0]
    assert asset["status"] == "flagged"
    assert asset["spec"]["motion"] == {"source": "preset", "css": "", "note": "Default motion was used."}
    assert "Default motion was used." in asset["design_note"]
    video = asset["renditions"][0]["video"]
    assert video["motion_source"] == "preset" and video["notes"] == ["Default motion was used."]
    assert "Default motion was used." in next(step["detail"] for step in job["steps"] if step["key"] == "motion")
    assert studio.renderer.count("video") == 3 + 1          # three checked attempts, then the default motion


def test_motion_css_outside_the_allow_list_is_sent_back_without_rendering_it(studio: Studio) -> None:
    studio.llm.replies["motion"] = {"css": "body{color:red;background:url(http://evil.test/x)}", "note": "x"}

    detail, job = studio.produce(format="video", channels=["linkedin"])

    assert job["status"] == "succeeded", job
    fix_prompt = studio.llm.calls_for("motion_fix")[0].user
    assert "invalid css" in fix_prompt and "url(" in fix_prompt
    assert detail["assets"][0]["status"] == "ready"                            # the corrected motion passed
    assert "evil.test" not in json.dumps(detail["assets"][0]["spec"])
    assert studio.renderer.count("video") == 1


def test_a_reference_is_a_fact_and_one_that_cannot_be_read_is_a_warning_on_the_plan(
        studio: Studio, monkeypatch: pytest.MonkeyPatch) -> None:
    from content0.agent.steps import context
    from content0.brands.sources import SourceError

    async def refuse(url: str):
        raise SourceError("fetch_failed", "The page answered with HTTP 500.")

    monkeypatch.setattr(context, "safe_fetch", refuse)
    with tenant_session(studio.ctx) as session:
        note = models.Reference(brand_id=studio.brand_id, kind="text", title="Founder note",
                                text="We cancelled the Monday status call in March.")
        link = models.Reference(brand_id=studio.brand_id, kind="url", title="Blog post",
                                locator="https://example.test/post", text="")
        session.add_all([note, link])
        session.flush()
        ids = [note.id, link.id]

    detail, job = studio.produce(direction={"reference_ids": ids})

    assert job["status"] == "succeeded", job
    assert '[R1] (from "Founder note")\nWe cancelled the Monday status call in March.' in studio.llm.prompts("plan")[0]
    assert detail["plan"]["source_warnings"] == [
        'The reference "Blog post" could not be read: The page answered with HTTP 500.']
    assert [fact["ref"] for fact in detail["plan"]["facts"]] == ["K1", "R1"]


def test_without_any_fact_the_prompts_forbid_specific_claims(studio: Studio, wiring, alpha) -> None:
    studio.brand_id = make_brand(alpha, wiring, name="Bare Co", design=fake_design())      # no knowledge at all

    _detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    assert "state no specific facts, numbers, customers or features" in studio.llm.prompts("draft")[0]


def test_what_the_person_stated_reaches_the_editor_as_given_facts(studio: Studio, wiring, alpha) -> None:
    """A figure in the topic or the direction is a given fact: the review prompt lists it in its GIVEN FACTS
    block, apart from the knowledge, so the fact check cannot call it unsupported."""
    studio.brand_id = make_brand(alpha, wiring, name="Bare Co", design=fake_design())      # no knowledge at all
    topic = "68% of support teams answer faster with a shared inbox"

    _detail, job = studio.produce(topic=topic, direction={
        "angle": "Lead with the number", "notes": "The median first reply fell from 9 hours to 3 hours.",
        "source": "Shared inbox survey", "basis": "310 support teams, 2026"})

    assert job["status"] == "succeeded", job
    for step in ("plan", "draft", "review", "design_image"):
        prompt = studio.llm.prompts(step)[0]
        assert "GIVEN FACTS (the team's own words for this post" in prompt, step
        given = prompt.split("GIVEN FACTS (", 1)[1].split("\n\nFACTS", 1)[0]
        assert f'Topic: "{topic}"' in given, step
        assert 'Angle: "Lead with the number"' in given
        assert 'Notes: "The median first reply fell from 9 hours to 3 hours."' in given
        assert 'Source of the data: "Shared inbox survey"' in given
        assert 'Basis of the data: "310 support teams, 2026"' in given
        # with no knowledge, the facts block still allows what the person stated
        assert "beyond those stated under GIVEN FACTS" in prompt.split("\n\nFACTS", 1)[1], step
    review = studio.llm.calls_for("review")[0].text
    assert "appears in\n  NEITHER GIVEN FACTS NOR FACTS" in review
    assert "equally valid" in review                                       # the system prompt says so too


def test_a_post_with_nothing_but_a_topic_still_has_a_given_facts_block(studio: Studio) -> None:
    studio.produce(direction={})

    given = studio.llm.prompts("review")[0].split("GIVEN FACTS (", 1)[1].split("\n\nFACTS", 1)[0]
    assert given.splitlines()[1:] == [f'Topic: "{TOPIC}"']
    assert "[K1]" in studio.llm.prompts("review")[0].split("\n\nFACTS", 1)[1]


def test_text_shaped_like_markup_passes_through_as_data(studio: Studio) -> None:
    xss = '<script>alert(1)</script> 42% of teams "onerror=x'
    studio.llm.replies["design_image"] = replies.design_image_reply(
        [replies.slide("<img src=x onerror=alert(1)> ships", value="42%")])

    detail, job = studio.produce(topic=xss)

    assert job["status"] == "succeeded", job
    assert detail["topic"] == xss and xss in studio.llm.prompts("plan")[0]
    assert detail["assets"][0]["spec"]["headline"] == "<img src=x onerror=alert(1)> ships"


def test_one_tenant_s_knowledge_and_posts_never_reach_another(studio: Studio, wiring, beta, client_as) -> None:
    other_brand = make_brand(beta, wiring, name="Beta Co", design=fake_design())
    add_knowledge(beta, other_brand, "BETA-SECRET: 93% of beta customers renew after the first year.", "Beta facts")

    detail, job = studio.produce()

    assert job["status"] == "succeeded", job
    assert "BETA-SECRET" not in studio.llm.all_text() and "Beta Co" not in studio.llm.all_text()
    assert {call.ctx.tenant for call in studio.llm.calls} == {"alpha"}
    assert studio.renderer.tenants == ["alpha"]
    as_beta = client_as(beta)
    assert as_beta.get(f"/api/posts/{detail['id']}").status_code == 404
    assert as_beta.get(detail["assets"][0]["renditions"][0]["slides"][0]["image"]["url"]).status_code == 404
    refused = as_beta.post("/api/posts", json={"brand_id": studio.brand_id, "topic": TOPIC, "channels": ["x"],
                                               "format": "image"})
    assert refused.status_code == 404
    with tenant_session(beta) as session:
        assert session.scalars(select(models.Post)).all() == []


def test_regenerating_with_other_channels_replaces_the_content_and_keeps_the_history(studio: Studio) -> None:
    detail, _job = studio.produce(channels=["linkedin", "x"])
    first_assets = [asset["id"] for asset in detail["assets"]]
    old_files = [slide["image"]["url"] for asset in detail["assets"] for rendition in asset["renditions"]
                 for slide in rendition["slides"]]
    studio.llm.replies["design_image"] = replies.design_image_reply([replies.slide("One call less each week")])

    started = studio.post(f"/api/posts/{detail['id']}/regenerate",
                          {"direction": {"angle": "Make it practical"}, "channels": ["linkedin", "instagram"]})
    again = studio.detail(detail["id"])

    assert studio.job(started["job_id"])["status"] == "succeeded"
    assert [caption["channel"] for caption in again["captions"]] == ["linkedin", "instagram"]
    with tenant_session(studio.ctx) as session:
        channels = sorted(row.channel for row in session.scalars(select(models.PostCaption)))
    assert channels == ["instagram", "linkedin"]                               # the X caption is gone
    assert [asset["id"] for asset in again["assets"]] == first_assets[:1]      # the row is reused, option 1 removed
    assert again["assets"][0]["version"] == 2 and again["assets"][0]["selected"]
    assert again["assets"][0]["spec"]["headline"] == "One call less each week"
    assert again["revision"] == 2 and again["title"] == "Fewer meetings"
    history = studio.client.get(f"/api/posts/{detail['id']}/revisions").json()["data"]["items"]
    assert [(item["number"], item["kind"]) for item in history] == [(2, "generated"), (1, "generated")]
    first = studio.client.get(f"/api/posts/{detail['id']}/revisions/1").json()["data"]
    assert first["assets"][0]["spec"]["headline"] == "Fewer meetings ship faster"
    assert all(studio.client.get(url).status_code == 404 for url in old_files)   # replaced files are deleted
    assert 'Angle: "Make it practical"' in studio.llm.prompts("plan")[-1]


def test_a_cancelled_job_saves_nothing_and_releases_the_post(studio: Studio, monkeypatch: pytest.MonkeyPatch) -> None:
    from content0.jobs.reporter import StepReporter

    original = StepReporter.cancelled
    monkeypatch.setattr(StepReporter, "cancelled",
                        lambda self: original(self) or any(step.key == "draft" and step.status == "done"
                                                           for step in self.steps()))

    created = studio.create()
    job, detail = studio.job(created["job_id"]), studio.detail(created["post_id"])

    assert job["status"] == "cancelled"
    assert _steps(job)["draft"] == "done" and _steps(job)["review"] == "pending"
    assert (detail["captions"], detail["assets"], detail["revision"]) == ([], [], 0)
    assert studio.row(created["post_id"]).job_id is None
