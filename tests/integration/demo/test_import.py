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


def test_a_brand_whose_anatomy_has_a_logo_can_be_saved_and_used_before_the_logos_are_uploaded(
        studio: Demo) -> None:
    """An imported design system puts the logo at the top of every post. Until the logos are uploaded the
    validation warns (never an error, A132), the save goes through and posts can be made: the renderer draws
    the brand name as a wordmark. Uploading both logos clears the warnings; removing one brings its back."""
    brand_id, source_id = demo.create_and_upload(studio.client, logos=False)
    replies_brand.install(studio.llm, source_id)
    _job, proposal = demo.extract(studio.client, brand_id)
    body = {"profile": proposal["profile"], "design_system": proposal["design_system"],
            "provenance": proposal["provenance"], "proposal_id": proposal["id"]}

    checked = studio.client.post("/api/design-system/validate",
                                 json={"brand_id": brand_id, "design_system": proposal["design_system"]})
    assert checked.status_code == 200, checked.text
    readiness = checked.json()["data"]["readiness"]
    assert readiness["logos"] == {"light": False, "dark": False}
    assert readiness["logos_missing"] == ["light", "dark"]
    missing = [issue for issue in checked.json()["data"]["issues"] if issue["code"] == "logo_missing"]
    assert {issue["path"] for issue in missing} == {"/modes/dark/logo_ground", "/modes/light/logo_ground"}
    assert all(issue["severity"] == "warning" for issue in missing)
    assert all("drawn as text" in issue["message"] for issue in missing)
    assert not [issue for issue in checked.json()["data"]["issues"] if issue["severity"] == "error"]

    saved = studio.client.post(f"/api/brands/{brand_id}/versions", json=body)
    assert saved.status_code == 201, saved.text
    state = saved.json()["data"]["readiness"]
    assert state["ready"] is True and state["logos_missing"] == ["light", "dark"]
    can_post = studio.client.post("/api/posts", json={"brand_id": brand_id, "topic": "A topic to write about",
                                                       "channels": ["linkedin"], "format": "image"})
    assert can_post.status_code == 202, can_post.text

    demo.upload_logos(studio.client, brand_id)
    after = studio.client.get(f"/api/brands/{brand_id}").json()["data"]["readiness"]
    assert after["ready"] is True and after["logos_missing"] == []
    assert not [issue for issue in after["issues"] if issue["code"] == "logo_missing"]

    # taking a logo away afterwards brings back its warning, and says which one; the brand stays usable
    assert studio.client.delete(f"/api/brands/{brand_id}/logos/dark").status_code == 200
    again = studio.client.get(f"/api/brands/{brand_id}").json()["data"]["readiness"]
    assert again["ready"] is True and again["logos_missing"] == ["dark"]
    assert [issue["path"] for issue in again["issues"] if issue["code"] == "logo_missing"] == \
        ["/modes/dark/logo_ground"]
