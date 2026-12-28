"""What code decides about a design: cleaning the model's JSON, the request's overrides, the brand's rules,
sizes and modes."""

from __future__ import annotations

from content0.agent.state import PlanDraft, PostState
from content0.agent.steps import design
from content0.agent.steps.context import resolve_mode, resolve_sizes
from content0.agent.steps.plan import _checked, _PlanItem, resolve_format_mode_sizes
from content0.agent.steps.review import score_of
from content0.contracts.production import Direction, PostRequest
from content0.contracts.specs import CarouselSpec, SlideSpec, VideoSpec
from content0.render.video import build_timeline
from tests.support.design_fixtures import bundle


def _post(fmt: str = "image", **direction: object) -> PostState:
    made = bundle()
    made.design.copy_rules.max_words = 12
    made.design.copy_rules.forbid_question_marks = True
    request = PostRequest(post_id="po_1", brand_id=made.brand_id, topic="42% of teams ship faster in 2026",
                          channels=["linkedin", "x"], format=fmt, direction=Direction(**direction))  # type: ignore[arg-type]
    return PostState(request=request, post_id="po_1", bundle=made,
                     plan=PlanDraft(key_message="Ship faster", angle="Proof", series_label="Field notes",
                                    source="Delivery survey", basis="1,200 teams"))


def _slide(**over: object) -> dict:
    return {"series_label": "Whatever", "headline": "Fewer meetings ship faster", "highlight": ["ship faster"],
            "visual": {"type": "hero_number", "value": "42%", "caption": "of teams"},
            "footer": {"source": "Invented Institute", "basis": None}, **over}


def test_unknown_keys_are_dropped_and_code_sets_the_label_and_the_footer() -> None:
    post = _post()
    raw = _slide(color="red", visual={"type": "hero_number", "value": "42%", "caption": "of teams", "font": "x"})

    spec, errors = design.parse_spec("image", raw)
    assert errors == [] and isinstance(spec, SlideSpec)
    design.normalise(post, spec)

    assert spec.series_label == "Field notes"                                   # from the plan, not the model
    assert (spec.footer.source, spec.footer.basis) == ("Delivery survey", "1,200 teams")   # never invented
    assert spec.highlight == ["ship faster"]
    assert design.violations_of(post, spec) == []


def test_highlights_that_are_not_in_the_headline_are_dropped_and_the_count_is_capped() -> None:
    post = _post()
    spec, _ = design.parse_spec("image", _slide(highlight=["Ship Faster", "not there", "meetings"]))
    design.normalise(post, spec)  # type: ignore[arg-type]
    assert spec.highlight == ["Ship Faster"]                                    # region allows at most one


def test_stat_rows_fill_what_the_value_states_and_ranked_bars_are_sorted_keeping_the_key_bar() -> None:
    post = _post()
    stats, _ = design.parse_spec("image", _slide(visual={"type": "stat_rows", "rows": [
        {"value": "42%", "percent": 10, "caption": "ship faster"}, {"value": "3 of 5", "percent": 0, "caption": "x"}]}))
    design.normalise(post, stats)  # type: ignore[arg-type]
    assert [row.percent for row in stats.visual.rows] == [42, 60]               # type: ignore[union-attr]

    ranked, _ = design.parse_spec("image", _slide(visual={"type": "ranked_bars", "key_index": 0, "bars": [
        {"label": "B", "value_text": "10", "value": 10}, {"label": "A", "value_text": "42", "value": 42},
        {"label": "C", "value_text": "7", "value": 7}]}))
    design.normalise(post, ranked)  # type: ignore[arg-type]
    assert [bar.label for bar in ranked.visual.bars] == ["A", "B", "C"]         # type: ignore[union-attr]
    assert ranked.visual.key_index == 1                                         # type: ignore[union-attr]


def test_a_shape_the_schema_refuses_is_reported_in_words_the_designer_can_act_on() -> None:
    spec, errors = design.parse_spec("image", {"headline": "x" * 200, "visual": {"type": "pie_chart"}})
    assert spec is None and any("headline" in error for error in errors)
    spec, errors = design.parse_spec("carousel", {"slides": [_slide()]})
    assert spec is None and "slides" in errors[0]
    assert design.parse_spec("image", "not an object")[0] is None


