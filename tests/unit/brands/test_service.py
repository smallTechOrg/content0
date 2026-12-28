from __future__ import annotations

import pytest
from sqlalchemy import select

from content0.brands import assets, service
from content0.contracts.design_system import DesignSystem
from content0.db.models import BrandProposal
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.design.defaults import default_design_system
from content0.errors import BrandNotReady, Conflict, NotFound, ValidationFailed
from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import FAMILY, design_dict
from tests.unit.brands.helpers import (
    SVG_LOGO,
    bundled_design,
    bundled_family,
    font_bytes,
    png_bytes,
    ready_brand,
    save_request,
)


def with_logos(ctx: TenantContext, name: str = "Acme") -> str:
    brand = service.create_brand(ctx, name).id
    assets.upload_logo(ctx, brand, "light", "l.svg", SVG_LOGO)
    assets.upload_logo(ctx, brand, "dark", "d.png", png_bytes())
    return brand


def test_a_new_brand_is_a_draft_that_is_not_ready(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "  Acme   Corp ")
    assert (brand.name, brand.status, brand.version, brand.post_count, brand.source_count) == (
        "Acme Corp", "draft", None, 0, 0)
    assert brand.readiness.model_dump() == {
        "ready": False, "has_version": False, "fonts_missing": [], "logos": {"light": False, "dark": False},
        "logos_missing": [], "issues": []}
    detail = service.get_brand(alpha, brand.id)
    assert (detail.version_id, detail.profile, detail.design_system, detail.provenance, detail.fonts,
            detail.logos, detail.pending_proposal_id) == (None, None, None, {}, [], [], None)


def test_brand_names_are_unique_among_live_brands_whatever_the_case(alpha: TenantContext,
                                                                    beta: TenantContext) -> None:
    first = service.create_brand(alpha, "Acme").id
    with pytest.raises(Conflict):
        service.create_brand(alpha, "ACME")
    service.create_brand(beta, "Acme")                          # another tenant may use the name
    second = service.create_brand(alpha, "Other").id
    with pytest.raises(Conflict):
        service.rename_brand(alpha, second, "acme")
    assert service.rename_brand(alpha, second, "Other").name == "Other"       # its own name is no conflict
    service.archive_brand(alpha, first)
    assert service.rename_brand(alpha, second, "Acme").name == "Acme"         # an archived brand frees its name
    for bad in ("", "   ", "x" * 81):
        with pytest.raises(ValidationFailed):
            service.create_brand(alpha, bad)


