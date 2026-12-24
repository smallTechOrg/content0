"""Replies of the real LLM to the brand-extraction prompts, recorded over the guidelines document.

``install(fake_llm, source_id)`` scripts a ``FakeLLM`` with them, so the whole extraction can be replayed
without a gateway. The recording is rewritten by the live test
(``RECORD_BRAND_REPLIES=1 uv run pytest -q -m live tests/integration/extraction``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GUIDELINES = REPO_ROOT / "spec" / "reference" / "smalltech-brand-guidelines-v1.2.md"
RECORDED = REPO_ROOT / "tests" / "fixtures" / "extraction" / "guidelines_replies.json"
STEPS = ("brand_profile", "brand_tokens", "brand_rules")

_HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")
_SIZE = re.compile(r"(LinkedIn|Instagram|X)\b[^·.\n]*?(\d{3,4})×(\d{3,4})")


def expected_hexes() -> set[str]:
    """Every hex value the document lists."""
    return {value.upper() for value in _HEX.findall(GUIDELINES.read_text(encoding="utf-8"))}


def expected_sizes() -> set[tuple[str, int, int, str]]:
    """``(channel, width, height, flow)`` of every size the document lists: tall formats stack, wide split."""
    found = set()
    for platform, width, height in _SIZE.findall(GUIDELINES.read_text(encoding="utf-8")):
        flow = "stack" if int(height) >= int(width) else "split"
        found.add((platform.lower(), int(width), int(height), flow))
    return found


def recorded() -> dict[str, Any]:
    return json.loads(RECORDED.read_text(encoding="utf-8"))


def replies(source_id: str) -> dict[str, list[str]]:
    """The recorded reply texts by step, citing ``source_id`` instead of the id of the recorded run."""
    data = recorded()
    return {step: [text.replace(data["source_id"], source_id) for text in texts]
            for step, texts in data["replies"].items()}


def parsed(step: str, source_id: str = "src_recorded") -> dict[str, Any]:
    """The last recorded reply of a step as a JSON value (code fences removed)."""
    text = replies(source_id)[step][-1].strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return json.loads(text[text.index("{"):])


def install(fake_llm: Any, source_id: str) -> None:
    """Script the fake with the recorded run."""
    for step, texts in replies(source_id).items():
        fake_llm.replies[step] = list(texts)


# --- a small synthetic brand for the fake-LLM tests ---------------------------------------------------------

ACME_TEXT = """Acme brand notes

Acme builds delivery drones for remote clinics. The voice is dry, precise and kind.
Colours: Night #101820 is the background. Paper #F2F2F2 is for text. Flame #E4572E is the accent.
Use {family} only, and stop if it is missing. Headlines Bold. Labels SemiBold in capitals. Body Regular.
LinkedIn square posts are 1080×1080. Keep a 60 px safe margin.
At most 20 words on the image. No question marks.
The footer reads "Source: [source]".
"""


def acme_text(family: str) -> str:
    return ACME_TEXT.format(family=family)


def acme_replies(source_id: str, family: str) -> dict[str, Any]:
    """Well-formed replies for ``acme_text``: every quote occurs in it."""

    def cite(quote: str, **extra: Any) -> dict[str, Any]:
        return {"quote": quote, "source_id": source_id, **extra}

    return {
        "brand_profile": {
            "profile": {
                "name": "Acme", "tagline": None, "summary": "Acme builds delivery drones for remote clinics.",
                "language": "en", "voice": {"description": "Dry, precise and kind.", "traits": ["dry", "precise"]},
                "channels": [{"channel": "linkedin", "status": "active", "notes": ""}],
            },
            "evidence": {
                "summary": cite("Acme builds delivery drones for remote clinics."),
                "voice": cite("The voice is dry, precise and kind."),
                "language": cite("Acme brand notes", inferred=True),
                "channels": cite("This sentence is not in the notes at all."),
            },
        },
        "brand_tokens": {
            "palette": [
                {"token": "night", "name": "Night", "hex": "#101820", "usage": "background",
                 "evidence": cite("Night #101820 is the background.")},
                {"token": "paper", "name": "Paper", "hex": "#f2f2f2", "usage": "text",
                 "evidence": cite("Paper #F2F2F2 is for text.")},
                {"token": "Flame", "name": "Flame", "hex": "#E4572E", "usage": "accent",
                 "evidence": cite("Flame #E4572E is the accent."), "swatch": "ignored extra member"},
            ],
            "modes": {"dark": {"label": "Dark", "logo_ground": "dark",
                               "roles": {"ground": "night", "text": "paper", "highlight": "flame"},
                               "evidence": cite("Night #101820 is the background.")}},
            "default_mode": "dark",
            "fonts": {"families": [family.upper()], "on_missing": "fail",
                      "evidence": cite(f"Use {family} only, and stop if it is missing.")},
            "text_roles": {
                "headline": {"family": family.upper(), "weight": 700, "evidence": cite("Headlines Bold.")},
                "label": {"weight": 600, "case": "upper", "tracking_em": 0.1,
                          "evidence": cite("Labels SemiBold in capitals.", inferred=True)},
                "body": {"weight": 400, "evidence": cite("Body Regular.")},
                "footer": {"weight": 400},
            },
            "sizes": [{"key": "linkedin_square", "label": "LinkedIn square", "channel": "linkedin", "width": 1080,
                       "height": 1080, "flow": "stack", "default_for_channel": True,
                       "evidence": cite("LinkedIn square posts are 1080×1080.")}],
            "default_size": "linkedin_square",
            "margins": {"safe_px": 60, "evidence": cite("Keep a 60 px safe margin.")},
            "unmapped": [],
        },
        "brand_rules": {
            "regions": [
                {"part": "headline", "slot": "upper", "align": "left", "required": True},
                {"part": "hero_visual", "slot": "middle", "required": True},
                {"part": "footer", "slot": "bottom", "align": "center", "required": True,
                 "template": "Source: {source}", "evidence": cite('The footer reads "Source: [source]".')},
            ],
            "copy_rules": {"max_words": 20, "forbid_question_marks": True,
                           "evidence": cite("At most 20 words on the image.")},
            "preflight": [{"rule": "max_words", "severity": "fail", "evidence": cite("At most 20 words on the image.")},
                          {"rule": "question_marks", "severity": "fail", "evidence": cite("No question marks.")}],
            "unmapped": ["Drones are never shown upside down."],
        },
    }
