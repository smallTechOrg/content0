from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from content0.contracts import api
from content0.contracts.base import ErrorInfo
from content0.contracts.brand import BrandProfile, ProvenanceEntry
from content0.contracts.design_system import DesignSystem
from content0.contracts.jobs import JobView, StepState, UsageView
from content0.contracts.preflight import PreflightReport, RuleResult, summarise
from content0.contracts.production import Direction, Plan, RefineRequest
from content0.contracts.render import Box, DomReport, TextLayer
from content0.contracts.specs import CarouselSpec, SlideSpec, VideoSpec, slides_of
from tests.support.design_fixtures import bundle, design_dict

NOW = datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC)

SLIDE = {
    "series_label": "Field notes", "headline": "Teams ship faster with fewer hand-offs",
    "highlight": ["fewer hand-offs"], "visual": {"type": "hero_number", "value": "68%", "caption": "of teams"},
    "footer": {"source": "Example survey", "basis": "n=120"},
}


def test_a_design_system_round_trips_through_json() -> None:
    design = DesignSystem.model_validate(design_dict())
    again = DesignSystem.model_validate_json(design.model_dump_json())
    assert again == design
    assert again.color("signal") == "#C8702A"
    assert again.size("x_landscape").flow == "split"  # type: ignore[union-attr]
    assert again.region("headline").max_lines == 3  # type: ignore[union-attr]
    assert again.allowed_visual("steps") is not None
    assert again.rule("canvas_size").severity == "fail"  # type: ignore[union-attr]


def test_the_schema_example_of_the_spec_validates() -> None:
    data = design_dict()
    data["color_rules"] = [
        {"kind": "roles_only_on", "roles": ["positive_mark", "negative_mark", "pending_mark"], "parts": ["data_mark"]},
        {"kind": "max_area_share", "roles": ["positive_mark"], "max_share": 0.05},
        {"kind": "text_color_min_role", "role": "highlight", "modes": ["light"],
         "text_roles": ["headline", "hero_number"]},
        {"kind": "text_on_role", "on": "highlight", "use": "on_highlight"},
    ]
    data["copy_rules"] = {"max_words": 35, "max_words_parts": ["headline", "hero_visual"],
                          "forbid_question_marks": True, "case": "sentence", "one_idea": True,
                          "never_add_claims": True, "numbers_verbatim": True, "forbidden_words": ["synergy"]}
    data["process"] = {"design_options": 2, "ask_mode": True, "design_note": True}
    design = DesignSystem.model_validate(data)
    assert [rule.kind for rule in design.color_rules] == [
        "roles_only_on", "max_area_share", "text_color_min_role", "text_on_role"]


@pytest.mark.parametrize(("path", "value"), [
    (("palette", 0, "hex"), "C8702A"),
    (("palette", 0, "token"), "Not Kebab"),
    (("text_roles", "headline", "weight"), 950),
    (("text_roles", "headline", "tracking_em"), 0.9),
    (("sizes", 0, "width"), 100),
    (("margins", "safe_px"), 999),
    (("modes", "dark", "logo_ground"), "grey"),
    (("process", "design_options"), 3),
    (("preflight", 0, "rule"), "made_up_rule"),
    (("visuals", "allowed", 0, "type"), "pie_chart"),
])
def test_out_of_range_or_unknown_values_are_refused(path: tuple, value: object) -> None:
    data = design_dict()
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError):
        DesignSystem.model_validate(data)


def test_unknown_fields_are_rejected_everywhere() -> None:
    data = design_dict()
    data["brand_colour"] = "#000000"
    with pytest.raises(ValidationError):
        DesignSystem.model_validate(data)
    with pytest.raises(ValidationError):
        SlideSpec.model_validate({**SLIDE, "font": "Anything"})
    with pytest.raises(ValidationError):
        api.PostCreate.model_validate({"brand_id": "br_1", "topic": "A topic", "channels": ["x"], "format": "auto",
                                       "tenant": "beta"})


