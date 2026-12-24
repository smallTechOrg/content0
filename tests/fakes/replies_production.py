"""Scripted replies of the production steps for the fake LLM.

Each helper returns a callable of the recorded call, so the reply carries the ids the prompt asked for
(``### POST p1``, ``### CAPTION c1 for LinkedIn company page``). ``install(fake_llm)`` scripts the whole
happy path; override single steps afterwards:

    install(fake_llm)
    fake_llm.replies["design_image"] = design_image_reply([slide(headline="Too long ...")])
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from tests.fakes.fake_llm import FakeCall, FakeLLM

_POST = re.compile(r"^### POST (\w+)", re.M)
_CAPTION = re.compile(r"^### CAPTION (\w+) for ([^(:\n]+?)(?: \(|:)", re.M)
_SCENE = re.compile(r"^Scene (\d+) ", re.M)
_PART = re.compile(r"^  - ([a-z_]+): ", re.M)

CAPTION_TEXT = {
    "LinkedIn company page": "Fewer meetings, more shipping. 42% of teams ship faster once they cut the weekly "
                             "status call. Here is what they changed. #Focus",
    "X": "42% of teams ship faster with fewer meetings. Cut the status call. #Focus",
    "Instagram": "Fewer meetings. More shipping. 42% of teams got faster. #Focus #DeepWork",
}


def post_ids(call: FakeCall) -> list[str]:
    return _POST.findall(call.user)


def caption_ids(call: FakeCall) -> list[tuple[str, str]]:
    """(id, channel label) of every caption the prompt lists."""
    return [(item_id, label.strip()) for item_id, label in _CAPTION.findall(call.user)]


def plan_reply(**fields: Any) -> Callable[[FakeCall], dict]:
    base = {"title": "Fewer meetings", "key_message": "Teams ship faster with fewer meetings.",
            "angle": "Proof first", "audience_insight": "Leads want their week back.", "format": "image",
            "format_reason": "One number carries it.", "facts_to_use": ["K1"],
            "attribution": {"source": None, "basis": None}, "series_label": "Field notes", "assumptions": [],
            "gaps": [], "direction_conflicts": []}
    return lambda call: {"posts": [{**base, **fields, "id": item_id} for item_id in post_ids(call)]}


def draft_reply(texts: dict[str, str] | None = None) -> Callable[[FakeCall], dict]:
    chosen = {**CAPTION_TEXT, **(texts or {})}
    return lambda call: {"captions": [{"id": item_id, "text": chosen[label], "why": "It leads with proof."}
                                      for item_id, label in caption_ids(call)]}


def review_reply(revised: dict[str, str] | None = None, *, claims: list[str] | None = None,
                 draft_score: int = 6, final_score: int = 9) -> Callable[[FakeCall], dict]:
    def reply(call: FakeCall) -> dict:
        return {"captions": [{"id": item_id, "draft_score": draft_score, "unsupported_claims": claims or [],
                              "revised": (revised or {}).get(label), "final_score": final_score,
                              "final_unsupported_claims": claims or [], "notes": "Tightened the opening."}
                             for item_id, label in caption_ids(call)]}
    return reply


def slide(headline: str = "Fewer meetings ship faster", *, value: str = "42%", highlight: list[str] | None = None,
          visual: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {"series_label": "", "headline": headline, "highlight": highlight if highlight is not None else [],
            "visual": visual or {"type": "hero_number", "value": value, "caption": "of teams ship faster"},
            "footer": {"source": None, "basis": None}, **extra}


def quote_slide(headline: str, text: str = "Protect the time to build") -> dict[str, Any]:
    return slide(headline, visual={"type": "quote", "text": text, "attribution": None})


def design_image_reply(options: list[dict[str, Any]] | None = None) -> Callable[[FakeCall], dict]:
    chosen = options or [slide(), quote_slide("Meetings cost more than time")]
    return lambda call: {"posts": [{"id": item_id, "options": [
        {"spec": option, "note": "Hero number: one figure carries it.\nCut the second sentence."}
        for option in chosen]} for item_id in post_ids(call)]}


def carousel_reply(count: int = 4) -> dict[str, Any]:
    slides = [slide("Fewer meetings ship faster")]
    words = ("Cut the status call", "Write updates down", "Protect two mornings", "Review work, not people",
             "Ask who needs to be there", "End on a decision", "Keep the demo", "Measure what ships")
    slides += [quote_slide(words[(number - 2) % len(words)]) for number in range(2, count)]
    slides.append(quote_slide("Start with one call less"))
    return {"slides": slides[:count], "note": "Cover, points, close.\nNothing was left out."}


def video_reply(count: int = 2) -> dict[str, Any]:
    scenes = [{"slide": slide("Fewer meetings ship faster"), "hold_ms": 1500}]
    scenes += [{"slide": quote_slide("Start with one call less"), "hold_ms": 1500} for _ in range(count - 1)]
    return {"scenes": scenes, "note": "Number, then the takeaway.\nNothing was left out."}


def motion_css(call: FakeCall) -> str:
    """Valid motion for the scenes and parts the prompt's outline lists: every part fades and rises."""
    outline = call.user.split("SCENES", 1)[1].split("What you may write", 1)[0].split("CURRENT CSS", 1)[0]
    rules = ["@keyframes rise{from{opacity:0;transform:translateY(24px)}to{opacity:1;transform:none}}"]
    blocks = re.split(r"(?m)^(?=Scene \d+ )", outline)
    for block in blocks:
        scene = _SCENE.search(block)
        if not scene:
            continue
        for offset, part in enumerate(dict.fromkeys(_PART.findall(block))):
            rules.append(f'[data-scene="{scene.group(1)}"] [data-part="{part}"]'
                         f"{{animation:rise 400ms ease-out calc(var(--t0) + {60 * offset}ms) 1 both}}")
    return "\n".join(rules)


def motion_reply(call: FakeCall) -> dict[str, str]:
    return {"css": motion_css(call), "note": "Everything rises in turn."}


def fix_reply(spec: dict[str, Any], note: str = "Shortened the headline.") -> dict[str, Any]:
    return {"spec": spec, "note": note}


def refine_caption_reply(text: str = "Shorter. 42% of teams ship faster. #Focus",
                         note: str = "Cut it to one line") -> Callable[[FakeCall], dict]:
    return lambda call: {"captions": [{"id": item_id, "text": text, "change_note": note, "score": 8}
                                      for item_id, _label in caption_ids(call)]}


def install(fake_llm: FakeLLM) -> FakeLLM:
    """The happy path of every production step."""
    fake_llm.replies.update({
        "plan": plan_reply(),
        "draft": draft_reply(),
        "review": review_reply(),
        "design_image": design_image_reply(),
        "design_carousel": carousel_reply(),
        "design_video": video_reply(),
        "design_fix": fix_reply(slide()),
        "motion": motion_reply,
        "motion_fix": motion_reply,
        "refine_caption": refine_caption_reply(),
        "refine_design": {"spec": slide("One call less each week"), "note": "New headline.\nNothing else changed."},
    })
    return fake_llm
