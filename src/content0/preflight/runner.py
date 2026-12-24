"""``run_preflight``: pure and deterministic (no LLM, no network, no browser)."""

from __future__ import annotations

import logging

from content0.clock import utc_now
from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import DesignSystem, PreflightRuleConfig
from content0.contracts.preflight import PreflightContext, PreflightReport, RuleResult
from content0.contracts.render import MotionCheck, RenderedStill
from content0.contracts.specs import SlideSpec
from content0.preflight.common import Check, Outcome, Skip
from content0.preflight.rules import RULES
from content0.preflight.rules.data import motion_outcome

log = logging.getLogger(__name__)

# the failures a change of on-image text can fix (agent.md, step `preflight`)
FIXABLE_RULES = ("max_words", "question_marks", "text_fits", "headline", "numbers_match", "text_case")
_STATUS_ORDER = {"fail": 0, "warn": 1, "pass": 2, "skipped": 3}


def run_preflight(bundle: BrandBundle, spec: SlideSpec, still: RenderedStill,
                  context: PreflightContext) -> PreflightReport:
    """Exactly one result per enabled rule; a rule that cannot be evaluated is ``skipped`` with the reason."""
    results = []
    for config in _enabled(bundle.design):
        check = Check(bundle=bundle, spec=spec, still=still, context=context, config=config)
        results.append(_evaluate(check, config))
    return _report(results)


def fixable_failures(report: PreflightReport) -> list[RuleResult]:
    """The failures a copy change can fix (max_words, question_marks, text_fits, headline, numbers_match,
    text_case)."""
    return [result for result in report.results if result.status == "fail" and result.rule in FIXABLE_RULES]


def motion_result(bundle: BrandBundle, check: MotionCheck, motion_source: str) -> RuleResult | None:
    """The ``motion`` rule result of a video from the renderer's motion check; None when the rule is off."""
    config = bundle.design.rule("motion")
    if config is None:
        return None
    return _result(config, motion_outcome(check, motion_source))


def with_motion(report: PreflightReport, bundle: BrandBundle, check: MotionCheck,
                motion_source: str) -> PreflightReport:
    """``report`` of a video scene with its ``motion`` result replaced by the render check's verdict."""
    result = motion_result(bundle, check, motion_source)
    if result is None:
        return report
    others = [item for item in report.results if item.rule != "motion"]
    return _report([*others, result], checked_at=report)


def _enabled(design: DesignSystem) -> list[PreflightRuleConfig]:
    seen: set[str] = set()
    enabled = []
    for config in design.preflight:
        if config.rule not in seen:
            seen.add(config.rule)
            enabled.append(config)
    return enabled


def _evaluate(check: Check, config: PreflightRuleConfig) -> RuleResult:
    label, rule = RULES[config.rule]
    try:
        return _result(config, rule(check))
    except Skip as skip:
        return RuleResult(rule=config.rule, label=label, status="skipped", severity=config.severity,
                          message=skip.reason, details=skip.details)
    except Exception as error:  # noqa: BLE001 - one broken rule must not hide the others; it is shown as skipped
        log.exception("preflight rule %s could not be evaluated", config.rule)
        return RuleResult(rule=config.rule, label=label, status="skipped", severity=config.severity,
                          message=f"This rule could not be evaluated ({type(error).__name__}).",
                          details={"error": str(error)})


def _result(config: PreflightRuleConfig, outcome: Outcome) -> RuleResult:
    status = "pass" if outcome.ok else ("warn" if outcome.warn_only else config.severity)
    return RuleResult(rule=config.rule, label=RULES[config.rule][0], status=status, severity=config.severity,
                      message=outcome.message, details=outcome.details)


def _report(results: list[RuleResult], checked_at: PreflightReport | None = None) -> PreflightReport:
    ordered = sorted(results, key=lambda result: _STATUS_ORDER[result.status])      # stable: failures first
    return PreflightReport(passed=not any(result.status == "fail" for result in ordered), results=ordered,
                           checked_at=checked_at.checked_at if checked_at else utc_now())