def test_every_visual_type_validates_and_is_told_apart_by_its_type() -> None:
    visuals = [
        {"type": "hero_number", "value": "68%", "caption": "of teams"},
        {"type": "stat_rows", "rows": [{"value": "68%", "percent": 68, "caption": "a"}]},
        {"type": "compare_bars", "bars": [{"label": "2025", "value_text": "41%", "value": 41},
                                          {"label": "2026", "value_text": "68%", "value": 68}],
         "changed_index": 1, "changed_role": "highlight", "moved": True, "axis_label": None},
        {"type": "ranked_bars", "bars": [{"label": "A", "value_text": "12.5", "value": 12.5}], "key_index": 0},
        {"type": "steps", "steps": [{"title": "One", "detail": None}, {"title": "Two", "detail": "then"}]},
        {"type": "quote", "text": "Said plainly.", "attribution": "Someone"},
    ]
    for visual in visuals:
        slide = SlideSpec.model_validate({**SLIDE, "visual": visual})
        assert slide.visual.type == visual["type"]
        assert SlideSpec.model_validate_json(slide.model_dump_json()) == slide
    with pytest.raises(ValidationError):
        SlideSpec.model_validate({**SLIDE, "visual": {"type": "pie", "value": "1"}})


def test_spec_bounds_carousel_three_to_ten_video_one_to_five_scenes() -> None:
    assert len(CarouselSpec.model_validate({"slides": [SLIDE] * 3}).slides) == 3
    with pytest.raises(ValidationError):
        CarouselSpec.model_validate({"slides": [SLIDE] * 2})
    with pytest.raises(ValidationError):
        CarouselSpec.model_validate({"slides": [SLIDE] * 11})
    video = VideoSpec.model_validate({"scenes": [{"slide": SLIDE, "hold_ms": 2000}]})
    assert video.motion.source == "preset"
    assert len(slides_of(video)) == 1
    with pytest.raises(ValidationError):
        VideoSpec.model_validate({"scenes": [{"slide": SLIDE, "hold_ms": 100}]})
    with pytest.raises(ValidationError):
        VideoSpec.model_validate({"scenes": [{"slide": SLIDE, "hold_ms": 2000}] * 6})
    with pytest.raises(ValidationError):
        SlideSpec.model_validate({**SLIDE, "headline": "x" * 141})


def test_timestamps_serialise_ending_in_z_and_come_back_aware() -> None:
    report = PreflightReport(passed=True, results=[], checked_at=NOW)
    assert report.model_dump(mode="json")["checked_at"] == "2026-03-04T05:06:07Z"
    back = PreflightReport.model_validate_json(report.model_dump_json())
    assert back.checked_at == NOW and back.checked_at.tzinfo is not None
    naive = PreflightReport(passed=True, results=[], checked_at=datetime(2026, 3, 4, 5, 6, 7))
    assert naive.checked_at.tzinfo is UTC


def test_optional_api_fields_are_left_out_and_nullable_ones_stay() -> None:
    job = JobView(id="job_1", kind="produce_post", status="queued", steps=[], usage=UsageView(), created_at=NOW)
    dumped = job.model_dump(mode="json")
    assert "error" not in dumped and "result" not in dumped and "started_at" not in dumped
    step = StepState(key="plan", label="Plan", hint="").model_dump(mode="json")
    assert "seconds" not in step and step["status"] == "pending"
    assert ErrorInfo(code="c", message="m").model_dump(mode="json") == {"code": "c", "message": "m"}
    caption = api.Caption(channel="x", text="t", chars=1, limit=280, score=None, draft_score=None,
                          review_notes="", flags=[])
    assert caption.model_dump(mode="json")["score"] is None           # `number | null` is always present
    with pytest.raises(ValidationError):
        api.Caption.model_validate({"channel": "x", "text": "t", "chars": 1, "limit": 280, "review_notes": "",
                                    "flags": []})                         # score is required, though nullable
    assert Direction(angle="a").model_dump(mode="json") == {"angle": "a"}
    assert JobView.model_validate(dumped) == job


def test_source_create_is_a_union_told_apart_by_kind() -> None:
    adapter: TypeAdapter = TypeAdapter(api.SourceCreate)
    assert adapter.validate_python({"kind": "paste", "title": "T", "text": "body"}).kind == "paste"
    assert adapter.validate_python({"kind": "website", "url": "https://example.test"}).kind == "website"
    assert adapter.validate_python({"kind": "figma", "url": "https://figma.example/file"}).kind == "figma"
    with pytest.raises(ValidationError):
        adapter.validate_python({"kind": "paste", "url": "https://example.test"})
    with pytest.raises(ValidationError):
        adapter.validate_python({"kind": "dropbox", "url": "https://example.test"})


def test_post_create_bounds() -> None:
    base = {"brand_id": "br_1", "topic": "A real topic", "channels": ["linkedin", "x"], "format": "auto"}
    assert api.PostCreate.model_validate(base).direction is None
    for bad in ({"topic": "ab"}, {"channels": []}, {"channels": ["x", "x"]}, {"channels": ["tiktok"]},
                {"format": "gif"}, {"direction": {"slide_count": 2}}, {"direction": {"duration_s": 30}}):
        with pytest.raises(ValidationError):
            api.PostCreate.model_validate({**base, **bad})


