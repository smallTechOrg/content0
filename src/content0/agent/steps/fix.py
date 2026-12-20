"""The design-fix call: a spec plus numbered violations goes back to the designer once (``design_fix.md``).

Used twice: before rendering (schema errors and ``check_spec`` violations) and after preflight (the
failures a change of copy can fix, with their measurements).
"""

from __future__ import annotations

from typing import Any

from content0.agent import blocks
from content0.agent.state import PostState, Run
from content0.contracts.preflight import PreflightReport, SpecViolation
from content0.contracts.render import RenderedStill
from content0.preflight.common import region_of
from content0.preflight.runner import fixable_failures

MAX_VIOLATIONS = 16


class _FixReply(blocks.Reply):
    spec: dict[str, Any]
    note: str = ""


def _where(kind: str, index: int) -> str:
    if kind == "carousel":
        return f"Slide {index + 1}: "
    if kind == "video":
        return f"Scene {index + 1}: "
    return ""


def violation_lines(kind: str, violations: list[SpecViolation]) -> list[str]:
    return [f"{_where(kind, violation.slide_index)}{violation.message}" for violation in violations]


def _measurements(post: PostState, still: RenderedStill) -> list[str]:
    """What exactly does not fit, with a target the designer can act on."""
    found = []
    max_lines, _ = blocks.headline_budget(post.bundle.design)
    for layer in still.dom.texts:
        text = " ".join(layer.text.split())
        part = region_of(layer.part) or layer.part
        if part == "headline" and layer.lines > max_lines:
            target = max(12, int(len(text) * max_lines / layer.lines * 0.85))
            found.append(f"the headline is {layer.lines} lines at the minimum size, limit {max_lines}: it has "
                         f"{len(text)} characters, cut it to at most {target}")
        elif layer.overflow:
            target = max(8, int(len(text) * 0.65))
            found.append(f"the text \"{blocks.clip(text, 60)}\" ({layer.part}) has {len(text)} characters and does "
                         f"not fit at the minimum size: cut it to at most {target}")
    return found


def preflight_violations(post: PostState, kind: str, per_size: dict[str, tuple[list[PreflightReport],
                                                                                 list[RenderedStill]]]) -> list[str]:
    """The copy-fixable failures of every size, as numbered-list lines, without repeats."""
    lines: list[str] = []
    for size_key, (reports, stills) in per_size.items():
        size = post.bundle.design.size(size_key)
        at = f" (at {size.width}x{size.height})" if size is not None else ""
        for index, report in enumerate(reports):
            failures = fixable_failures(report)
            if not failures:
                continue
            for failure in failures:
                lines.append(f"{_where(kind, index)}{failure.label}: {failure.message}{at}")
            if index < len(stills):
                lines.extend(f"{_where(kind, index)}Measured{at}: {line}"
                             for line in _measurements(post, stills[index]))
    return list(dict.fromkeys(lines))[:MAX_VIOLATIONS]


async def design_fix(run: Run, post: PostState, kind: str, current: str, violations: list[str]) -> tuple[dict, str]:
    """One call. Returns (the corrected spec as the model wrote it, its note). Raises ``LLMError``."""
    numbered = "\n".join(f"{number}. {line}" for number, line in enumerate(violations[:MAX_VIOLATIONS], start=1))
    reply: _FixReply = await blocks.ask(run, post.bundle, "design_fix", {
        "facts": blocks.facts_block(post.facts),
        "visuals": blocks.visuals_block(post.bundle),
        "rules": blocks.design_rules(post),
        "copy": blocks.captions_copy(post),
        "kind": kind,
        "spec": current,
        "violations": numbered,
        "shape": blocks.spec_shape(kind),
    }, schema=_FixReply, temperature=0.3)
    return reply.spec, reply.note.strip()
