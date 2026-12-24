"""Scripted replies of the planning step ``candidates`` for the fake LLM.

``candidates_reply()`` reads what the prompt shows (``### SLOT S3`` blocks, ``- I4 [...] text`` ideas,
``- P1 "title"`` property items) and answers two candidates per slot: the slot's own idea (slot S<n> takes the
n-th idea listed, so the pinned ideas listed first are proposed) and a property item or the strategy. Every
topic is distinct, so a working proposal fills every slot.

    fake_llm.replies["candidates"] = candidates_reply()
    fake_llm.replies["candidates"] = candidates_reply(silent={"S5", "S6", "S7", "S8"})   # those slots get nothing
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from tests.fakes.fake_llm import FakeCall

_SLOT = re.compile(r"^### SLOT (S\d+)\n(.*?)(?=^### SLOT |\Z)", re.M | re.S)
_IDEA = re.compile(r"^- (I\d+) (.*)$", re.M)
_ITEM = re.compile(r"^- (P\d+) \"([^\"]+)\"", re.M)
_PILLAR_TAG = re.compile(r"\[pillar: ([^\]]+)\]")
_FORMAT = re.compile(r"^Format: fixed: (\w+)", re.M)
_SLOT_PILLAR = re.compile(r"^Pillar: (.+)$", re.M)
_STRATEGY_PILLAR = re.compile(r"^- ([A-Z][\w ]+?)(?: \(\d+%\))?:", re.M)
# one distinct subject per slot number, so no two strategy topics are "one topic" (rank.same_topic)
_SUBJECTS = ("onboarding", "pricing", "support", "hiring", "security", "roadmap", "design", "analytics",
             "integrations", "mobile", "reporting", "migrations", "templates", "permissions", "exports", "search")


def slot_keys(call: FakeCall) -> list[str]:
    return [key for key, _ in _SLOT.findall(call.user)]


def ideas_shown(call: FakeCall) -> list[tuple[str, str]]:
    """(key, line) of every idea in the prompt."""
    section = call.user.split("\nIDEAS", 1)[-1].split("\nPROPERTY ITEMS", 1)[0]
    return _IDEA.findall(section)


def candidates_reply(*, silent: set[str] | None = None, pillar: str | None = None) -> Callable[[FakeCall], dict]:
    silent = silent or set()

    def reply(call: FakeCall) -> dict[str, Any]:
        ideas = ideas_shown(call)
        items = _ITEM.findall(call.user)
        block = call.user.split("Pillars:\n", 1)[-1].split("\nOfferings", 1)[0].split("\nCOVERAGE GAPS", 1)[0]
        strategy = _STRATEGY_PILLAR.findall(block)
        slots = []
        for key, body in _SLOT.findall(call.user):
            if key in silent:
                continue
            number = int(key[1:])
            fixed = _FORMAT.search(body)
            fmt = fixed.group(1) if fixed else ("carousel" if number % 3 == 0 else "image")
            slot_pillar = _SLOT_PILLAR.search(body)
            chosen: list[dict[str, Any]] = []
            if ideas:
                idea_key, line = ideas[(number - 1) % len(ideas)]
                tag = _PILLAR_TAG.search(line)
                text = re.sub(r"\[[^\]]*\]\s*", "", line).split(" (why:")[0].strip()
                chosen.append({"topic": f"{text} (slot {key})", "pillar": pillar or (tag.group(1) if tag else None),
                               "why_now": "It is in the backlog and fits this slot.",
                               "source": {"kind": "idea", "ref": idea_key, "title": text[:60]}, "format": fmt})
            if items and number <= len(items):
                item_key, title = items[number - 1]
                chosen.append({"topic": f"Retell the article {title} for this audience", "pillar": pillar or
                               (strategy[0] if strategy else None), "why_now": "The article is new.",
                               "source": {"kind": "property_item", "ref": item_key, "title": title}, "format": fmt})
            else:
                fallback = pillar or (slot_pillar.group(1).strip() if slot_pillar else
                                      (strategy[number % len(strategy)] if strategy else None))
                subject = _SUBJECTS[(number - 1) % len(_SUBJECTS)]
                chosen.append({"topic": f"What our {fallback or 'brand'} work on {subject} taught us this month",
                               "pillar": fallback, "why_now": "It serves a pillar that is behind.",
                               "source": {"kind": "strategy", "ref": None, "title": f"Pillar {fallback}"},
                               "format": fmt})
            slots.append({"slot": key, "candidates": chosen})
        return {"slots": slots}

    return reply
