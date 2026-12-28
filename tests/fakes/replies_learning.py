"""Scripted replies of ``learn.md`` (step ``learn``) for the fake LLM.

The prompt lists each pair as ``### PAIR p1: ...`` and the kept notes as ``N1: "..."``. The helpers answer with
the refs the call actually holds, so a reply stays valid whatever the batching:

    fake_llm.replies["learn"] = learn_reply(["Headlines are cut to one clause"])        # every pair of the call
    fake_llm.replies["learn"] = learn_reply([("Softer calls to action", 2)])            # the first 2 pairs
    fake_llm.replies["learn"] = learn_reply([note("Shorter captions", same_as="N1")])
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from tests.fakes.fake_llm import FakeCall

_PAIR = re.compile(r"^### PAIR (p\d+):", re.M)
_KEPT = re.compile(r"^(N\d+): (.*)$", re.M)


def pair_refs(call: FakeCall) -> list[str]:
    return _PAIR.findall(call.user)


def kept_notes(call: FakeCall) -> dict[str, str]:
    """``N1`` -> the JSON-quoted text of each note the prompt says is already kept."""
    return dict(_KEPT.findall(call.user))


def note(text: str, *, posts: int | list[str] | None = None, same_as: str | None = None) -> dict[str, Any]:
    """One note of a reply: ``posts`` None = every pair of the call, an int = the first n, a list = as given."""
    return {"text": text, "posts": posts, "same_as": same_as}


def learn_reply(notes: list[str | tuple[str, int] | dict[str, Any]]) -> Callable[[FakeCall], dict]:
    def reply(call: FakeCall) -> dict:
        refs = pair_refs(call)
        out = []
        for item in notes:
            if isinstance(item, str):
                item = note(item)
            elif isinstance(item, tuple):
                item = note(item[0], posts=item[1])
            posts = item.get("posts")
            chosen = refs if posts is None else refs[:posts] if isinstance(posts, int) else posts
            out.append({"text": item["text"], "posts": chosen, "same_as": item.get("same_as")})
        return {"notes": out}
    return reply
