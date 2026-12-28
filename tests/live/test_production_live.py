"""The real LLM and the real renderer on the imported demo brand: one image for LinkedIn and X, and one
carousel, each checked by content0's preflight and by the independent oracle.

Run with ``uv run pytest -q -m live``. Fails (does not skip) when ``CONTENT0_LLM_*`` are missing.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.config import Settings
from content0.deps import get_deps
from tests.fixtures.smalltech import demo
from tests.support.oracle import Oracle

pytestmark = [pytest.mark.live, pytest.mark.browser, pytest.mark.timeout(1800)]

IMAGE_TOPIC = ("68% of enterprises moved at least one AI pilot into production in 2026, up from 41% in 2025. "
               "The teams that got there started with one workflow and measured it before and after.")
CAROUSEL_TOPIC = ("What our survey says about AI in engineering teams in 2026: 68% of enterprises moved at least one "
                  "AI pilot into production. 62% of teams use AI for code review, 41% for testing and 19% for incident "
                  "response. The teams that shipped did three things: picked one workflow, measured the baseline, "
                  "and shipped to a small group first.")
FOOTER = {"series_label": "State of AI 2026", "source": "State of AI 2026 survey", "basis": "420 enterprises"}


def _record(client: TestClient) -> demo.RecordingEngine:
    wiring = get_deps()
    engine = demo.RecordingEngine(wiring.engine)
    wiring.engine = engine  # type: ignore[assignment]
    return engine


def _checked(client: TestClient, engine: demo.RecordingEngine, oracle: Oracle, detail: dict[str, Any]) -> None:
    """The asset a person sees first passes every brand check and the oracle; any other option is either
    as clean, or says itself that it is flagged. Nothing is "ready" that the oracle would refuse."""
    assert detail["assets"], detail
    for asset in detail["assets"]:
        pictures = [picture for picture in demo.shown_pictures(client, detail) if picture.asset["id"] == asset["id"]]
        assert pictures, asset.get("error")
        failed = [f"{picture.name}: {rule}" for picture in pictures for rule in picture.failed_rules]
        refused = [f"{picture.name}: {problem}" for picture in pictures
                   for problem in oracle.problems(picture.png, engine.dom_of(picture.png))]
        if asset["selected"]:
            assert asset["status"] == "ready", (asset["status"], failed, asset["design_note"])
            assert failed == [] and refused == [], (failed, refused)
        else:
            assert asset["status"] in ("ready", "flagged")
            assert (asset["status"] == "ready") == (not failed), (asset["status"], failed)
            assert asset["status"] == "flagged" or refused == [], refused


def test_a_real_image_for_linkedin_and_x_and_a_real_carousel_pass_preflight_and_the_oracle(
        client: TestClient, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    oracle = Oracle.from_guidelines(demo.GUIDELINES)
    engine = _record(client)
    imported = demo.import_brand(client, "Live production")
    assert imported.detail["readiness"]["ready"] is True, imported.detail["readiness"]

    # --- one image, two channels -------------------------------------------------------------------------
    detail, job = demo.produce(client, {
        "brand_id": imported.brand_id, "topic": IMAGE_TOPIC, "channels": ["linkedin", "x"], "format": "image",
        "direction": {**FOOTER, "mode": "dark", "angle": "Lead with the number, then say what the teams did."}})
    assert job["status"] == "succeeded" and job["result"]["failed"] == [], job.get("error") or job["result"]
    assert job["usage"]["llm_calls"] >= 4
    assert detail["format"] == "image" and [caption["channel"] for caption in detail["captions"]] == ["linkedin", "x"]
    for caption in detail["captions"]:
        assert caption["text"].strip() and caption["chars"] <= caption["limit"], caption
    first = detail["assets"][0]
    assert first["selected"] and first["mode"] == "dark"
    assert len(detail["assets"]) == imported.design["process"]["design_options"]       # what the brand asks for
    sizes = {rendition["size_key"]: (rendition["width"], rendition["height"]) for rendition in first["renditions"]}
    assert sizes == {"linkedin_portrait": (1080, 1350), "x_landscape": (1600, 900)}
    assert first["spec"]["footer"] == {"source": FOOTER["source"], "basis": FOOTER["basis"]}
    assert "?" not in first["spec"]["headline"]
    _checked(client, engine, oracle, detail)

    # --- one carousel ------------------------------------------------------------------------------------
    detail, job = demo.produce(client, {
        "brand_id": imported.brand_id, "topic": CAROUSEL_TOPIC, "channels": ["linkedin"], "format": "carousel",
        "direction": {**FOOTER, "mode": "light", "slide_count": 4}})
    assert job["status"] == "succeeded" and job["result"]["failed"] == [], job.get("error") or job["result"]
    carousel = detail["assets"][0]
    assert carousel["kind"] == "carousel" and carousel["mode"] == "light" and len(carousel["spec"]["slides"]) == 4
    rendition = carousel["renditions"][0]
    assert [slide["index"] for slide in rendition["slides"]] == [0, 1, 2, 3]
    assert client.get(rendition["pdf"]["url"]).content.startswith(b"%PDF-")
    _checked(client, engine, oracle, detail)
