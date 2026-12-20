"""The real LLM reads the guidelines document through the normal path: create a brand, add the document as
its only source, run the ``brand_extract`` job, read the proposal.

Run with ``uv run pytest -q -m live tests/integration/extraction``. Fails (does not skip) when ``CONTENT0_LLM_*``
are missing. With ``RECORD_BRAND_REPLIES=1`` a passing run rewrites the recorded replies under
``tests/fixtures/extraction/`` that the fake-LLM tests and the demo replay.
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.brands.provenance import quote_in_source
from content0.config import Settings
from content0.contracts.design_system import VISUAL_TYPES, DesignSystem
from content0.deps import get_deps
from content0.design.validate import has_errors, validate_design_system
from content0.fonts.catalog import bundled_families
from content0.llm.client import CallContext, LLMReply
from tests.fakes.replies_brand import GUIDELINES, RECORDED, expected_hexes, expected_sizes

pytestmark = [pytest.mark.live, pytest.mark.timeout(1200)]


class Recorder:
    """Passes every call to the real client and keeps the reply texts by step."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.replies: dict[str, list[str]] = {}

    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply:
        reply = await self.inner.chat(messages, ctx=ctx, temperature=temperature, max_tokens=max_tokens, fast=fast)
        self.replies.setdefault(ctx.purpose, []).append(reply.text)
        return reply


def test_the_guidelines_document_becomes_a_valid_design_system(client: TestClient, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    recorder = Recorder(get_deps().llm)
    get_deps().llm = recorder
    text = GUIDELINES.read_text(encoding="utf-8")

    brand = client.post("/api/brands", json={"name": "Guidelines Live"}).json()["data"]["id"]
    uploaded = client.post(f"/api/brands/{brand}/sources/upload",
                           files={"file": ("brand-guidelines.md", text.encode("utf-8"), "text/markdown")})
    assert uploaded.status_code == 201 and uploaded.json()["data"]["status"] == "ready"
    source_id = uploaded.json()["data"]["id"]

    started = client.post(f"/api/brands/{brand}/extract", json={})
    assert started.status_code == 202, started.text
    job = client.get(f"/api/jobs/{started.json()['data']['job_id']}").json()["data"]
    assert job["status"] == "succeeded", job.get("error")
    assert [step["key"] for step in job["steps"]] == ["gather", "profile", "tokens", "rules", "validate"]
    assert all(step["status"] == "done" for step in job["steps"]), job["steps"]
    assert 3 <= job["usage"]["llm_calls"] <= 7

    proposal = client.get(f"/api/brands/{brand}/proposals/{job['result']['proposal_id']}").json()["data"]
    assert proposal["status"] == "ready" and proposal["skipped_sources"] == [] and proposal["changes"] == []
    design = DesignSystem.model_validate(proposal["design_system"])

    # every hex value the document lists, each "From source" with a quote that occurs in the document
    by_hex = {entry.hex.upper(): index for index, entry in enumerate(design.palette)}
    assert set(by_hex) == expected_hexes(), sorted(set(by_hex) ^ expected_hexes())
    for value, index in by_hex.items():
        entry = proposal["provenance"][f"/design_system/palette/{index}"]
        assert entry["status"] == "source" and entry["source_id"] == source_id, (value, entry)
        assert quote_in_source(entry["quote"], text)

    # exactly one font family, resolved to the bundled family of that name
    assert len(design.fonts.families) == 1 and design.fonts.on_missing == "fail"
    family = design.fonts.families[0]
    assert family in bundled_families() and family in text
    assert proposal["font_resolution"] == [{"family": family, "status": "bundled"}]
    assert {role.family for role in design.text_roles.values()} == {family}
    weights = {name: design.text_roles[name].weight for name in ("headline", "label", "body")}  # type: ignore[index]
    assert weights == {"headline": 800, "label": 600, "body": 400}
    assert design.text_roles["label"].case == "upper"  # type: ignore[index]
    assert design.text_roles["headline"].tracking_em == pytest.approx(-0.03)  # type: ignore[index]

    assert design.margins.safe_px == 48
    sizes = {(size.channel, size.width, size.height, size.flow) for size in design.sizes}
    assert sizes == expected_sizes() and len(design.sizes) == 6
    default = design.size(design.default_size)
    assert default is not None and (default.channel, default.width, default.height) == ("linkedin", 1080, 1350)
    assert default.default_for_channel

    assert {visual.type for visual in design.visuals.allowed} == set(VISUAL_TYPES)
    assert len(design.visuals.allowed) == 6
    assert design.copy_rules.max_words == 35 and design.copy_rules.forbid_question_marks is True
    footer = design.region("footer")
    assert footer is not None and (footer.template or "").startswith("Source:")
    assert {"dark", "light"} <= {mode.logo_ground for mode in design.modes.values()}

    issues = validate_design_system(design, fonts=[], bundled_families=bundled_families())
    assert not has_errors(issues), [issue.message for issue in issues if issue.severity == "error"]
    assert not [issue for issue in proposal["issues"] if issue["severity"] == "error"], proposal["issues"]
    assert proposal["profile"]["summary"] and proposal["profile"]["voice"]["traits"]

    if os.environ.get("RECORD_BRAND_REPLIES") == "1":
        RECORDED.parent.mkdir(parents=True, exist_ok=True)
        RECORDED.write_text(json.dumps({"source_id": source_id, "replies": recorder.replies}, indent=2,
                                       ensure_ascii=False) + "\n", encoding="utf-8")