def test_brand_rules_and_fixed_choices_of_the_request_are_violations() -> None:
    post = _post(visual_type="steps", slide_count=5)
    spec, _ = design.parse_spec("carousel", {"slides": [
        _slide(headline="Do fewer meetings really ship faster for every team here today and tomorrow?"),
        _slide(visual={"type": "hero_number", "value": "57%", "caption": "of teams"}), _slide()]})
    design.normalise(post, spec)  # type: ignore[arg-type]

    found = {(violation.slide_index, violation.rule) for violation in design.violations_of(post, spec)}  # type: ignore[arg-type]
    assert {(0, "question_marks"), (0, "max_words"), (1, "numbers_match"), (0, "visual_allowed")} <= found
    messages = [violation.message for violation in design.violations_of(post, spec)]  # type: ignore[arg-type]
    assert "The carousel has 3 slides but the request fixes 5." in messages
    assert 'The number "57%" does not occur in the copy.' in messages


def test_the_requested_duration_is_applied_to_the_holds_by_code() -> None:
    post = _post("video", duration_s=10)
    spec, _ = design.parse_spec("video", {"scenes": [{"slide": _slide(), "hold_ms": 1500},
                                                     {"slide": _slide(), "hold_ms": 3000}]})
    design.normalise(post, spec)  # type: ignore[arg-type]
    assert isinstance(spec, VideoSpec)
    assert build_timeline(spec).total_ms == 10_000
    assert spec.scenes[1].hold_ms == 2 * spec.scenes[0].hold_ms


def test_a_video_scene_given_without_the_slide_wrapper_is_still_read_and_holds_are_clamped() -> None:
    spec, errors = design.parse_spec("video", {"scenes": [{**_slide(), "hold_ms": 99_000}]})
    assert errors == [] and isinstance(spec, VideoSpec) and spec.scenes[0].hold_ms == 6000


def test_a_failed_asset_still_stores_a_valid_spec_of_its_kind() -> None:
    post = _post()
    for kind, model in (("image", SlideSpec), ("carousel", CarouselSpec), ("video", VideoSpec)):
        asset = design.failed_asset(post, kind, 0, "No design.")
        assert isinstance(asset.spec, model) and asset.failed and asset.error.code == "design_failed"  # type: ignore[union-attr]
        model.model_validate(asset.spec.model_dump(mode="json"))


def test_one_option_when_the_visual_type_is_forced_else_the_brand_s_number_capped_at_two() -> None:
    post = _post()
    post.bundle.design.process.design_options = 2
    assert design.option_count(post) == 2
    assert design.option_count(_post(visual_type="quote")) == 1


def test_sizes_per_channel_follow_the_direction_then_the_channel_default_and_equal_sizes_are_shared() -> None:
    made = bundle()
    assert resolve_sizes(made, ["linkedin", "instagram", "x"], None) == {
        "linkedin_portrait": ["linkedin", "instagram"], "x_landscape": ["x"]}   # 1080x1350 twice: rendered once
    assert resolve_sizes(made, ["linkedin", "x"], {"linkedin": "linkedin_square", "x": "nope"}) == {
        "linkedin_square": ["linkedin"], "x_landscape": ["x"]}


def test_the_mode_is_the_direction_s_then_the_default_then_the_first_which_is_said() -> None:
    made = bundle()
    assert resolve_mode(made, Direction(mode="light")) == ("light", "")
    assert resolve_mode(made, Direction(mode="unknown")) == ("dark", "")
    made.design.default_mode = None
    mode, note = resolve_mode(made, Direction())
    assert mode == "dark" and "first mode (Dark)" in note


def test_the_plan_keeps_only_known_fact_ids_and_attributions_that_are_really_stated() -> None:
    post = _post()
    post.plan = None
    from content0.agent.state import Fact

    post.facts = [Fact(ref="K1", title="Delivery Survey 2026", text="42% of 1,200 product teams ship faster.")]
    item = _PlanItem(id="p1", key_message="Ship faster", facts_to_use=["[k1]", "K9"], format="carousel",
                     attribution={"source": "delivery survey 2026", "basis": "a made-up panel"})
    plan = _checked(post, item)

    assert plan.facts_to_use == ["K1"]
    assert (plan.source, plan.basis) == ("delivery survey 2026", None)
    invented = _checked(post, _PlanItem(id="p1", key_message="x", attribution={"source": "Invented Institute"}))
    assert invented.source is None and any("source" in gap for gap in invented.gaps)

    post.plan = plan
    post.request.format = "auto"
    resolve_format_mode_sizes(post)
    assert (post.format, post.mode) == ("carousel", "dark")
    post.plan.format = "video"                                 # A04: video only when requested
    resolve_format_mode_sizes(post)
    assert post.format == "image"


def test_scores_are_clamped_and_nonsense_is_no_score() -> None:
    assert [score_of(value) for value in (0, 7.6, "9", 14, None, "great")] == [1, 8, 9, 10, None, None]
