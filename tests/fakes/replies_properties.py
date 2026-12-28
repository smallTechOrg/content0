"""Scripted replies of the repurposing and gap steps for the fake LLM (``atomise``, ``gaps``).

The replies are computed from the recorded call, so they carry the window and gap ids the prompt listed:

    fake_llm.replies["atomise"] = atomise_reply(ARTICLE_CANDIDATES)
    fake_llm.replies["gaps"] = gaps_reply()
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tests.fakes.fake_llm import FakeCall

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "properties"
_WINDOW = re.compile(r"^### WINDOW (w\d+)$", re.M)
_GAP = re.compile(r'^(G\d+): pillar "([^"]+)" on (.+?) as (\w+):', re.M)

FIVE_STEPS = ["Make every change small", "Automate the checks", "Replace the sign-off meeting with a checklist",
              "Release every working day", "Show the cycle time to everyone"]

# Candidates for tests/fixtures/properties/article.md: three whose passage is in the article, one carousel of
# five steps, one whose passage is invented, one whose slides add a number the article never states.
ARTICLE_CANDIDATES: list[dict[str, Any]] = [
    {"point": "Most of our release cycle was waiting, not working: 86 percent of it.",
     "passage": "When we added it up, 86 percent of the cycle was queue time.", "format": "image",
     "slide_points": []},
    {"point": "Five habits took our releases from 14 days to 3.",
     "passage": ("We made changes small, we automated the checks, we replaced the sign-off meeting with a "
                 "checklist, we released every working day, and we made the cycle time visible to everyone."),
     "format": "carousel", "slide_points": FIVE_STEPS},
    {"point": "Small releases cut the time to find a production problem from 5 hours to 40 minutes.",
     "passage": ("Our time to find the cause of a production problem fell from an average of 5 hours to 40 "
                 "minutes, mostly because the search space is so much smaller."),
     "format": "image", "slide_points": []},
    {"point": "Customer-found defects fell by 38 percent once problems were caught early.",
     "passage": ("Beyond the shorter cycle, defects found by customers fell by 38 percent over the following "
                 "year, because problems were caught while the change was still fresh in the author's mind."),
     "format": "image", "slide_points": []},
    {"point": "Our new tooling made releases ten times faster.",
     "passage": "Releases got ten times faster thanks to the new tooling we bought.", "format": "image",
     "slide_points": []},
    {"point": "Five habits that make releases 99 percent calmer.",
     "passage": ("We changed five habits, one at a time, and we measured each one before we moved to the "
                 "next."), "format": "carousel",
     "slide_points": ["Small changes", "Automated checks in 11 minutes", "A checklist", "Daily releases",
                      "99 percent fewer surprises"]},
]


def article_text() -> str:
    return (FIXTURES / "article.md").read_text(encoding="utf-8")


def window_ids(call: FakeCall) -> list[str]:
    return _WINDOW.findall(call.user)


def atomise_reply(candidates: list[dict[str, Any]] | None = None) -> Callable[[FakeCall], dict]:
    """Every candidate is attributed to the first window the prompt lists."""
    chosen = ARTICLE_CANDIDATES if candidates is None else candidates

    def reply(call: FakeCall) -> dict:
        ids = window_ids(call)
        return {"candidates": [{**candidate, "window": ids[0] if ids else "w1"} for candidate in chosen]}

    return reply


def gaps_of(call: FakeCall) -> list[tuple[str, str, str, str]]:
    """(gap id, pillar, channel label, format) of every gap the prompt lists."""
    return _GAP.findall(call.user)


def gaps_reply(skip: tuple[str, ...] = ()) -> Callable[[FakeCall], dict]:
    def reply(call: FakeCall) -> dict:
        return {"ideas": [{"gap": gap_id, "text": f"Show how the {pillar} pillar works in practice",
                           "reason": f"Nothing on {pillar} for {channel} as {kind} lately."}
                          for gap_id, pillar, channel, kind in gaps_of(call) if gap_id not in skip]}

    return reply
