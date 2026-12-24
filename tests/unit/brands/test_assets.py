from __future__ import annotations

import pytest

from content0.brands import assets, service
from content0.deps import Deps
from content0.errors import AppError, NotFound, ValidationFailed
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.unit.brands.helpers import SVG_LOGO, bundled_family, font_bytes, png_bytes

HOSTILE_SVG = b"""<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 50"
     onload="alert(1)">
  <script>alert('x')</script>
  <script xlink:href="https://evil.test/x.js"/>
  <foreignObject><body xmlns="http://www.w3.org/1999/xhtml"><img src="x" onerror="alert(2)"/></body></foreignObject>
  <style>@import url("https://evil.test/a.css"); .a{fill:url(https://evil.test/p.svg#p)} .b{fill:url(#grad)}</style>
  <defs><linearGradient id="grad"><stop offset="0" stop-color="#112233"/></linearGradient></defs>
  <a href="javascript:alert(3)"><rect id="r" width="10" height="10" fill="url(#grad)" onclick="steal()"/></a>
  <a xlink:href=" java&#x09;script:alert(4)"><text>link</text></a>
  <image href="https://evil.test/track.png" width="5" height="5"/>
  <image xlink:href="data:image/png;base64,iVBORw0KGgo=" width="5" height="5"/>
  <image href="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=" width="5" height="5"/>
  <use href="#r"/><use xlink:href="other.svg#shape"/>
  <rect style="fill:red;background:url(javascript:alert(5))" width="1" height="1"/>
  <rect fill="url(https://evil.test/paint)" width="1" height="1"/>
  <set attributeName="href" to="javascript:alert(6)"/>
  <animate attributeName="opacity" from="0" to="1" dur="1s"/>
  <text>Brand &lt;script&gt; name</text>
</svg>"""


def test_sanitising_removes_scripts_events_and_external_references_and_keeps_the_drawing() -> None:
    clean = assets.sanitize_svg(HOSTILE_SVG).decode("utf-8")
    lowered = clean.lower()
    for gone in ("<script", "foreignobject", "onload", "onclick", "onerror", "javascript", "evil.test", "@import",
                 "other.svg", "image/svg+xml", "alert(", "attributename=\"href\""):
        assert gone not in lowered, gone
    assert 'fill="url(#grad)"' in clean and "linearGradient" in clean          # internal references survive
    assert 'href="#r"' in clean and "data:image/png;base64" in clean
    assert "fill:url(#grad)" in clean.replace(" ", "") and "Brand &lt;script&gt; name" in clean
    assert 'attributeName="opacity"' in clean                                   # harmless animation stays
    assert assets.sanitize_svg(clean.encode()) == clean.encode()               # idempotent


def test_sanitising_keeps_a_plain_logo_intact() -> None:
    clean = assets.sanitize_svg(SVG_LOGO).decode()
    assert '<rect width="400" height="100" fill="#123456"' in clean and clean.count("<svg") == 1


@pytest.mark.parametrize("data", [
    b"", b"not xml at all", b"<svg><unclosed></svg>", b"<html><body/></html>",
    b'<svg xmlns="http://www.w3.org/1999/xhtml"/>',
    b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&xxe;</svg>',
    b'<!DOCTYPE svg [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><svg xmlns="http://www.w3.org/2000/svg">&b;</svg>',
])
def test_sanitising_refuses_what_is_not_a_safe_svg_document(data: bytes) -> None:
    with pytest.raises(ValueError):
        assets.sanitize_svg(data)


def test_a_doctype_without_entities_is_dropped_and_a_bare_svg_gets_its_namespace() -> None:
    clean = assets.sanitize_svg(b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/x.dtd">'
                                b'<svg width="10" height="10"><rect width="1" height="1"/></svg>').decode()
    assert "DOCTYPE" not in clean and 'xmlns="http://www.w3.org/2000/svg"' in clean


