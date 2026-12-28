"""A brand imported end to end from a Figma source: the proposal carries Figma's colours and text styles, marked as
from the source (A19), whatever the model made of them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from content0.tenancy.context import TenantContext
from tests.fakes.fake_figma import FILE_URL, FakeFigma
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_zer0 import FakeZer0
from tests.integration.providers.conftest import add_source, new_brand

PROFILE = {"profile": {
    "name": "Smalltech", "tagline": None, "summary": "Small teams, big launches.", "language": "en",
    "voice": {"description": "Warm and plain.", "traits": ["warm"]},
    "channels": [{"channel": "linkedin", "status": "active", "notes": ""}]}}


def import_brand(zer0: FakeZer0, llm: FakeLLM, client: TestClient, tokens: Any) -> tuple[str, dict[str, Any]]:
    zer0.connect("figma", {"figma:read"})
    brand = new_brand(client)
    source = add_source(client, brand, "figma", FILE_URL)["id"]
    llm.replies.update({"brand_profile": PROFILE, "brand_tokens": tokens(source), "brand_rules": {}})
    started = client.post(f"/api/brands/{brand}/extract", json=None)
    assert started.status_code == 202, started.text
    job = client.get(f"/api/jobs/{started.json()['data']['job_id']}").json()["data"]
    assert job["status"] == "succeeded", job.get("error")
    proposal = client.get(f"/api/brands/{brand}/proposals/{job['result']['proposal_id']}").json()["data"]
    return source, proposal


def test_a_figma_import_proposes_the_figma_palette_and_text_styles_from_the_source(
        zer0: FakeZer0, figma: FakeFigma, llm: FakeLLM, person: Callable[..., TenantContext],
        api: Callable[[TenantContext], TestClient]) -> None:
    client = api(person())
    source, proposal = import_brand(zer0, llm, client, lambda _source: {})   # the model found nothing itself

    design, marks = proposal["design_system"], proposal["provenance"]
    assert [(c["name"], c["hex"]) for c in design["palette"]][:3] == [
        ("Gold Master", "#C9903C"), ("Ink", "#14213D"), ("brand/flame", "#E4572E")]
    gold = marks["/design_system/palette/0"]
    assert (gold["status"], gold["source_id"], gold["quote"]) == ("source", source, "Colour style Gold Master: #C9903C")
    assert marks["/design_system/palette/2"]["quote"] == "Colour variable brand/flame: #E4572E"

    headline, body, label = (design["text_roles"][role] for role in ("headline", "body", "label"))
    assert (headline["family"], headline["weight"], headline["case"], headline["line_height"]) == (
        "Montserrat", 700, "upper", 1.1)
    assert (body["family"], body["weight"]) == ("Inter", 400)
    assert (label["family"], label["weight"], label["case"]) == ("Inter", 600, "upper")
    assert label["tracking_em"] == 0.1
    for role, quote in (("headline", "Text style Headline/H1: Montserrat 700, 64 px, line height 110%, upper case"),
                        ("body", "Text style Body/Regular: Inter 400, 18 px, line height 28 px")):
        mark = marks[f"/design_system/text_roles/{role}"]
        assert (mark["status"], mark["source_id"], mark["quote"]) == ("source", source, quote)
    assert marks["/design_system/text_roles/label"]["status"] == "source"
    assert marks["/design_system/fonts"]["status"] == "source"
    assert {"Montserrat", "Inter"} <= set(design["fonts"]["families"])

    tokens_prompt = next(call.user for call in llm.calls if call.step == "brand_tokens")
    assert "Stated in a Figma file" in tokens_prompt and "- Colour style Gold Master: #C9903C" in tokens_prompt
    assert "Observed on the website" not in tokens_prompt


def test_colours_the_model_left_out_are_added_and_its_own_quotes_are_kept(
        zer0: FakeZer0, figma: FakeFigma, llm: FakeLLM, person: Callable[..., TenantContext],
        api: Callable[[TenantContext], TestClient]) -> None:
    def tokens(source: str) -> dict[str, Any]:
        return {"palette": [{"token": "gold", "name": "Gold", "hex": "#c9903c", "usage": "accent",
                             "evidence": {"quote": "Colour style Gold Master: #C9903C", "source_id": source}}],
                "text_roles": {"headline": {"family": "Montserrat", "weight": 800,
                                            "evidence": {"quote": "Text style Headline/H1", "source_id": source}}}}

    client = api(person())
    source, proposal = import_brand(zer0, llm, client, tokens)

    design, marks = proposal["design_system"], proposal["provenance"]
    assert [(c["token"], c["hex"]) for c in design["palette"]][:3] == [
        ("gold", "#C9903C"), ("ink", "#14213D"), ("brand-flame", "#E4572E")]
    assert marks["/design_system/palette/1"]["quote"] == "Colour style Ink: #14213D"
    assert marks["/design_system/palette/1"]["source_id"] == source
    assert design["text_roles"]["headline"]["weight"] == 800                 # what the model read is kept
    assert design["text_roles"]["body"]["family"] == "Inter"                 # the role it left out comes from Figma