def test_an_archived_brand_is_hidden(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    service.create_brand(alpha, "Beta line")
    service.archive_brand(alpha, brand)
    items, total = service.list_brands(alpha)
    assert ([item.name for item in items], total) == (["Beta line"], 1)
    for call in (lambda: service.get_brand(alpha, brand), lambda: service.readiness(alpha, brand),
                 lambda: service.save_version(alpha, brand, save_request()),
                 lambda: service.archive_brand(alpha, brand)):
        with pytest.raises(NotFound):
            call()


def test_saving_a_design_system_that_names_a_bundled_family_attaches_it_and_makes_the_brand_ready(
        alpha: TenantContext, deps: Deps) -> None:
    brand = with_logos(alpha)
    detail = service.save_version(alpha, brand, save_request(note="First cut"))
    family = bundled_family()
    assert (detail.status, detail.version) == ("active", 1) and detail.version_id
    assert {font.family for font in detail.fonts} == {family.family} and len(detail.fonts) == len(family.files)
    assert detail.readiness.ready and detail.readiness.fonts_missing == [] and detail.readiness.logos_missing == []
    assert detail.design_system == DesignSystem.model_validate(bundled_design())
    versions, total = service.list_versions(alpha, brand)
    assert total == 1 and (versions[0].number, versions[0].note, versions[0].created_by, versions[0].current) == (
        1, "First cut", "alpha-admin", True)

    bundle = service.load_bundle(alpha, brand)
    assert (bundle.brand_id, bundle.brand_name, bundle.version, bundle.version_id) == (
        brand, "Acme", 1, detail.version_id)
    assert set(bundle.logos) == {"light", "dark"} and bundle.logos["light"].format == "svg"
    assert all(deps.files.read(alpha, font.file_id) for font in bundle.fonts)   # every font has real bytes
    assert bundle.design.palette[0].token == "ink" and bundle.profile.name == "Example Co"


def test_a_required_family_with_no_file_blocks_saving_and_the_issue_names_it(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    with pytest.raises(ValidationFailed) as error:
        service.save_version(alpha, brand, save_request(design_dict()))
    issues = error.value.details["issues"]
    assert any(issue["code"] == "font_missing" and issue["severity"] == "error" and FAMILY in issue["message"]
               for issue in issues)
    assert service.get_brand(alpha, brand).version is None and service.list_versions(alpha, brand)[1] == 0
    assert service.get_brand(alpha, brand).fonts == []                           # nothing attached on a refusal


def test_an_uploaded_font_satisfies_the_family_it_declares(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    assets.upload_font(alpha, brand, "f.ttf", font_bytes())
    detail = service.save_version(alpha, brand, save_request())
    assert detail.readiness.ready
    assert "upload" in {font.source for font in detail.fonts}


def test_a_mode_whose_ground_has_no_logo_is_a_warning_that_names_the_ground_and_never_blocks_saving(
        alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    assets.upload_logo(alpha, brand, "light", "l.svg", SVG_LOGO)
    state = service.validate_design(alpha, brand, DesignSystem.model_validate(bundled_design()))
    missing = [issue for issue in state.issues if issue.code == "logo_missing"]
    assert len(missing) == 1 and missing[0].severity == "warning" and "dark backgrounds" in missing[0].message
    assert missing[0].path == "/modes/dark/logo_ground"
    assert state.readiness.logos_missing == ["dark"] and state.readiness.logos.light
    assert state.readiness.fonts_missing == []                                   # bundled: attached by the save
    detail = service.save_version(alpha, brand, save_request())                  # A132: saved all the same
    assert detail.version == 1 and detail.readiness.ready and detail.readiness.logos_missing == ["dark"]


def test_a_role_pointing_at_an_unknown_colour_blocks_saving_but_warnings_do_not(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    broken = bundled_design()
    broken["modes"]["dark"]["roles"]["highlight"] = "nope"
    with pytest.raises(ValidationFailed) as error:
        service.save_version(alpha, brand, save_request(broken))
    assert any(issue["code"] == "unknown_token" for issue in error.value.details["issues"])
    low = bundled_design()
    low["modes"]["dark"]["roles"]["text"] = "ink"                                # ink on ink: a contrast warning
    detail = service.save_version(alpha, brand, save_request(low))
    assert detail.version == 1 and [issue.code for issue in detail.readiness.issues] == ["low_contrast"]
    assert detail.readiness.ready


def test_validate_reports_issues_without_saving_anything(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    result = service.validate_design(alpha, brand, DesignSystem.model_validate(design_dict()))
    assert result.readiness.fonts_missing == [FAMILY] and not result.readiness.has_version
    assert any(issue.code == "font_missing" for issue in result.issues)
    empty = service.validate_design(alpha, brand, default_design_system())
    assert {issue.code for issue in empty.issues} >= {"no_modes", "no_font_family"}
    assert service.get_brand(alpha, brand).version is None and service.get_brand(alpha, brand).fonts == []


def test_the_first_save_by_hand_marks_typed_groups_manual_and_untouched_ones_default(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    detail = service.save_version(alpha, brand, save_request())
    provenance = detail.provenance
    assert provenance["/design_system/palette/0"].status == "manual"
    assert provenance["/design_system/modes/dark"].status == "manual"
    assert provenance["/design_system/text_roles/headline"].status == "manual"   # the family was typed in
    assert provenance["/design_system/margins"].status == "default"
    assert provenance["/design_system/sizes/0"].status == "default"
    assert provenance["/profile/name"].status == "manual" and provenance["/profile/voice"].status == "default"
    assert "/design_system/schema_version" not in provenance


def test_editing_a_group_marks_only_that_group_manual_and_keeps_the_rest(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    when = "2026-01-01T00:00:00Z"
    source_entry = {"status": "source", "source_id": "src_1", "quote": "Ink #101820", "updated_at": when}
    shown = {"/design_system/palette/0": source_entry, "/design_system/palette/1": dict(source_entry, quote="Paper"),
             "/design_system/margins": {"status": "inferred", "note": "from 'generous'", "updated_at": when},
             "/profile/tagline": dict(source_entry, quote="Calm software"),
             "/design_system/palette/9": source_entry}
    service.save_version(alpha, brand, save_request())
    first = service.get_brand(alpha, brand)
    body = save_request(provenance=shown)
    body.profile.tagline = "Calm software"
    second = service.save_version(alpha, brand, body)
    assert second.provenance["/profile/tagline"].status == "manual"              # changed against version 1

    edited = bundled_design()
    edited["palette"][1]["hex"] = "#FFFFFF"
    third = service.save_version(alpha, brand, save_request(
        edited, provenance={**shown, "/profile/tagline": second.provenance["/profile/tagline"].model_dump(mode="json")},
        profile={"name": "Example Co", "tagline": "Calm software"}))
    assert third.version == 3 and third.version_id != first.version_id
    assert third.provenance["/design_system/palette/1"].status == "manual"
    assert third.provenance["/design_system/palette/1"].quote is None
    untouched = third.provenance["/design_system/palette/0"]
    assert (untouched.status, untouched.quote, untouched.source_id) == ("source", "Ink #101820", "src_1")
    assert third.provenance["/design_system/margins"].status == "inferred"
    assert third.provenance["/profile/tagline"].status == "manual"               # stays manual once edited
    assert "/design_system/palette/9" not in third.provenance                    # no such colour: entry dropped


def test_saving_without_provenance_keeps_the_entries_of_the_current_version(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    service.save_version(alpha, brand, save_request())
    edited = bundled_design()
    edited["margins"]["safe_px"] = 64
    second = service.save_version(alpha, brand, save_request(edited))
    assert second.provenance["/design_system/margins"].status == "manual"
    assert second.provenance["/design_system/sizes/0"].status == "default"


def test_saving_from_a_proposal_compares_against_it_and_marks_it_applied(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    proposed = bundled_design()
    entry = {"status": "source", "source_id": "src_1", "quote": "Signal orange", "updated_at": "2026-01-01T00:00:00Z"}
    with tenant_session(alpha) as session:
        proposal = BrandProposal(brand_id=brand, profile={"name": "Example Co"}, design_system=proposed,
                                 provenance={"/design_system/palette/2": entry, "/design_system/palette/3": entry})
        session.add(proposal)
        session.flush()
        proposal_id = proposal.id
    assert service.get_brand(alpha, brand).pending_proposal_id == proposal_id
    edited = bundled_design()
    edited["palette"][3]["name"] = "Fog"
    detail = service.save_version(alpha, brand, save_request(edited, proposal_id=proposal_id))
    assert detail.provenance["/design_system/palette/2"].status == "source"
    assert detail.provenance["/design_system/palette/3"].status == "manual"
    assert "/design_system/margins" not in detail.provenance                      # unchanged, and it came with no entry
    assert detail.pending_proposal_id is None
    with tenant_session(alpha) as session:
        assert session.scalars(select(BrandProposal.status)).all() == ["applied"]
    assert service.list_versions(alpha, brand)[0][0].note == "Imported from 0 sources"
    with pytest.raises(NotFound):
        service.save_version(alpha, brand, save_request(proposal_id="bp_missing"))


def test_restoring_version_one_creates_the_next_version_with_its_content(alpha: TenantContext) -> None:
    brand = with_logos(alpha)
    first = service.save_version(alpha, brand, save_request(note="one"))
    edited = bundled_design()
    edited["palette"][0]["hex"] = "#000000"
    second = service.save_version(alpha, brand, save_request(edited, note="two"))
    assert second.design_system.palette[0].hex == "#000000"
    restored = service.restore_version(alpha, brand, first.version_id)
    assert restored.version == 3 and restored.version_id not in (first.version_id, second.version_id)
    assert restored.design_system == first.design_system and restored.profile == first.profile
    assert restored.provenance.keys() == first.provenance.keys()
    versions, total = service.list_versions(alpha, brand)
    assert total == 3 and [(v.number, v.note, v.current) for v in versions] == [
        (3, "Restored from version 1", True), (2, "two", False), (1, "one", False)]
    old = service.get_version(alpha, brand, second.version_id)                   # earlier versions are untouched
    assert old.number == 2 and old.design_system.palette[0].hex == "#000000"
    assert service.load_bundle(alpha, brand, second.version_id).version == 2
    with pytest.raises(NotFound):
        service.restore_version(alpha, brand, "bv_missing")


def test_load_bundle_refuses_a_brand_that_cannot_produce_with_the_readiness(alpha: TenantContext) -> None:
    draft = service.create_brand(alpha, "Draft").id
    with pytest.raises(BrandNotReady) as error:
        service.load_bundle(alpha, draft)
    assert error.value.code == "brand_not_ready" and error.value.details["has_version"] is False

    brand = ready_brand(alpha)
    assert service.readiness(alpha, brand).ready
    assets.delete_logo(alpha, brand, "dark")
    state = service.readiness(alpha, brand)
    # a missing logo does not stop production: the wordmark stands in (A132)
    assert (state.ready, state.logos_missing, state.has_version) == (True, ["dark"], True)
    assert "dark" not in service.load_bundle(alpha, brand).logos
    assets.upload_logo(alpha, brand, "dark", "d.png", png_bytes())

    for font in assets.list_fonts(alpha, brand):
        assets.delete_font(alpha, brand, font.id)
    state = service.readiness(alpha, brand)
    assert state.fonts_missing == [bundled_family().family] and not state.ready
    with pytest.raises(BrandNotReady):
        service.load_bundle(alpha, brand)
    with pytest.raises(NotFound):
        service.load_bundle(alpha, "br_missing")


def test_an_archived_brand_still_loads_for_its_existing_posts(alpha: TenantContext) -> None:
    brand = ready_brand(alpha)
    service.archive_brand(alpha, brand)
    assert service.load_bundle(alpha, brand).brand_id == brand


def test_markup_shaped_text_in_a_profile_is_stored_and_returned_as_data(alpha: TenantContext) -> None:
    brand = with_logos(alpha, "<b>Acme</b>")
    payload = "<script>alert(1)</script>\" onerror=\"x"
    body = save_request(note=payload)
    body.profile.summary = payload
    detail = service.save_version(alpha, brand, body)
    assert detail.name == "<b>Acme</b>" and detail.profile.summary == payload
    assert service.list_versions(alpha, brand)[0][0].note == payload


def test_a_brand_of_one_tenant_is_not_listed_readable_or_usable_by_another(alpha: TenantContext,
                                                                         beta: TenantContext) -> None:
    brand = ready_brand(alpha)
    version = service.get_brand(alpha, brand).version_id
    assert service.list_brands(beta) == ([], 0)
    for call in (lambda: service.get_brand(beta, brand), lambda: service.readiness(beta, brand),
                 lambda: service.load_bundle(beta, brand), lambda: service.rename_brand(beta, brand, "Mine"),
                 lambda: service.archive_brand(beta, brand), lambda: service.list_versions(beta, brand),
                 lambda: service.get_version(beta, brand, version),
                 lambda: service.restore_version(beta, brand, version),
                 lambda: service.save_version(beta, brand, save_request()),
                 lambda: service.validate_design(beta, brand, default_design_system()),
                 lambda: service.preview_bundle(beta, brand, None, visual_type="hero_number", mode="dark",
                                                size_key="linkedin_portrait")):
        with pytest.raises(NotFound):
            call()
    own = ready_brand(beta, "Beta Co")
    with pytest.raises(NotFound):
        service.get_version(beta, own, version)                                  # alpha's version under beta's brand
    assert service.get_brand(alpha, brand).version == 1 and service.list_brands(alpha)[1] == 1


def test_group_pointers_cover_every_editable_group() -> None:
    document = {"profile": {"name": "x", "voice": {}},
                "design_system": DesignSystem.model_validate(design_dict()).model_dump(mode="json")}
    pointers = service.group_pointers(document)
    assert {"/profile/name", "/profile/voice", "/design_system/palette/3", "/design_system/modes/light",
            "/design_system/text_roles/body", "/design_system/sizes/5", "/design_system/margins",
            "/design_system/anatomy/regions/0", "/design_system/anatomy/carousel",
            "/design_system/visuals/allowed/0", "/design_system/visuals/rules", "/design_system/copy_rules",
            "/design_system/fonts", "/design_system/default_mode"} <= set(pointers)
    assert len(pointers) == len(set(pointers))
    assert all(service.resolve_pointer(document, pointer) is not service._MISSING for pointer in pointers)
    assert service.resolve_pointer({"a/b": {"~": [1, 2]}}, "/a~1b/~0/1") == 2
