"""The demo import: the guidelines fixture and both logos go in through the HTTP API, the recorded extraction
is replayed, the proposal is saved as version 1, and the brand is ready for posts."""

from __future__ import annotations

from tests.fakes import replies_brand
from tests.fixtures.smalltech import demo
from tests.integration.demo.conftest import Demo


def test_the_guidelines_import_becomes_a_ready_brand_with_version_one(studio: Demo) -> None:
    imported = studio.import_brand()
    detail, guide = imported.detail, studio.oracle.guide

    assert (detail["version"], detail["status"], detail["pending_proposal_id"]) == (1, "active", None)
    assert detail["readiness"] == {"ready": True, "has_version": True, "fonts_missing": [],
                                   "logos": {"light": True, "dark": True}, "logos_missing": [],
                                   "issues": detail["readiness"]["issues"]}
    assert not [issue for issue in detail["readiness"]["issues"] if issue["severity"] == "error"]
    assert [step["status"] for step in imported.job["steps"]] == ["done"] * 5
    assert {call.step for call in studio.llm.calls} == {"brand_profile", "brand_tokens", "brand_rules"}

    design = imported.design
    # what the document lists, read by the oracle on its own, is what the saved design system holds
    assert {colour["hex"].upper() for colour in design["palette"]} == guide.colours
    assert {(size["width"], size["height"]) for size in design["sizes"]} == set(guide.sizes.values())
    assert len(design["sizes"]) == len(guide.sizes) == 6
    assert design["margins"]["safe_px"] == guide.margin == 48
    assert design["fonts"]["families"] == [guide.font]
    assert design["copy_rules"]["max_words"] == guide.max_words and design["copy_rules"]["forbid_question_marks"]
    for mode, (ground, ink) in guide.modes.items():
        roles = design["modes"][mode]["roles"]
        by_token = {colour["token"]: colour["hex"].upper() for colour in design["palette"]}
        assert (by_token[roles["ground"]], by_token[roles["text"]]) == (ground, ink)
    assert design["process"]["design_options"] == 2            # "Two design options per deliverable"

    # the font the document names was attached from the bundled set, as real files in the tenant's store
    fonts = studio.client.get(f"/api/brands/{imported.brand_id}/fonts").json()["data"]["items"]
    assert fonts and {font["family"] for font in fonts} == {guide.font}
    assert all(font["source"] == "bundled" and font["file"]["bytes"] > 10_000 for font in fonts)
    assert {logo["ground"]: logo["format"] for logo in detail["logos"]} == {"light": "svg", "dark": "svg"}
    for logo in detail["logos"]:
        served = studio.client.get(logo["file"]["url"])
        assert served.status_code == 200 and b"<svg" in served.content[:400] and b"<script" not in served.content

    # provenance: every colour is "From source" with the passage; nothing is marked as a hand edit
    statuses = {entry["status"] for entry in detail["provenance"].values()}
    assert "manual" not in statuses and "source" in statuses
    assert detail["provenance"]["/design_system/palette/0"]["source_id"] == imported.source_id
    proposal = studio.client.get(f"/api/brands/{imported.brand_id}/proposals/{imported.proposal['id']}").json()["data"]
    assert proposal["status"] == "applied"
    versions = studio.client.get(f"/api/brands/{imported.brand_id}/versions").json()["data"]
    assert [(version["number"], version["current"], version["note"]) for version in versions["items"]] == [
        (1, True, "Imported from 1 source")]

    # the document is also the brand's knowledge
    hits = studio.client.get(f"/api/brands/{imported.brand_id}/knowledge/search", params={"q": "safe margin sizes"})
    assert hits.status_code == 200 and hits.json()["data"]["total"] >= 1
    assert any("48 px safe margin" in hit["text"] for hit in hits.json()["data"]["items"])


def test_a_brand_whose_anatomy_has_a_logo_cannot_be_saved_or_used_without_one(studio: Demo) -> None:
    """An imported design system puts the logo at the top of every post: with no logo uploaded the validation
    says so, the save is refused and no post can be made; uploading both logos clears it."""
    brand_id, source_id = demo.create_and_upload(studio.client, logos=False)
    replies_brand.install(studio.llm, source_id)
    _job, proposal = demo.extract(studio.client, brand_id)
    body = {"profile": proposal["profile"], "design_system": proposal["design_system"],
            "provenance": proposal["provenance"], "proposal_id": proposal["id"]}

    checked = studio.client.post("/api/design-system/validate",
                                 json={"brand_id": brand_id, "design_system": proposal["design_system"]})
    assert checked.status_code == 200, checked.text
    readiness = checked.json()["data"]["readiness"]
    assert readiness["ready"] is False and readiness["logos"] == {"light": False, "dark": False}
    assert readiness["logos_missing"] == ["light", "dark"]
    missing = [issue for issue in checked.json()["data"]["issues"] if issue["code"] == "logo_missing"]
    assert {issue["path"] for issue in missing} == {"/modes/dark/logo_ground", "/modes/light/logo_ground"}
    assert all(issue["severity"] == "error" for issue in missing)

    refused = studio.client.post(f"/api/brands/{brand_id}/versions", json=body)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "validation_error"
    assert {issue["code"] for issue in refused.json()["error"]["details"]["issues"]
            if issue["severity"] == "error"} == {"logo_missing"}
    assert studio.client.get(f"/api/brands/{brand_id}").json()["data"]["version"] is None
    no_post = studio.client.post("/api/posts", json={"brand_id": brand_id, "topic": "A topic to write about",
                                                      "channels": ["linkedin"], "format": "image"})
    assert no_post.status_code == 409 and no_post.json()["error"]["code"] == "brand_not_ready"

    # one logo is not enough: the other mode still needs its own
    light = demo.LOGOS["light"]
    studio.client.put(f"/api/brands/{brand_id}/logos/light",
                      files={"file": (light.name, light.read_bytes(), "image/svg+xml")})
    half = studio.client.post(f"/api/brands/{brand_id}/versions", json=body)
    assert half.status_code == 422
    assert [issue["path"] for issue in half.json()["error"]["details"]["issues"]
            if issue["code"] == "logo_missing"] == ["/modes/dark/logo_ground"]

    demo.upload_logos(studio.client, brand_id)
    saved = studio.client.post(f"/api/brands/{brand_id}/versions", json=body)
    assert saved.status_code == 201, saved.text
    assert saved.json()["data"]["readiness"]["ready"] is True and saved.json()["data"]["version"] == 1

    # taking a logo away afterwards makes the brand not ready again, and says which one
    assert studio.client.delete(f"/api/brands/{brand_id}/logos/dark").status_code == 200
    after = studio.client.get(f"/api/brands/{brand_id}").json()["data"]["readiness"]
    assert after["ready"] is False and after["logos_missing"] == ["dark"]
    again = studio.client.post("/api/posts", json={"brand_id": brand_id, "topic": "A topic to write about",
                                                    "channels": ["linkedin"], "format": "image"})
    assert again.status_code == 409 and again.json()["error"]["details"]["logos_missing"] == ["dark"]
