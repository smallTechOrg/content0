"""``FakeLLM``: an ``LLMClient`` that answers by step tag and records every call.

Every prompt file starts with its step tag (``<step:plan>``); the fake finds the tag in the first user
message (else the system message) and answers from ``replies[step]``:

    fake_llm.replies["plan"] = {"posts": [...]}                 # a JSON value (dict or list)
    fake_llm.replies["draft"] = "raw text"                      # sent as is
    fake_llm.replies["review"] = lambda call: {...}             # computed from the recorded call
    fake_llm.replies["design_image"] = [first, second]          # one per call, the last one repeats
    fake_llm.replies["motion"] = LLMUnavailable("down")         # an exception instance is raised

Switches ported from the old suite:
    bad_json_once   the next reply (any step) is prose instead of JSON, once
    truncate_multi  a call of a step in ``multi_steps`` that holds more than one item is cut off with
                    finish_reason "length" (what an oversized batch does); single-item calls answer normally
    review_broken   every ``review`` call answers with prose (the editor never returns JSON)

A step with no reply answers ``{}``. ``calls`` keeps every call; ``prompts(step)`` gives the user prompts.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from content0.llm.client import CallContext, LLMReply

STEP_TAG = re.compile(r"<step:([a-z0-9_]+)>")
_ITEM_LINE = re.compile(r"^(?:###\s|\d+\.\s|- id:)", re.M)


@dataclass
class FakeCall:
    step: str
    messages: list[dict]
    ctx: CallContext
    temperature: float
    max_tokens: int | None
    fast: bool
    repair: bool                      # a repair turn (the conversation already holds an assistant reply)
    reply: str = ""

    @property
    def system(self) -> str:
        return "\n".join(str(m.get("content", "")) for m in self.messages if m.get("role") == "system")

    @property
    def user(self) -> str:
        """The original task prompt (repair turns are appended after it)."""
        for message in self.messages:
            if message.get("role") == "user":
                return str(message.get("content", ""))
        return ""

    @property
    def last_user(self) -> str:
        for message in reversed(self.messages):
            if message.get("role") == "user":
                return str(message.get("content", ""))
        return ""

    @property
    def text(self) -> str:
        """Everything the model was shown, in one string."""
        return "\n".join(str(m.get("content", "")) for m in self.messages)


@dataclass
class FakeLLM:
    replies: dict[str, Any] = field(default_factory=dict)
    default_reply: Any = field(default_factory=dict)
    bad_json_once: bool = False
    truncate_multi: bool = False
    review_broken: bool = False
    multi_steps: set[str] = field(default_factory=lambda: {"draft", "review"})
    count_items: Callable[[str], int] = lambda prompt: len(_ITEM_LINE.findall(prompt))
    model: str = "fake-model"
    prompt_tokens: int = 100
    completion_tokens: int = 50
    calls: list[FakeCall] = field(default_factory=list)
    _served: dict[str, int] = field(default_factory=dict)

    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply:
        step = self.step_of(messages) or ctx.purpose
        call = FakeCall(step=step, messages=[dict(m) for m in messages], ctx=ctx, temperature=temperature,
                        max_tokens=max_tokens, fast=fast,
                        repair=any(m.get("role") == "assistant" for m in messages))
        self.calls.append(call)

        if self.bad_json_once:
            self.bad_json_once = False
            return self._reply(call, "Sure! Here is what you asked for.")
        if self.review_broken and step == "review":
            return self._reply(call, "I think these are great overall!")
        if self.truncate_multi and step in self.multi_steps and self.count_items(call.user) > 1:
            return self._reply(call, '{"items": [{"index": 0, "text": "cut off mid-', finish_reason="length")

        scripted = self.replies.get(step, self.default_reply)
        if isinstance(scripted, list) and scripted and step in self.replies:
            index = min(self._served.get(step, 0), len(scripted) - 1)
            self._served[step] = self._served.get(step, 0) + 1
            scripted = scripted[index]
        if callable(scripted):
            scripted = scripted(call)
        if isinstance(scripted, BaseException):
            raise scripted
        text = scripted if isinstance(scripted, str) else json.dumps(scripted)
        return self._reply(call, text)

    # --- helpers for assertions -------------------------------------------------------------------

    @staticmethod
    def step_of(messages: list[dict]) -> str | None:
        """The step tag of a conversation: the first user message wins, then the system message."""
        ordered = [m for m in messages if m.get("role") == "user"][:1] + [
            m for m in messages if m.get("role") == "system"]
        for message in ordered:
            found = STEP_TAG.search(str(message.get("content", "")))
            if found:
                return found.group(1)
        return None

    def calls_for(self, step: str) -> list[FakeCall]:
        return [call for call in self.calls if call.step == step]

    def prompts(self, step: str | None = None) -> list[str]:
        return [call.user for call in self.calls if step is None or call.step == step]

    def all_text(self) -> str:
        """Every prompt of every call: assert on this that another tenant's text never reached a prompt."""
        return "\n".join(call.text for call in self.calls)

    def _reply(self, call: FakeCall, text: str, finish_reason: str = "stop") -> LLMReply:
        call.reply = text
        return LLMReply(text=text, finish_reason=finish_reason, model=self.model,
                        prompt_tokens=self.prompt_tokens, completion_tokens=self.completion_tokens,
                        latency_ms=1)
