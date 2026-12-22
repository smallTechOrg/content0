"""Job kinds, steps and the job view polled by the web app."""

from __future__ import annotations

from typing import Any, Literal

from content0.contracts.base import ApiModel, ErrorInfo, UtcDateTime

JobKind = Literal[
    "brand_extract", "produce_post", "refine_post", "render_post",
    # Phase 2
    "weekly_batch", "gap_ideas", "repurpose_item", "property_refresh", "learn_notes",
    # Phase 3
    "produce_animation",
]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
TERMINAL_JOB_STATUSES: tuple[str, ...] = ("succeeded", "failed", "cancelled")
StepStatus = Literal["pending", "running", "done", "skipped", "error"]


class StepDef(ApiModel):
    key: str
    label: str
    hint: str = ""


class StepState(StepDef):
    status: StepStatus = "pending"
    detail: str = ""
    seconds: float | None = None


class UsageView(ApiModel):
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class JobSubject(ApiModel):
    type: Literal["brand", "post", "weekly_batch", "property", "property_item"]
    id: str


class JobView(ApiModel):
    id: str
    kind: str
    status: JobStatus
    steps: list[StepState]
    error: ErrorInfo | None = None
    result: dict[str, Any] | None = None
    usage: UsageView
    subject: JobSubject | None = None
    created_at: UtcDateTime
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
