"""A Figma file as a brand source, read with the tenant's Figma token lent by Zer0."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from content0.brands import provenance
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.figma.connection import NOT_CONNECTED as FIGMA_NOT_CONNECTED
from content0.providers.base import SourceError
from content0.providers.zer0.figma import figma_link, guess_ground
from content0.tenancy.context import TenantContext
from tests.fakes.fake_figma import FILE_KEY, FILE_URL, FakeFigma
from tests.fakes.fake_zer0 import FakeZer0
from tests.integration.providers.conftest import OTHER_TENANT, add_source, ingest, new_brand
from tests.unit.brands.helpers import SVG_LOGO

Api = Callable[[TenantContext], TestClient]
Person = Callable[..., TenantContext]


@pytest.mark.parametrize(("link", "expected"), [
    (f"https://www.figma.com/design/{FILE_KEY}/Brand-Kit?node-id=12-34&t=abc", (FILE_KEY, "12:34")),
    (f"https://figma.com/file/{FILE_KEY}/Brand-Kit", (FILE_KEY, None)),
    (f"www.figma.com/design/{FILE_KEY}/Brand-Kit?node-id=12-34", (FILE_KEY, "12:34")),      # as browsers show it
    (f"https://www.figma.com/board/{FILE_KEY}/Moodboard", (FILE_KEY, None)),
    (f"https://www.figma.com/proto/{FILE_KEY}/Flow?node-id=1-2", (FILE_KEY, "1:2")),
    (f"https://www.figma.com/design/{FILE_KEY}/branch/BrAnCh0123456789/Kit", ("BrAnCh0123456789", None)),
])
def test_figma_links_name_a_file_and_a_node(link: str, expected: tuple[str, str | None]) -> None:
    assert figma_link(link) == expected


def test_a_link_that_is_not_a_figma_file_is_refused() -> None:
    with pytest.raises(SourceError):
        figma_link("https://www.figma.com/community/plugin/123")


@pytest.mark.parametrize(("name", "fill", "ground"), [
    ("Logo / Reversed", "#14213D", "dark"), ("logo-white", "#14213D", "dark"), ("Logo on dark", "#000000", "dark"),
    ("Logo / Black", "#FFFFFF", "light"), ("Logo", "#FFFFFF", "dark"), ("Logo", "#14213D", "light"),
])
def test_the_ground_of_a_logo_comes_from_its_name_else_its_colours(name: str, fill: str, ground: str) -> None:
    node = {"type": "COMPONENT", "children": [{"type": "VECTOR", "fills": [
        {"type": "SOLID", "color": {"r": int(fill[1:3], 16) / 255, "g": int(fill[3:5], 16) / 255,
                                    "b": int(fill[5:7], 16) / 255, "a": 1}}]}]}
    assert guess_ground(name, node)[0] == ground


def reference_files(ctx: TenantContext, brand: str) -> list[models.AssetFile]:
    with tenant_session(ctx) as session:
        rows = session.scalars(select(models.AssetFile).where(models.AssetFile.brand_id == brand,
                                                              models.AssetFile.kind == "reference")).all()
        session.expunge_all()
        return list(rows)


def read_figma(zer0: FakeZer0, ctx: TenantContext, client: TestClient) -> tuple[str, str, Any]:
    zer0.connect("figma", {"figma:read"})
    brand = new_brand(client)
    source = add_source(client, brand, "figma", FILE_URL)
    view = ingest(ctx, brand)[source["id"]]
    return brand, source["id"], view


def harvest_of(ctx: TenantContext, source_id: str) -> tuple[str, dict[str, Any]]:
    with tenant_session(ctx) as session:
        row = session.get(models.BrandSource, source_id)
        assert row is not None
        return row.text, dict(row.harvest)


def test_styles_variables_logos_and_frames_are_read_and_every_value_is_quoted_in_the_text(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    ctx = person()
    client = api(ctx)
    brand, source_id, view = read_figma(zer0, ctx, client)

    assert view.status == "ready" and view.title == "Smalltech Brand Kit"
    text, harvest = harvest_of(ctx, source_id)
    assert harvest["origin"] == "figma" and harvest["file_key"] == FILE_KEY
    assert [(c["name"], c["hex"], c["where"]) for c in harvest["colors"]] == [
        ("Gold Master", "#C9903C", "colour style"), ("Ink", "#14213D", "colour style"),
        ("brand/flame", "#E4572E", "colour variable")]
    assert {v["name"]: v["value"] for v in harvest["variables"]} == {
        "brand/flame": "#E4572E", "base/ink": "#14213D", "text/ink": "#14213D", "space/md": 16.0}
    assert all(v["mode"] == "Light" for v in harvest["variables"])
    assert [(s["name"], s["family"], s["weight"]) for s in harvest["text_styles"]] == [
        ("Headline/H1", "Montserrat", 700), ("Body/Regular", "Inter", 400), ("Label/Caps", "Inter", 600)]
    assert harvest["font_families"] == [{"family": "Montserrat", "count": 1}, {"family": "Inter", "count": 2}]

    for line in ("Colour style Gold Master: #C9903C", "Colour style Ink: #14213D",
                 "Colour variable brand/flame: #E4572E", "Number variable space/md: 16",
                 "Text style Headline/H1: Montserrat 700, 64 px, line height 110%, upper case",
                 "Text style Body/Regular: Inter 400, 18 px, line height 28 px",
                 "Text style Label/Caps: Inter 600, 14 px, letter spacing 1.4 px, upper case",
                 "Small teams, big launches", "Ship the boring parts first."):
        assert line in text, line
    for entry in [*harvest["colors"], *harvest["text_styles"], *harvest["variables"]]:
        assert provenance.quote_in_source(entry["quote"], text), entry["quote"]
    assert "Never shown" not in text                                          # a hidden layer
    assert "Soft shadow" not in text                                          # effect styles are not read

    # logos: both grounds were empty, so both are attached (sanitised like an upload)
    logos = {logo["ground"]: logo for logo in harvest["logos"]}
    assert (logos["light"]["name"], logos["dark"]["name"]) == ("Logo / Primary", "Logo / Reversed")
    assert logos["light"]["attached"] and logos["dark"]["attached"]
    detail = client.get(f"/api/brands/{brand}").json()["data"]
    attached = {logo["ground"]: logo["file"]["id"] for logo in detail["logos"]}
    assert attached == {"light": logos["light"]["file_id"], "dark": logos["dark"]["file_id"]}
    assert b"<script" not in get_deps().files.read(ctx, attached["dark"])
    assert "attached as the brand's dark-ground logo" in text

    # frames: PNG references stored with the brand
    frames = harvest["frames"]
    assert [(f["name"], f["width"], f["height"]) for f in frames] == [("Cover", 1080, 1080),
                                                                      ("Quote post", 1080, 1350)]
    stored = {row.id: row for row in reference_files(ctx, brand)}
    assert {f["file_id"] for f in frames} == set(stored)
    assert {row.mime for row in stored.values()} == {"image/png"}

    sent = [request for request in figma.requests if request.url.host == "api.figma.com"]
    assert all(request.headers["x-figma-token"] == f"figma-token-for-{ctx.actor.sub}" for request in sent)
    assert not any("authorization" in request.headers for request in sent)
    assert not any("x-figma-token" in request.headers for request in figma.requests
                   if request.url.host != "api.figma.com")                    # downloads carry no token
    images = {request.url.params["format"]: request.url.params for request in sent if "/images/" in request.url.path}
    assert images["png"]["scale"] == "0.5" and images["svg"]["ids"] == "20:1,20:2"


def test_an_existing_logo_is_never_replaced(zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    ctx = person(role="admin")
    client = api(ctx)
    zer0.connect("figma", {"figma:read"})
    brand = new_brand(client)
    uploaded = client.put(f"/api/brands/{brand}/logos/light", files={"file": ("mine.svg", SVG_LOGO, "image/svg+xml")})
    assert uploaded.status_code == 200, uploaded.text
    mine = uploaded.json()["data"]["file"]["id"]
    source = add_source(client, brand, "figma", FILE_URL)

    ingest(ctx, brand)

    _text, harvest = harvest_of(ctx, source["id"])
    logos = {logo["ground"]: logo for logo in harvest["logos"]}
    assert logos["light"]["attached"] is False and logos["dark"]["attached"] is True
    assert "kept as a reference" in logos["light"]["note"]
    detail = client.get(f"/api/brands/{brand}").json()["data"]
    assert {logo["ground"]: logo["file"]["id"] for logo in detail["logos"]}["light"] == mine
    kept = {row.id: row for row in reference_files(ctx, brand)}
    assert kept[logos["light"]["file_id"]].mime == "image/svg+xml"


def test_variables_on_a_plan_without_the_variables_api_are_noted_not_an_error(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    figma.variables_forbidden = True
    ctx = person()
    _brand, source_id, view = read_figma(zer0, ctx, api(ctx))

    assert view.status == "ready"
    text, harvest = harvest_of(ctx, source_id)
    assert harvest["variables"] == [] and [c["hex"] for c in harvest["colors"]] == ["#C9903C", "#14213D"]
    assert any("Enterprise" in note for note in harvest["notes"]) and "Enterprise" in text


def test_styles_and_components_come_from_their_own_endpoints_and_their_values_from_the_style_nodes(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    """The depth-2 file names no style here (as in Figma, where it names only those its first two levels use):
    every style is listed by ``/styles``, its value read from ``/nodes``; a style deep in the file is found too."""
    figma.files[FILE_KEY]["styles"]["5:1"] = {"key": "s7", "name": "Deep/Signal", "styleType": "FILL"}
    figma.nodes["5:1"] = {"id": "5:1", "name": "Deep/Signal", "type": "RECTANGLE",
                          "fills": [{"type": "SOLID", "visible": True, "color": {"r": 0, "g": 0.5, "b": 1, "a": 1}}]}
    ctx = person()
    _brand, source_id, view = read_figma(zer0, ctx, api(ctx))

    assert view.status == "ready"
    _text, harvest = harvest_of(ctx, source_id)
    assert [c["name"] for c in harvest["colors"] if c["where"] == "colour style"] == ["Gold Master", "Ink",
                                                                                      "Deep/Signal"]
    assert [s["name"] for s in harvest["text_styles"]] == ["Headline/H1", "Body/Regular", "Label/Caps"]
    assert not any("did not list" in note for note in harvest["notes"])
    sent = [request.url for request in figma.requests if request.url.host == "api.figma.com"]
    paths = [url.path for url in sent]
    for path in (f"/v1/files/{FILE_KEY}", f"/v1/files/{FILE_KEY}/styles", f"/v1/files/{FILE_KEY}/components",
                 f"/v1/files/{FILE_KEY}/variables/local", f"/v1/files/{FILE_KEY}/nodes"):
        assert path in paths, path
    assert next(url for url in sent if url.path == f"/v1/files/{FILE_KEY}").params["depth"] == "2"
    asked = {node for url in sent if url.path.endswith("/nodes") for node in url.params["ids"].split(",")}
    assert {"1:1", "1:2", "1:3", "1:4", "1:5", "5:1"} <= asked and "1:6" not in asked   # no effect style


def test_styles_figma_will_not_list_are_a_note_and_the_rest_is_still_read(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    figma.library_forbidden = True
    ctx = person()
    _brand, source_id, view = read_figma(zer0, ctx, api(ctx))

    assert view.status == "ready"
    text, harvest = harvest_of(ctx, source_id)
    assert [c["where"] for c in harvest["colors"]] == ["colour variable", "colour variable"]   # variables still read
    assert harvest["text_styles"] == []
    assert sum("did not list" in note for note in harvest["notes"]) == 2 and "did not list" in text
    assert sorted(logo["name"] for logo in harvest["logos"]) == ["Logo / Primary", "Logo / Reversed"]  # depth-2 file


def test_reading_again_keeps_one_set_of_files_and_deleting_the_source_removes_them(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    ctx = person()
    client = api(ctx)
    brand, source_id, _view = read_figma(zer0, ctx, client)
    first = {row.id for row in reference_files(ctx, brand)}
    assert len(first) == 2

    assert client.post(f"/api/brands/{brand}/sources/{source_id}/refresh").json()["data"]["status"] == "pending"
    assert ingest(ctx, brand)[source_id].status == "ready"
    again = {row.id for row in reference_files(ctx, brand)}
    assert len(again) == 2 and again.isdisjoint(first)                       # the earlier reading's files are gone
    assert len(client.get(f"/api/brands/{brand}").json()["data"]["logos"]) == 2   # no logo attached twice

    assert client.delete(f"/api/brands/{brand}/sources/{source_id}").status_code == 200
    assert reference_files(ctx, brand) == []
    assert len(client.get(f"/api/brands/{brand}").json()["data"]["logos"]) == 2   # attached logos stay


def test_figma_not_connected_leaves_the_source_needing_the_connection_not_failed(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    ctx = person()
    client = api(ctx)
    brand = new_brand(client)
    source = add_source(client, brand, "figma", FILE_URL)

    view = ingest(ctx, brand)[source["id"]]

    assert view.status == "needs_connection" and view.error is not None
    assert view.error == FIGMA_NOT_CONNECTED
    assert view.connection is not None and view.connection.state.action_url == (
        "https://zer0.test/admin/t/smalltech/connections")
    assert figma.requests == []


def test_two_tenants_cannot_read_each_others_borrowed_sources(
        zer0: FakeZer0, figma: FakeFigma, person: Person, api: Api) -> None:
    mine = person()
    theirs = person("ana@beta.example", tenant=OTHER_TENANT)
    brand, source_id, view = read_figma(zer0, mine, api(mine))               # only smalltech connected Figma
    assert view.status == "ready"
    _text, harvest = harvest_of(mine, source_id)
    frame_file = harvest["frames"][0]["file_id"]

    other = api(theirs)
    assert other.get(f"/api/brands/{brand}/sources/{source_id}").status_code == 404
    assert other.get(f"/api/brands/{brand}/sources").status_code == 404
    assert other.get(f"/api/files/{frame_file}").status_code == 404
    their_brand = new_brand(other, "Beta")
    their_source = add_source(other, their_brand, "figma", FILE_URL)
    their_view = ingest(theirs, their_brand)[their_source["id"]]
    assert their_view.status == "needs_connection"
    assert their_view.error == FIGMA_NOT_CONNECTED
    assert their_view.connection is not None
    assert their_view.connection.state.action_url == f"https://zer0.test/admin/t/{OTHER_TENANT}/connections"
