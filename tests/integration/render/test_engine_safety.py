"""Offline pages, escaped text, tenant isolation of files, fonts that are really the brand's, and model-written
motion: accepted when it is valid and lands on the still, refused or flagged otherwise, never an exception."""

from __future__ import annotations

import asyncio

import pytest

from content0.contracts.specs import SlideSpec, VideoSpec
from content0.errors import FontMissing, RenderError
from content0.render import video as timing
from content0.render.document import build_page
from content0.render.engine import RenderEngine
from tests.integration.render.conftest import variable_font_bytes
from tests.support.design_fixtures import FAMILY, design_dict

pytestmark = pytest.mark.browser

XSS = '<script>document.title="pwned"</script><img src=x onerror="document.title=1">'
SPEC = SlideSpec.model_validate({
    "series_label": "Field notes", "headline": "Most teams still ship on Fridays", "highlight": ["Fridays"],
    "visual": {"type": "hero_number", "value": "68%", "caption": "deploy at the end of the week"},
    "footer": {"source": "Example Co survey", "basis": None}})


def run(engine: RenderEngine, ctx, work):  # type: ignore[no-untyped-def]
    async def go():  # type: ignore[no-untyped-def]
        async with engine.open(ctx) as session:
            return await work(session)

    return asyncio.run(go())


