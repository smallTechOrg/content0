"""The real LLM imports the demo input through the normal path (HTTP: create the brand, upload the guidelines
file and both logos, extract, save) and the saved design system is what the document says.

Run with ``uv run pytest -q -m live``. Fails (does not skip) when ``CONTENT0_LLM_*`` are missing.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from content0.config import Settings
from tests.fixtures.smalltech import demo
from tests.support.oracle import Oracle

pytestmark = [pytest.mark.live, pytest.mark.timeout(1200)]

CHANNEL_OF = {"LinkedIn": "linkedin", "Instagram": "instagram", "X": "x"}


def test_the_real_import_of_the_guidelines_gives_the_design_system_the_document_describes(
        client: TestClient, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    guide = Oracle.from_guidelines(demo.GUIDELINES).guide

    imported = demo.import_brand(client, "Live import")

    job = imported.job
    assert [step["key"] for step in job["steps"]] == ["gather", "profile", "tokens", "rules", "validate"]
    assert all(step["status"] == "done" for step in job["steps"]), job["steps"]
    assert job["usage"]["llm_calls"] >= 3 and job["usage"]["completion_tokens"] > 0
    assert not [issue for issue in imported.proposal["issues"] if issue["severity"] == "error"]

    design = imported.design
    # the listed hex values are present, each read from the document
    palette = {colour["hex"].upper() for colour in design["palette"]}
    assert guide.colours <= palette, sorted(guide.colours - palette)
    by_token = {colour["token"]: colour["hex"].upper() for colour in design["palette"]}
    for mode, (ground, ink) in guide.modes.items():
        roles = design["modes"][mode]["roles"]
        assert (by_token[roles["ground"]], by_token[roles["text"]]) == (ground, ink), mode
        assert by_token[roles["highlight"]] == guide.named["Gold Master"]
        assert design["modes"][mode]["logo_ground"] == mode

    # exactly one font family; weights 800, 600 and 400 on headline, label and body
    assert design["fonts"]["families"] == [guide.font]
    assert {role["family"] for role in design["text_roles"].values()} == {guide.font}
    assert [design["text_roles"][role]["weight"] for role in ("headline", "label", "body")] == [800, 600, 400]

    # safe margin 48; the six sizes with exact dimensions and flows
    assert design["margins"]["safe_px"] == guide.margin == 48
    expected = {(CHANNEL_OF[label.split()[0]], width, height, "stack" if height >= width else "split")
                for label, (width, height) in guide.sizes.items()}
    sizes = {(size["channel"], size["width"], size["height"], size["flow"]) for size in design["sizes"]}
    assert sizes == expected and len(design["sizes"]) == 6, sorted(sizes ^ expected)
    default = next(size for size in design["sizes"] if size["key"] == design["default_size"])
    assert (default["channel"], default["width"], default["height"]) == ("linkedin", 1080, 1350)

    # the six visual types; 35 words; no question marks; a footer template starting "Source:"
    assert sorted(visual["type"] for visual in design["visuals"]["allowed"]) == [
        "compare_bars", "hero_number", "quote", "ranked_bars", "stat_rows", "steps"]
    assert design["copy_rules"]["max_words"] == guide.max_words == 35
    assert design["copy_rules"]["forbid_question_marks"] is True
    regions = {region["part"]: region for region in design["anatomy"]["regions"]}
    assert regions["footer"]["template"].startswith(guide.footer_prefix)
    assert [region["part"] for region in design["anatomy"]["regions"]
            if region["part"] in guide.order] == guide.order
    assert (regions["logo"]["align"], regions["headline"]["align"], regions["footer"]["align"]) == (
        "center", "left", "center")
    assert regions["headline"]["max_lines"] == guide.headline_max_lines

    # saved as version 1 and ready: the bundled font was attached, both logos are in
    detail = imported.detail
    assert detail["version"] == 1 and detail["readiness"]["ready"] is True, detail["readiness"]
    assert detail["readiness"]["fonts_missing"] == [] and detail["readiness"]["logos_missing"] == []
    assert {font["family"] for font in detail["fonts"]} == {guide.font}
    assert detail["profile"]["summary"].strip() and detail["profile"]["voice"]["traits"]
    palette_marks = [detail["provenance"][f"/design_system/palette/{index}"]["status"]
                     for index, colour in enumerate(design["palette"]) if colour["hex"].upper() in guide.colours]
    assert set(palette_marks) == {"source"}
