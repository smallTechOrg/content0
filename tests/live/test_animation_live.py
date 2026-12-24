"""Prompt to animation with the real LLM and the real browser on the imported demo brand (P3-B).

Run with ``uv run pytest -q -m live``. Fails (does not skip) when ``CONTENT0_LLM_*`` are missing. The video and
its poster are copied to ``data/live-animation/`` for a person to look at.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from content0.config import Settings
from tests.fixtures.smalltech import demo

pytestmark = [pytest.mark.live, pytest.mark.browser, pytest.mark.timeout(1800)]

IDEA = ("68% of enterprises moved at least one AI pilot into production in 2026, up from 41% in 2025. Show the "
        "number building up from 41% to 68% as a row of pilots that light up one by one.")
OUT = Path(__file__).resolve().parents[2] / "data" / "live-animation"


def test_a_real_prompt_becomes_a_checked_looping_animation(client: TestClient, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    imported = demo.import_brand(client, "Live animation")
    detail, job = demo.produce(client, {"brand_id": imported.brand_id, "topic": IDEA, "channels": ["linkedin", "x"],
                                        "format": "animation",
                                        "direction": {"notes": "Calm and precise. Lead with the number."}})
    assert job["status"] == "succeeded", job.get("error")
    assert detail["format"] == "video" and detail["status"] == "draft"
    for caption in detail["captions"]:
        assert caption["text"].strip() and caption["chars"] <= caption["limit"], caption
    asset = detail["assets"][0]
    assert asset["kind"] == "animation"
    spec = asset["spec"]
    assert 1 <= spec["attempts"] <= 3                     # at most two repairs
    # it passed the brand checks, possibly after self-repair; a flagged result says what is still wrong
    assert asset["status"] == "ready", (spec["attempts"], spec["issues"])
    sizes = {(rendition["width"], rendition["height"]) for rendition in asset["renditions"]}
    assert sizes == {(1080, 1350), (1600, 900)}
    OUT.mkdir(parents=True, exist_ok=True)
    for rendition in asset["renditions"]:
        assert rendition["slides"][0]["preflight"]["passed"], rendition["slides"][0]["preflight"]
        video = rendition["video"]
        assert video and video["duration_ms"] >= 6000
        response = client.get(video["mp4"]["url"])
        assert response.status_code == 200 and len(response.content) > 10_000
        (OUT / f"{rendition['size_key']}.mp4").write_bytes(response.content)
        (OUT / f"{rendition['size_key']}-poster.png").write_bytes(client.get(video["poster"]["url"]).content)