def test_markup_in_every_text_field_is_shown_as_literal_text(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    spec = SlideSpec.model_validate({
        "series_label": '<b onclick="x()">label</b>', "headline": XSS[:140], "highlight": ["<script>"],
        "visual": {"type": "steps", "steps": [{"title": XSS[:80], "detail": '"onerror=alert(1) <svg onload=x>'}]},
        "footer": {"source": "</style><script>alert(1)</script>", "basis": "<i>basis</i>"}})
    still = run(engine, ctx, lambda s: s.render_image(brand, spec, "linkedin_square", mode="dark"))
    texts = {(t.part, t.text) for t in still.dom.texts}
    assert ("headline", XSS[:140]) in texts
    assert ("series_label", '<b onclick="x()">label</b>') in texts
    assert ("hero_visual", XSS[:80]) in texts and ("hero_visual", '"onerror=alert(1) <svg onload=x>') in texts
    footer = next(t.text for t in still.dom.texts if t.part == "footer")
    assert "</style><script>alert(1)</script>" in footer and "<i>basis</i>" in footer
    assert still.dom.console_errors == [] and still.dom.blocked_requests == []
    assert len(still.dom.images) == 1, "no image element came from the text"
    assert "<script>document.title" not in still.html and "<title>Example Co</title>" in still.html
    headline = next(t for t in still.dom.texts if t.part == "headline")
    assert [run_.text for run_ in headline.highlight_runs] == ["<script>"]


def test_a_page_reaches_nothing_but_the_brands_own_files(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    html = build_page(brand, [SPEC], "linkedin_square", "dark").replace(
        "</section>", '<img src="https://example.com/track.png" alt=""><link rel="stylesheet" '
                      'href="https://fonts.example.net/css"><img src="https://render.invalid/logo/f_unknown" alt="">'
                      "</section>", 1)
    still = run(engine, ctx, lambda s: s.render_html(brand, html, "linkedin_square", mode="dark"))
    assert sorted(still.dom.blocked_requests) == ["https://example.com/track.png",
                                                  "https://fonts.example.net/css",
                                                  "https://render.invalid/logo/f_unknown"]
    assert "photo" in still.dom.effects, "an image that is not the logo is reported"
    assert all(text.font_loaded for text in still.dom.texts), "the brand's own font still loads"

    clean = run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square", mode="dark"))
    assert clean.dom.blocked_requests == [] and clean.dom.effects == []


def test_an_injected_script_does_not_run(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    html = build_page(brand, [SPEC], "linkedin_square", "dark").replace(
        "</section>", "<script>document.body.setAttribute('data-pwned', '1')</script></section>", 1)
    still = run(engine, ctx, lambda s: s.render_html(brand, html, "linkedin_square", mode="dark"))
    assert any("Content Security Policy" in error for error in still.dom.console_errors)
    assert all(not text.overflow for text in still.dom.texts), "the renderer's own fitting script still ran"


def test_one_tenant_cannot_render_with_another_tenants_files(engine, alpha, beta, make_brand) -> None:  # type: ignore[no-untyped-def]
    alpha_brand = make_brand(alpha)
    beta_brand = make_brand(beta)
    ok = run(engine, alpha, lambda s: s.render_image(alpha_brand, SPEC, "linkedin_square", mode="light"))
    assert ok.dom.images and all(text.font_loaded for text in ok.dom.texts)

    # beta's font: refused before any page is opened
    with pytest.raises(FontMissing) as caught:
        run(engine, alpha, lambda s: s.render_image(beta_brand, SPEC, "linkedin_square", mode="light"))
    assert caught.value.code == "font_missing" and caught.value.family == FAMILY

    # alpha's font with beta's logo files: the logo is not served and is reported
    mixed = alpha_brand.model_copy(update={"logos": beta_brand.logos})
    still = run(engine, alpha, lambda s: s.render_image(mixed, SPEC, "linkedin_square", mode="light"))
    logo_id = beta_brand.logos["light"].file_id
    assert still.dom.blocked_requests == [f"https://render.invalid/logo/{logo_id}"]
    assert still.dom.images[0].natural_ratio == 0, "the picture did not load"


def test_the_font_on_the_page_is_the_brands_file_not_a_fallback(engine, ctx, make_brand, deps) -> None:  # type: ignore[no-untyped-def]
    first = make_brand(ctx, font=variable_font_bytes(0))
    second = make_brand(ctx, font=variable_font_bytes(1))
    one = run(engine, ctx, lambda s: s.render_image(first, SPEC, "linkedin_square", mode="dark"))
    two = run(engine, ctx, lambda s: s.render_image(second, SPEC, "linkedin_square", mode="dark"))
    for still in (one, two):
        assert {(t.font_family, t.font_loaded) for t in still.dom.texts} == {(FAMILY, True)}
    box_one = next(t.box for t in one.dom.texts if t.part == "headline")
    box_two = next(t.box for t in two.dom.texts if t.part == "headline")
    assert box_one != box_two and timing.changed_share(one.png, two.png) > 0.01, "the file decides the glyphs"

    # a file that is not a font, with the policy "fallback": rendered, and reported as not loaded
    design = design_dict()
    design["fonts"]["on_missing"] = "fallback"
    broken = make_brand(ctx, font=b"this is not a font file", design=design)
    still = run(engine, ctx, lambda s: s.render_image(broken, SPEC, "linkedin_square", mode="dark"))
    assert still.dom.texts and not any(text.font_loaded for text in still.dom.texts)


def test_a_family_with_no_file_fails_or_falls_back_as_the_brand_says(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    brand.design.text_roles["headline"].family = "Missing Display"
    with pytest.raises(FontMissing) as caught:
        run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square", mode="dark"))
    assert caught.value.family == "Missing Display"

    brand.design.fonts.on_missing = "fallback"
    brand.design.fonts.fallback_family = FAMILY
    still = run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square", mode="dark"))
    headline = next(t for t in still.dom.texts if t.part == "headline")
    assert (headline.font_family, headline.font_loaded) == (FAMILY, True)


def test_unknown_size_or_mode_and_a_brand_without_colours_are_render_errors(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    for size_key, mode in (("no_such_size", "dark"), ("linkedin_square", "sepia")):
        with pytest.raises(RenderError) as caught:
            run(engine, ctx, lambda s, k=size_key, m=mode: s.render_image(brand, SPEC, k, mode=m))
        assert caught.value.code == "render_failed"
    brand.design.palette = []
    with pytest.raises(RenderError):
        run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square"))


def test_the_default_mode_is_used_when_none_is_given(engine, ctx, brand) -> None:  # type: ignore[no-untyped-def]
    still = run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square"))
    assert still.dom.mode == "dark" and still.dom.images[0].file_id == brand.logos["dark"].file_id
    brand.design.default_mode = None
    brand.design.modes = {"light": brand.design.modes["light"], "dark": brand.design.modes["dark"]}
    still = run(engine, ctx, lambda s: s.render_image(brand, SPEC, "linkedin_square"))
    assert still.dom.mode == "light" and still.dom.images[0].file_id == brand.logos["light"].file_id


def test_a_browser_that_will_not_start_is_a_render_error(deps, settings, ctx) -> None:  # type: ignore[no-untyped-def]
    broken = settings.model_copy(update={"browser_channel": "no-such-browser"})
    with pytest.raises(RenderError) as caught:
        run(RenderEngine(broken, deps.files), ctx, lambda s: s.render_image(None, SPEC, "x"))
    assert caught.value.code == "render_failed" and "browser" in caught.value.message.lower()


GOOD_MOTION = """
@keyframes slide-in { from { opacity: 0; transform: translateX(-40px) } to { opacity: 1; transform: none } }
@keyframes pop { from { opacity: 0; transform: scale(0.6) } to { opacity: 1; transform: scale(1) } }
[data-scene="0"] [data-part="logo"], [data-scene="0"] [data-part="series_label"],
[data-scene="0"] [data-part="footer"] { animation: slide-in 400ms ease-out calc(var(--t0) + 0ms) 1 both }
[data-scene="0"] [data-part="headline"] { animation: slide-in 500ms ease-out calc(var(--t0) + 150ms) 1 both }
[data-scene="0"] [data-part="value"] { transform-origin: left bottom;
  animation: pop 600ms cubic-bezier(0.2, 0.8, 0.2, 1) calc(var(--t0) + 400ms) 1 both }
[data-scene="0"] [data-part="caption"] { animation: slide-in 400ms ease-out calc(var(--t0) + 900ms) 1 both }
"""


def video_spec(css: str) -> VideoSpec:
    return VideoSpec.model_validate({"scenes": [{"slide": SPEC.model_dump(), "hold_ms": 1500}],
                                     "motion": {"source": "llm", "css": css, "note": "test"}})


@pytest.fixture
def quick(settings, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "video_fps", 5)      # the checks do not depend on the frame rate
    return settings


def test_valid_model_motion_is_used_and_passes_the_check(engine, ctx, brand, quick, tmp_path) -> None:  # type: ignore[no-untyped-def]
    video = run(engine, ctx, lambda s: s.render_video(brand, video_spec(GOOD_MOTION), "linkedin_square",
                                                       workdir=tmp_path, mode="dark"))
    assert video.motion_source == "llm" and video.check.ok, video.check.issues
    assert "slide-in" in video.html
    assert video.duration_ms == 6000, "one short scene is stretched to the six-second minimum"
    assert video.frame_count == 30 == len(list(video.frames_dir.glob("frame_*.png")))


def test_motion_outside_the_allow_list_never_reaches_the_page(engine, ctx, brand, quick, tmp_path) -> None:  # type: ignore[no-untyped-def]
    css = GOOD_MOTION + '[data-scene="0"] [data-part="headline"] { color: red; background: url(https://x.test/a.png) }'
    video = run(engine, ctx, lambda s: s.render_video(brand, video_spec(css), "linkedin_square",
                                                       workdir=tmp_path, mode="dark"))
    assert video.motion_source == "preset" and not video.check.ok
    assert {issue.kind for issue in video.check.issues} == {"invalid_css"}
    assert "x.test" not in video.html and "slide-in" not in video.html
    assert all(hold.dom.blocked_requests == [] for hold in video.scene_holds)
    assert video.frame_count == 30, "a video is still delivered, with the default motion"


def test_motion_that_does_not_move_or_does_not_land_on_the_still_is_flagged(engine, ctx, brand, quick,  # type: ignore[no-untyped-def]
                                                                             tmp_path) -> None:
    static = ('@keyframes hold { from { opacity: 1 } to { opacity: 1 } }\n[data-scene="0"] [data-part="headline"]'
              " { animation: hold 300ms linear calc(var(--t0) + 0ms) 1 both }")
    video = run(engine, ctx, lambda s: s.render_video(brand, video_spec(static), "linkedin_square",
                                                       workdir=tmp_path / "a", mode="dark"))
    assert video.motion_source == "llm" and [issue.kind for issue in video.check.issues] == ["static"]

    adrift = ("@keyframes drift { from { opacity: 0 } to { opacity: 1; transform: translateY(60px) } }\n"
              '[data-scene="0"] [data-part="value"] { animation: drift 500ms ease calc(var(--t0) + 100ms) 1 both }')
    video = run(engine, ctx, lambda s: s.render_video(brand, video_spec(adrift), "linkedin_square",
                                                       workdir=tmp_path / "b", mode="dark"))
    assert video.motion_source == "llm" and not video.check.ok
    assert [issue.kind for issue in video.check.issues] == ["final_state_differs"]
    assert "Scene 0" in video.check.issues[0].message
