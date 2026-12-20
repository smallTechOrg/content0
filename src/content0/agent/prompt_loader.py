"""``load(name)``: prompt files under ``content0/prompts/``. (Slice P1-E fills this in.)

Placeholders are ``{name}`` filled with ``str.format_map``; literal braces are doubled. The first line of
every prompt file is its step tag, e.g. ``<step:plan>``: it is sent to the model and is what the fake LLM
matches on.
"""

from __future__ import annotations

from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load(name: str) -> str:
    """The text of ``prompts/<name>.md`` (e.g. ``production/plan``)."""
    raise NotImplementedError("P1-E: agent/prompt_loader.py :: load")