@pytest.mark.parametrize("svg,size", [
    (b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="100"/>', (400, 100)),
    (b'<svg xmlns="http://www.w3.org/2000/svg" width="120.4px" height="30px" viewBox="0 0 10 10"/>', (120, 30)),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 160"/>', (640, 160)),
    (b'<svg xmlns="http://www.w3.org/2000/svg" width="200" viewBox="0,0,400,100"/>', (200, 50)),
    (b'<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="100%" viewBox="0 0 50 20"/>', (50, 20)),
    (b'<svg xmlns="http://www.w3.org/2000/svg"/>', (300, 150)),
])
def test_svg_size_comes_from_width_height_then_the_view_box(svg: bytes, size: tuple[int, int]) -> None:
    assert assets.svg_size(svg) == size


def test_uploading_logos_stores_one_per_ground_and_replaces(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    light = assets.upload_logo(alpha, brand, "light", "logo.svg", HOSTILE_SVG)
    assert (light.ground, light.format, light.width, light.height) == ("light", "svg", 200, 50)
    assert light.file.mime == "image/svg+xml" and light.file.url == f"/api/files/{light.file.id}"
    assert b"<script" not in deps.files.read(alpha, light.file.id)              # what is stored is the clean copy
    dark = assets.upload_logo(alpha, brand, "dark", "logo.png", png_bytes(320, 80))
    assert (dark.format, dark.width, dark.height) == ("png", 320, 80)

    again = assets.upload_logo(alpha, brand, "light", "new.png", png_bytes(100, 40))
    detail = service.get_brand(alpha, brand)
    assert [(logo.ground, logo.format) for logo in detail.logos] == [("light", "png"), ("dark", "png")]
    assert detail.logos[0].file.id == again.file.id
    with pytest.raises(NotFound):
        deps.files.info(alpha, light.file.id)                                   # the replaced file is gone

    assets.delete_logo(alpha, brand, "light")
    assert [logo.ground for logo in service.get_brand(alpha, brand).logos] == ["dark"]
    with pytest.raises(NotFound):
        assets.delete_logo(alpha, brand, "light")


def test_logo_uploads_refuse_other_files_bad_grounds_and_oversized_files(
        alpha: TenantContext, deps: Deps, monkeypatch: pytest.MonkeyPatch) -> None:
    brand = service.create_brand(alpha, "Acme").id
    for data in (b"GIF89a....", b"\x89PNG\r\n\x1a\nbroken", b"<html/>"):
        with pytest.raises(AppError) as error:
            assets.upload_logo(alpha, brand, "light", "logo", data)
        assert (error.value.code, error.value.status) == ("unsupported_file", 415)
    with pytest.raises(ValidationFailed):
        assets.upload_logo(alpha, brand, "sideways", "logo.svg", SVG_LOGO)
    with pytest.raises(ValidationFailed):
        assets.upload_logo(alpha, brand, "light", "logo.svg", b"")
    monkeypatch.setenv("CONTENT0_MAX_UPLOAD_MB", "1")
    from content0.config import reset_settings
    reset_settings()
    with pytest.raises(AppError) as error:
        assets.upload_logo(alpha, brand, "light", "logo.svg", SVG_LOGO + b" " * (1024 * 1024))
    assert (error.value.code, error.value.status) == ("file_too_large", 413)
    assert service.get_brand(alpha, brand).logos == []


def test_attaching_a_bundled_family_adds_every_style_once(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    family = bundled_family()
    fonts = assets.attach_bundled_font(alpha, brand, family.key)
    assert len(fonts) == len(family.files) and {font.family for font in fonts} == {family.family}
    assert {font.style for font in fonts} == set(family.styles) and all(font.source == "bundled" for font in fonts)
    stored = deps.files.read(alpha, fonts[0].file.id)                           # a real font file the renderer can read
    assert stored[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true") and fonts[0].file.mime == "font/ttf"
    assert [font.id for font in assets.attach_bundled_font(alpha, brand, family.key)] == [font.id for font in fonts]
    assert len(assets.list_fonts(alpha, brand)) == len(family.files)
    with pytest.raises(NotFound):
        assets.attach_bundled_font(alpha, brand, "no-such-font")


def test_every_bundled_family_can_be_attached(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    for family in bundled_catalog():
        assert len(assets.attach_bundled_font(alpha, brand, family.key)) == len(family.files)


def test_uploading_a_font_reads_family_style_and_weights_from_the_file(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    family = bundled_family()
    font = assets.upload_font(alpha, brand, "MyFont.ttf", font_bytes())
    first = family.files[0]
    assert (font.family, font.style, font.weight_min, font.weight_max, font.source) == (
        family.family, first.style, first.weight_min, first.weight_max, "upload")
    assert font.file is not None and deps.files.read(alpha, font.file.id) == font_bytes()
    again = assets.upload_font(alpha, brand, "MyFont.ttf", font_bytes())         # same face: replaced, not doubled
    assert [item.id for item in assets.list_fonts(alpha, brand)] == [again.id]
    assets.delete_font(alpha, brand, again.id)
    assert assets.list_fonts(alpha, brand) == []
    with pytest.raises(NotFound):
        deps.files.info(alpha, again.file.id)
    with pytest.raises(NotFound):
        assets.delete_font(alpha, brand, again.id)


@pytest.mark.parametrize("name,data", [("font.ttf", b"this is not a font"), ("font.woff", b"wOFF...."),
                                       ("font.exe", b"MZ"), ("font", b"\x00\x01\x00\x00")])
def test_font_uploads_that_do_not_parse_are_refused_with_415(alpha: TenantContext, deps: Deps, name: str,
                                                            data: bytes) -> None:
    brand = service.create_brand(alpha, "Acme").id
    with pytest.raises(AppError) as error:
        assets.upload_font(alpha, brand, name, data)
    assert (error.value.code, error.value.status) == ("unsupported_file", 415)
    assert assets.list_fonts(alpha, brand) == []


def test_fonts_and_logos_of_one_tenant_are_out_of_reach_for_another(alpha: TenantContext, beta: TenantContext,
                                                                   deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    font = assets.upload_font(alpha, brand, "f.ttf", font_bytes())
    logo = assets.upload_logo(alpha, brand, "light", "l.svg", SVG_LOGO)
    for call in (lambda: assets.list_fonts(beta, brand),
                 lambda: assets.attach_bundled_font(beta, brand, bundled_family().key),
                 lambda: assets.upload_font(beta, brand, "f.ttf", font_bytes()),
                 lambda: assets.upload_logo(beta, brand, "light", "l.svg", SVG_LOGO),
                 lambda: assets.delete_font(beta, brand, font.id),
                 lambda: assets.delete_logo(beta, brand, "light"),
                 lambda: deps.files.read(beta, logo.file.id)):
        with pytest.raises(NotFound):
            call()
    assert len(assets.list_fonts(alpha, brand)) == 1 and len(service.get_brand(alpha, brand).logos) == 1
