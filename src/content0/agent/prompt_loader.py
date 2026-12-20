"""``load(name)``: prompt files under ``content0/prompts/``.

Placeholders are ``{name}`` filled with ``str.format_map``; literal braces are doubled. The first line of
every prompt file is its step tag, e.g. ``<step:plan>``: it is sent to the model and is what the fake LLM
matches on.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_NAME = re.compile(r"^[a-z0-9_]+(?:/[a-z0-9_]+)*$")


@lru_cache(maxsize=128)
def load(name: str) -> str:
    """The text of ``prompts/<name>.md`` (e.g. ``production/plan``)."""
    if not _NAME.match(name):
        raise ValueError(f"Not a prompt name: {name!r}")
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **values: object) -> str:
    """The prompt with its placeholders filled. The values are inserted as they are (never parsed)."""
    return load(name).format_map(values).strip()


def step_of(name: str) -> str:
    """The step tag of a prompt file (its first line)."""
    first = load(name).split("\n", 1)[0]
    found = re.match(r"<step:([a-z0-9_]+)>", first.strip())
    if not found:
        raise ValueError(f"The prompt {name!r} does not start with its step tag.")
    return found.group(1)


@lru_cache(maxsize=1)
def quick_instructions() -> dict[str, str]:
    """``prompts/production/quick_instructions.md``: one ``key: sentence`` per line."""
    found: dict[str, str] = {}
    for line in load("production/quick_instructions").splitlines()[1:]:
        key, separator, sentence = line.partition(":")
        if separator and key.strip() and sentence.strip():
            found[key.strip()] = sentence.strip()
    return found
