"""Preflight: deterministic checks over a rendered slide."""

from __future__ import annotations

from typing import Any, Literal

from content0.contracts.base import ApiModel, Contract, UtcDateTime


class PreflightContext(Contract):
    source_texts: list[str]          # captions, topic, direction notes, cited facts: where numbers may come from
    kind: Literal["image", "carousel_slide", "video_scene"]
    slide_index: int = 0
    padded: bool = False             # video exported with 1 px padding


class RuleResult(ApiModel):
    rule: str
    label: str
    status: Literal["pass", "fail", "warn", "skipped"]
    severity: Literal["fail", "warn"]
    message: str
    details: dict[str, Any] = {}


class PreflightReport(ApiModel):
    passed: bool                     # no result with status "fail"
    results: list[RuleResult]
    checked_at: UtcDateTime


class PreflightSummary(ApiModel):
    passed: bool
    failed: int
    warned: int


class SpecViolation(ApiModel):
    """A brand rule a spec breaks, found before rendering (``preflight/spec_check.py``)."""

    rule: str
    message: str
    slide_index: int = 0


def summarise(reports: list[PreflightReport]) -> PreflightSummary:
    failed = sum(1 for report in reports for result in report.results if result.status == "fail")
    warned = sum(1 for report in reports for result in report.results if result.status == "warn")
    return PreflightSummary(passed=failed == 0, failed=failed, warned=warned)
