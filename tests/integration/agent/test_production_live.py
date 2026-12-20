"""The real LLM and the real renderer produce one image post for the sample brand, through the normal path:
``POST /api/posts`` runs the ``produce_post`` job; the detail shows what was persisted.

Run with ``uv run pytest -q -m live tests/integration/agent``. Fails (does not skip) when ``CONTENT0_LLM_*``
are missing.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from content0.channels import CHANNELS
from content0.config import Settings
from content0.deps import get_deps
from content0.tenancy.context import TenantContext
from tests.integration.agent.conftest import KNOWLEDGE, TOPIC, add_knowledge, make_real_brand

pytestmark = [pytest.mark.live, pytest.mark.browser, pytest.mark.timeout(1200)]

CHANNEL_KEYS = ["linkedin", "x"]


def test_an_image_post_is_produced_by_the_real_model_and_checked_by_the_real_preflight(
        client: TestClient, ctx: TenantContext, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    brand_id = make_real_brand(ctx, get_deps())
    add_knowledge(ctx, brand_id)

    created = client.post("/api/posts", json={
        "brand_id": brand_id, "topic": TOPIC, "channels": CHANNEL_KEYS, "format": "image",
        "direction": {"angle": "Lead with the number, then say what the teams changed."}})
    assert created.status_code == 202, created.text
    job = client.get(f"/api/jobs/{created.json()['data']['job_id']}").json()["data"]
    assert job["status"] == "succeeded", job.get("error")
    assert job["result"]["failed"] == []
    assert {step["key"]: step["status"] for step in job["steps"]} == {
        key: "done" for key in ("context", "plan", "draft", "review", "design", "render", "preflight", "save")}
    assert job["usage"]["llm_calls"] >= 4 and job["usage"]["completion_tokens"] > 0

    detail = client.get(f"/api/posts/{created.json()['data']['post_id']}").json()["data"]
    assert detail["format"] == "image" and detail["revision"] == 1 and detail["job"] is None
    assert detail["plan"]["key_message"].strip()
    assert "42%" in detail["plan"]["facts"][0]["text"]

    # one caption per channel, inside the channel's limit, reviewed, with no fact id leaking into the text
    assert [caption["channel"] for caption in detail["captions"]] == CHANNEL_KEYS
    for caption in detail["captions"]:
        limit = CHANNELS[caption["channel"]].caption_limit
        assert caption["text"].strip(), caption
        assert caption["limit"] == limit and caption["chars"] == len(caption["text"]) <= limit, caption
        assert caption["score"] is not None and 1 <= caption["score"] <= 10
        assert "[K1]" not in caption["text"]

    # the design exists at every size and each slide carries the full preflight report
    assert detail["assets"], detail
    for asset in detail["assets"]:
        assert asset["kind"] == "image" and asset["status"] in ("ready", "flagged"), asset.get("error")
        assert asset["spec"]["headline"].strip()
        assert {rendition["size_key"] for rendition in asset["renditions"]} == {"linkedin_portrait", "x_landscape"}
        failed = []
        for rendition in asset["renditions"]:
            report = rendition["slides"][0]["preflight"]
            rules = {result["rule"] for result in report["results"]}
            assert {"canvas_size", "fonts", "logo", "numbers_match", "text_fits"} <= rules
            assert report["passed"] == (not [r for r in report["results"] if r["status"] == "fail"])
            failed += [f"{rendition['size_key']} {result['rule']}: {result['message']}"
                       for result in report["results"] if result["status"] == "fail"]
        # every rule passes, or the asset says so itself: nothing fails silently
        assert (asset["status"] == "ready") == (not failed), (asset["status"], failed, asset["design_note"])
    # the visual a person sees first passes every check of the brand
    first = detail["assets"][0]
    assert first["status"] == "ready", [
        (result["rule"], result["message"]) for rendition in first["renditions"]
        for result in rendition["slides"][0]["preflight"]["results"] if result["status"] != "pass"]
    # numbers on the image come from the knowledge, the topic or the captions
    sources = " ".join([KNOWLEDGE, TOPIC, *(caption["text"] for caption in detail["captions"])])
    for digits in [token for token in first["spec"]["headline"].split() if any(ch.isdigit() for ch in token)]:
        assert digits.strip(".,:;!()") in sources