def test_refine_body_needs_its_target_and_an_instruction_or_quick_key() -> None:
    assert RefineRequest.model_validate({"target": "captions", "quick": "shorter"}).instruction == ""
    assert RefineRequest.model_validate({"target": "caption", "channel": "x", "instruction": "tighter"}).channel == "x"
    for bad in ({"target": "caption", "instruction": "tighter"}, {"target": "asset", "instruction": "tighter"},
                {"target": "captions"}, {"target": "captions", "quick": "funnier"},
                {"target": "captions", "instruction": "x" * 1001}):
        with pytest.raises(ValidationError):
            RefineRequest.model_validate(bad)


def test_status_change_override_reason_is_ten_to_five_hundred_characters() -> None:
    assert api.StatusChange.model_validate({"status": "approved", "override_reason": "Checked by hand."})
    with pytest.raises(ValidationError):
        api.StatusChange.model_validate({"status": "approved", "override_reason": "ok"})
    with pytest.raises(ValidationError):
        api.StatusChange.model_validate({"status": "published"})


def test_profile_plan_provenance_and_bundle_round_trip() -> None:
    profile = BrandProfile.model_validate({
        "name": "Example Co", "tagline": None, "summary": "Makes things.", "language": "en",
        "voice": {"description": "plain", "traits": ["calm"], "do": ["be clear"], "dont": ["shout"]},
        "audience": [{"name": "Ops leads", "description": "busy"}],
        "offerings": [{"name": "Thing", "description": "it works", "priority": 1}],
        "pillars": [{"name": "Craft", "description": "how", "share": 0.4}],
        "series": [{"label": "Field notes", "description": "weekly"}],
        "channels": [{"channel": "linkedin", "status": "active", "notes": ""}],
        "example_posts": [{"channel": "x", "text": "Hello"}],
        "hashtags": {"always": ["#example"], "never": [], "max_per_post": 5},
        "logo_rules": ["Never stretch it."], "goals": ["Be known for craft"],
    })
    assert BrandProfile.model_validate_json(profile.model_dump_json()) == profile
    entry = ProvenanceEntry(status="source", source_id="src_1", quote="Makes things.", updated_at=NOW)
    assert "note" not in entry.model_dump(mode="json")
    plan = Plan(key_message="k", angle="a")
    assert plan.model_dump(mode="json")["attribution"] == {"source": None, "basis": None}
    packed = bundle()
    assert type(packed).model_validate_json(packed.model_dump_json()) == packed


def test_dom_report_and_preflight_summary() -> None:
    layer = TextLayer(part="headline", text_role="headline", text="Hi", font_family="Testface Sans",
                      font_weight=700, font_loaded=True, font_size_px=64, letter_spacing_em=0, text_transform="none",
                      color="#101820", box=Box(x=48, y=200, w=600, h=80), lines=1, overflow=False)
    dom = DomReport(width=1080, height=1350, background="#F7F5F0", mode="light", size_key="linkedin_portrait",
                    texts=[layer])
    assert DomReport.model_validate_json(dom.model_dump_json()) == dom
    results = [RuleResult(rule="canvas_size", label="Size", status="pass", severity="fail", message="ok"),
               RuleResult(rule="max_words", label="Words", status="fail", severity="fail", message="41 words"),
               RuleResult(rule="contrast", label="Contrast", status="warn", severity="warn", message="low")]
    summary = summarise([PreflightReport(passed=False, results=results, checked_at=NOW)])
    assert (summary.passed, summary.failed, summary.warned) == (False, 1, 1)


def test_the_pack_contract_carries_what_a_person_needs_to_post_by_hand() -> None:
    file_ref = api.FileRef(id="f_1", url="/api/files/f_1", mime="image/png", bytes=10, width=1080, height=1350)
    channel = api.ChannelPack(channel="linkedin", label="LinkedIn company page", caption="Hello #a", hashtags=["#a"],
                              chars=8, limit=3000, size_key="linkedin_portrait", width=1080, height=1350,
                              files=[api.PackFile(name="image.png", role="image", index=1, file=file_ref)], notes=[],
                              zip_url="/api/posts/po_1/pack.zip?channel=linkedin")
    pack = api.PostPack(post_id="po_1", title="T", format="image", status="approved", revision=3, approved_at=NOW,
                        approved_by="dev", channels=[channel], zip_url="/api/posts/po_1/pack.zip")
    assert api.PostPack.model_validate_json(pack.model_dump_json()) == pack
