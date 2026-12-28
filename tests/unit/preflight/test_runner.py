"""``run_preflight`` as a whole: one result per enabled rule, severities, order, determinism, the fix list."""

from __future__ import annotations

from typing import Any

import pytest

from content0.contracts.preflight import PreflightReport, summarise
from content0.contracts.render import MotionCheck, MotionIssue
from content0.preflight import runner
from content0.preflight.common import Check, Outcome, region_of
from content0.preflight.rules import RULES
from content0.preflight.runner import FIXABLE_RULES, fixable_failures, motion_result, run_preflight, with_motion
from tests.fixtures.preflight.builders import context, good_dom, layer, make_bundle, make_png, result, run


def broken_dom():
    """Four failures: a question mark, four headline lines, an overflowing caption, a shadow."""
    dom = good_dom()
    layer(dom, "headline").text = "Do teams ship 68% faster?"
    layer(dom, "headline").lines = 4
    layer(dom, "caption").overflow = True
    dom.effects = ["shadow"]
    return dom


def test_every_rule_of_the_contract_has_a_check() -> None:
    from content0.contracts.design_system import PREFLIGHT_RULES
    assert set(RULES) == set(PREFLIGHT_RULES)


def test_failures_are_listed_first_and_the_report_does_not_pass() -> None:
    report = run(None, broken_dom())
    statuses = [item.status for item in report.results]
    failing = [item.rule for item in report.results if item.status == "fail"]
    assert not report.passed
    assert set(failing) == {"question_marks", "headline", "text_fits", "effects"}
    assert statuses[:4] == ["fail"] * 4 and "fail" not in statuses[4:]
    assert statuses[-1] == "skipped"
    assert len(report.results) == len(RULES)             # nothing is dropped
    assert summarise([report]).failed == 4


def test_the_same_input_gives_the_same_report() -> None:
    first, second = run(None, broken_dom()), run(None, broken_dom())
    assert [item.model_dump() for item in first.results] == [item.model_dump() for item in second.results]
    assert first.passed == second.passed
    assert first.checked_at.tzinfo is not None
    PreflightReport.model_validate_json(first.model_dump_json())        # details are plain JSON


def test_a_rule_switched_off_yields_no_result() -> None:
    def off(data: dict[str, Any]) -> None:
        data["preflight"] = [rule for rule in data["preflight"] if rule["rule"] not in ("effects", "headline")]
    report = run(make_bundle(off), broken_dom())
    rules = [item.rule for item in report.results]
    assert "effects" not in rules and "headline" not in rules
    assert len(rules) == len(RULES) - 2

    def nothing(data: dict[str, Any]) -> None:
        data["preflight"] = []
    empty = run(make_bundle(nothing), broken_dom())
    assert empty.results == [] and empty.passed


def test_a_violation_with_severity_warning_is_a_warning_and_the_report_still_passes() -> None:
    def warn(data: dict[str, Any]) -> None:
        for rule in data["preflight"]:
            rule["severity"] = "warn"
    report = run(make_bundle(warn), broken_dom())
    assert report.passed
    warned = [item.rule for item in report.results if item.status == "warn"]
    assert set(warned) == {"question_marks", "headline", "text_fits", "effects"}
    assert [item.status for item in report.results][:4] == ["warn"] * 4
    assert summarise([report]).warned == 4 and fixable_failures(report) == []


def test_a_rule_listed_twice_yields_one_result() -> None:
    def twice(data: dict[str, Any]) -> None:
        data["preflight"].append({"rule": "effects", "severity": "warn", "params": {}})
    assert result(run(make_bundle(twice), broken_dom()), "effects").status == "fail"


def test_rule_numbers_come_from_the_design_system_and_its_params() -> None:
    def tune(data: dict[str, Any]) -> None:
        data["margins"]["safe_px"] = 60
        next(rule for rule in data["preflight"] if rule["rule"] == "approved_colors")["params"] = {"min_share": 0.5}
    report = run(make_bundle(tune), png=make_png(rects=[((100, 600, 300, 300), "#FF00AA")]))
    assert result(report, "safe_margin").status == "fail"              # the page was laid out for 48 px
    assert result(report, "approved_colors").status == "pass"          # 6% is below the brand's own floor


def test_a_rule_that_cannot_be_evaluated_is_skipped_with_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(check: Check) -> Outcome:
        raise ZeroDivisionError("boom")
    monkeypatch.setitem(RULES, "effects", ("Effects", explode))
    report = run()
    found = result(report, "effects")
    assert found.status == "skipped" and "ZeroDivisionError" in found.message
    assert report.passed and len(report.results) == len(RULES)

    unreadable = run(png=b"")
    skipped = {item.rule for item in unreadable.results if item.status == "skipped"}
    assert {"canvas_size", "approved_colors", "mark_share"} <= skipped
    assert all(item.message for item in unreadable.results)


def test_fixable_failures_are_the_failed_rules_a_copy_change_can_fix() -> None:
    report = run(None, broken_dom())
    fixable = fixable_failures(report)
    assert [item.rule for item in fixable] == ["question_marks", "headline", "text_fits"]
    assert all(item.status == "fail" for item in fixable)
    assert set(FIXABLE_RULES) == {"max_words", "question_marks", "text_fits", "headline", "numbers_match",
                                  "text_case"}
    assert fixable_failures(run()) == []


def test_motion_is_skipped_inside_run_preflight_and_filled_from_the_render_check() -> None:
    bundle = make_bundle()
    scene = run(bundle, ctx=context(kind="video_scene"))
    assert result(scene, "motion").status == "skipped" and scene.passed

    ok = with_motion(scene, bundle, MotionCheck(ok=True), "llm")
    assert result(ok, "motion").status == "pass" and ok.passed and ok.checked_at == scene.checked_at
    assert len(ok.results) == len(scene.results)

    preset = motion_result(bundle, MotionCheck(ok=True), "preset")
    assert preset is not None and preset.status == "pass" and "Default motion was used" in preset.message

    bad = with_motion(scene, bundle, MotionCheck(ok=False, issues=[
        MotionIssue(kind="static", message="Scene 2 does not move.")]), "llm")
    assert not bad.passed and bad.results[0].rule == "motion"
    assert "Scene 2 does not move" in bad.results[0].message

    def off(data: dict[str, Any]) -> None:
        data["preflight"] = [rule for rule in data["preflight"] if rule["rule"] != "motion"]
    silent = make_bundle(off)
    assert motion_result(silent, MotionCheck(ok=False), "llm") is None
    report = run(silent)
    assert with_motion(report, silent, MotionCheck(ok=False), "llm") is report


def test_run_preflight_does_not_change_its_input() -> None:
    bundle, dom = make_bundle(), broken_dom()
    before = (bundle.model_dump(), dom.model_dump())
    run(bundle, dom)
    assert (bundle.model_dump(), dom.model_dump()) == before
    assert runner.run_preflight is run_preflight


@pytest.mark.parametrize(("part", "region"), [
    ("headline", "headline"), ("Series-Label", "series_label"), ("footer.source", "footer"),
    ("footer_rule", "footer"), ("hero_number", "hero_visual"), ("bars", "hero_visual"),
    ("hero_visual", "hero_visual"), ("scene", None), ("background", None), ("page_indicator", "page_indicator"),
])
def test_a_measured_part_maps_to_its_anatomy_region(part: str, region: str | None) -> None:
    assert region_of(part) == region
