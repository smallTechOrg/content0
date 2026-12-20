"""``run_preflight``: pure and deterministic (no LLM, no network, no browser). (Slice P1-D fills this in.)"""

from __future__ import annotations

from content0.contracts.brand import BrandBundle
from content0.contracts.preflight import PreflightContext, PreflightReport, RuleResult
from content0.contracts.render import RenderedStill
from content0.contracts.specs import SlideSpec

_OWNER = "P1-D: preflight/runner.py"


def run_preflight(bundle: BrandBundle, spec: SlideSpec, still: RenderedStill,
                  context: PreflightContext) -> PreflightReport:
    """Exactly one result per enabled rule; a rule that cannot be evaluated is ``skipped`` with the reason."""
    raise NotImplementedError(_OWNER)


def fixable_failures(report: PreflightReport) -> list[RuleResult]:
    """The failures a copy change can fix (max_words, question_marks, text_fits, headline, numbers_match,
    text_case)."""
    raise NotImplementedError(_OWNER)
