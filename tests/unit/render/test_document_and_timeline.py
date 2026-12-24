"""The page builder, the footer and highlight rules, sample specs, the timeline and the exports (no browser)."""

from __future__ import annotations

import asyncio
import io
import re

import pytest
from PIL import Image
from pypdf import PdfReader

from content0.contracts.design_system import VISUAL_TYPES
from content0.contracts.specs import Footer, SlideSpec, VideoSpec
from content0.errors import FontMissing, RenderError
from content0.render import video as timing
from content0.render.document import build_document, build_page, css_string, resolve_mode
from content0.render.export import build_pdf, export_gif, export_mp4, ffmpeg_path
from content0.render.visuals import footer_text, highlight_segments, sample_spec
from tests.support.design_fixtures import FAMILY, bundle

TEMPLATE = "Source: {source} · Data: {basis}"
MISSING = "Source: [source not provided]"


def spec(**changes) -> SlideSpec:  # type: ignore[no-untyped-def]
    data = {
        "series_label": "Notes",
        "headline": "Most teams ship on Fridays",
        "highlight": ["Fridays"],
        "visual": {"type": "hero_number", "value": "68%", "caption": "of teams"},
        "footer": {"source": "Survey", "basis": "412 teams"},
    }
    data.update(changes)
    return SlideSpec.model_validate(data)


def test_the_footer_states_what_was_given_and_never_invents() -> None:
    assert (
        footer_text(TEMPLATE, MISSING, Footer(source="Survey", basis="412 teams")) == "Source: Survey · Data: 412 teams"
    )
    assert footer_text(TEMPLATE, MISSING, Footer(source="Survey", basis=None)) == "Source: Survey"
    assert footer_text(TEMPLATE, MISSING, Footer(source=None, basis="412 teams")) == MISSING
    assert footer_text(TEMPLATE, MISSING, Footer(source="  ", basis=None)) == MISSING
    assert footer_text(None, None, Footer(source="Survey", basis="n = 9")) == "Survey · n = 9"
    assert footer_text(TEMPLATE, None, Footer()) == ""
    assert footer_text("{source}", MISSING, Footer(source="{basis}", basis="x")) == "{basis}", (
        "values are not templates"
    )


def test_highlights_mark_phrases_that_occur_and_respect_the_limit() -> None:
    marked = highlight_segments("Ship faster, ship calmer", ["ship calmer", "FASTER", "absent"], 2)
    assert [(s["text"], s["hl"]) for s in marked] == [
        ("Ship ", False),
        ("faster", True),
        (", ", False),
        ("ship calmer", True),
    ]
    assert "".join(s["text"] for s in marked) == "Ship faster, ship calmer"
    assert [s["hl"] for s in highlight_segments("Ship faster", ["ship", "faster"], 1)] == [True, False]
    assert highlight_segments("Ship faster", ["ship"], 0) == [{"text": "Ship faster", "hl": False}]
    overlapping = highlight_segments("one two three", ["one two", "two three"], 2)
    assert [s["text"] for s in overlapping if s["hl"]] == ["one two"]


def test_the_page_is_built_from_the_design_system_alone() -> None:
    brand = bundle()
    html = build_document(brand, [spec()], "linkedin_portrait", "light")
    assert "--w:1080px;--h:1350px" in html and "--safe:48px" in html
    assert "--c-ground:#F7F5F0" in html and "--c-text:#101820" in html and "--c-highlight:#C8702A" in html
    assert f'font-family:"{FAMILY}";src:url("https://render.invalid/font/f_font");font-weight:100 900' in html
    assert 'src="https://render.invalid/logo/f_logo_light"' in html and "f_logo_dark" not in html
    assert 'class="slide flow-stack"' in html and 'data-mode="light"' in html
    assert set(re.findall(r"https?://[^\s\"\')]+", html)) == {
        "https://render.invalid/font/f_font",
        "https://render.invalid/logo/f_logo_light",
    }
    dark = build_document(brand, [spec()], "x_landscape", "dark")
    assert "--c-ground:#101820" in dark and "--w:1600px;--h:900px" in dark and "flow-split" in dark
    assert "f_logo_dark" in dark and "--c-on_highlight:" in dark

    brand.design.margins.safe_px = 80
    brand.design.palette[2].hex = "#225588"
    brand.design.text_roles["headline"].weight = 500
    changed = build_document(brand, [spec()], "linkedin_portrait", "light")
    assert "--safe:80px" in changed and "--c-highlight:#225588" in changed and "#C8702A" not in changed
    assert re.search(r"\.t-headline\{[^}]*font-weight:500", changed)


def test_the_anatomy_decides_what_is_on_the_page_and_where() -> None:
    brand = bundle()
    html = build_document(
        brand, [spec(series_label="", footer={"source": None, "basis": None})], "linkedin_square", "dark"
    )
    assert 'data-layer="series_label"' not in html and ">Source: [source not provided]<" in html
    order = [
        html.index(marker)
        for marker in ('data-layer="logo"', 'data-layer="headline"', 'data-layer="hero_visual"', 'data-layer="footer"')
    ]
    assert order == sorted(order)

    brand.design.anatomy.regions = [r for r in brand.design.anatomy.regions if r.part not in ("logo", "footer")]
    html = build_document(brand, [spec()], "linkedin_square", "dark")
    assert "<img" not in html and 'data-layer="footer"' not in html
    brand.logos = {}
    assert "<img" not in build_document(bundle().model_copy(update={"logos": {}}), [spec()], "linkedin_square", "dark")

    assert 'data-layer="page_indicator"' not in build_page(
        bundle(), [spec()], "linkedin_square", "dark", pages=[(2, 5)]
    )
    paged = bundle()
    paged.design.anatomy.carousel.page_indicator = True
    assert ">2 / 5<" in build_page(paged, [spec()], "linkedin_square", "dark", pages=[(2, 5)])
    assert 'data-layer="page_indicator"' not in build_page(paged, [spec()], "linkedin_square", "dark")


def test_brand_rules_choose_text_colours_and_the_compare_colours() -> None:
    brand = bundle()
    steps = spec(visual={"type": "steps", "steps": [{"title": "One", "detail": None}]})
    assert re.search(
        r'data-part="step_number"[^>]*color:var\(--c-highlight\)',
        build_document(brand, [steps], "linkedin_square", "light"),
    )
    brand.design.color_rules = [
        {
            "kind": "text_color_min_role",
            "role": "highlight",
            "modes": ["light"],  # type: ignore[list-item]
            "text_roles": ["headline", "hero_number"],
        }
    ]
    brand.design = type(brand.design).model_validate(brand.design.model_dump())
    light = build_document(brand, [steps], "linkedin_square", "light")
    assert re.search(r'data-part="step_number"[^>]*color:var\(--c-text\)', light)
    assert '<span class="hl" style="color:var(--c-highlight)">' not in light or "Fridays" in light
    assert re.search(
        r'data-part="step_number"[^>]*color:var\(--c-highlight\)',
        build_document(brand, [steps], "linkedin_square", "dark"),
    )

    bars = {
        "type": "compare_bars",
        "changed_index": 0,
        "changed_role": "positive_mark",
        "moved": True,
        "bars": [{"label": "a", "value_text": "10", "value": 10}, {"label": "b", "value_text": "40", "value": 40}],
    }
    html = build_document(brand, [spec(visual=bars)], "linkedin_square", "dark")
    assert re.findall(r'data-part="bar" data-item="\d" [^>]*data-color-role="(\w+)" style="width:([\d.]+)%', html) == [
        ("positive_mark", "25.0"),
        ("neutral_mark", "100.0"),
    ]
    assert 'data-part="arrow"' in html
    html = build_document(brand, [spec(visual={**bars, "moved": False})], "linkedin_square", "dark")
    assert re.findall(r'data-part="bar" [^>]*data-color-role="(\w+)"', html) == ["neutral_mark", "neutral_mark"]
    assert 'data-part="arrow"' not in html
    html = build_document(brand, [spec(visual={**bars, "changed_role": "negative_mark"})], "linkedin_square", "dark")
    assert 'data-color-role="negative_mark"' not in html, "a role the brand does not allow for change is not used"


def test_ranked_bars_are_sorted_as_the_brand_says_and_the_key_keeps_its_bar() -> None:
    brand = bundle()
    ranked = spec(
        visual={
            "type": "ranked_bars",
            "key_index": 0,
            "bars": [
                {"label": "small", "value_text": "1", "value": 1},
                {"label": "big", "value_text": "9", "value": 9},
                {"label": "mid", "value_text": "5", "value": 5},
            ],
        }
    )

    def labels(html: str) -> list[str]:
        return re.findall(r'data-part="bar_label"[^>]*>([^<]*)<', html)

    html = build_document(brand, [ranked], "linkedin_square", "dark")
    assert labels(html) == ["big", "mid", "small"]
    assert re.findall(r'data-part="bar" data-item="(\d)" [^>]*data-color-role="(\w+)"', html) == [
        ("1", "neutral_mark"),
        ("2", "neutral_mark"),
        ("3", "highlight"),
    ]
    brand.design.allowed_visual("ranked_bars").options["sort"] = "as_given"  # type: ignore[union-attr]
    assert labels(build_document(brand, [ranked], "linkedin_square", "dark")) == ["small", "big", "mid"]


def test_stat_rows_fill_the_share_of_dots_the_number_says() -> None:
    rows = spec(
        visual={
            "type": "stat_rows",
            "rows": [
                {"value": "68%", "percent": 68, "caption": "a"},
                {"value": "0%", "percent": 0, "caption": "b"},
                {"value": "100%", "percent": 100, "caption": "c"},
            ],
        }
    )
    html = build_document(bundle(), [rows], "linkedin_square", "dark")
    groups = re.findall(r'data-part="stat_dots"[^>]*>(.*?)</div>', html)
    assert [(g.count('"dot on"'), g.count('"dot off"')) for g in groups] == [(3, 2), (0, 5), (5, 0)]


def test_family_names_cannot_break_out_of_the_stylesheet() -> None:
    assert css_string('A"}</style><script>') == '"A\\"}\\3c /style\\3e \\3c script\\3e "'
    brand = bundle()
    nasty = 'X"}</style><script>alert(1)</script>'
    for role in brand.design.text_roles.values():
        role.family = nasty
    brand.fonts[0].family = nasty
    html = build_document(brand, [spec()], "linkedin_square", "dark")
    assert "<script>alert(1)" not in html and html.count("</style>") == 1
    brand.fonts[0].file_id = 'x"><script>'
    with pytest.raises(RenderError):
        build_document(brand, [spec()], "linkedin_square", "dark")


def test_missing_fonts_modes_sizes_and_colours_are_refused() -> None:
    brand = bundle()
    brand.fonts = []
    with pytest.raises(FontMissing) as caught:
        build_document(brand, [spec()], "linkedin_square", "dark")
    assert caught.value.family == FAMILY and caught.value.code == "font_missing"
    with pytest.raises(RenderError):
        build_document(bundle(), [spec()], "nope", "dark")
    with pytest.raises(RenderError):
        build_document(bundle(), [spec()], "linkedin_square", "sepia")
    brand = bundle()
    del brand.design.modes["dark"].roles["highlight"]
    with pytest.raises(RenderError, match="highlight"):
        build_document(brand, [spec()], "linkedin_square", "dark")
    assert resolve_mode(bundle().design, None) == "dark"
    empty = bundle()
    empty.design.modes = {}
    with pytest.raises(RenderError):
        resolve_mode(empty.design, None)


@pytest.mark.parametrize("visual_type", VISUAL_TYPES)
def test_sample_specs_are_neutral_and_within_the_brands_bounds(visual_type: str) -> None:
    brand = bundle()
    sample = sample_spec(brand, visual_type)
    assert sample.visual.type == visual_type and "Example Co" in sample.headline
    assert "?" not in sample.model_dump_json() and sample.footer.source is None
    assert all(phrase in sample.headline for phrase in sample.highlight) and len(sample.highlight) <= 1
    assert build_document(brand, [sample], "linkedin_portrait", "dark")
    brand.design.allowed_visual("stat_rows").options.update({"min_rows": 5, "max_rows": 6})  # type: ignore[union-attr]
    brand.design.region("headline").highlight.max = 0  # type: ignore[union-attr]
    if visual_type == "stat_rows":
        assert len(sample_spec(brand, visual_type).visual.rows) == 5  # type: ignore[union-attr]
    assert sample_spec(brand, visual_type).highlight == []


def test_sample_spec_refuses_an_unknown_type() -> None:
    with pytest.raises(ValueError, match="unknown visual type"):
        sample_spec(bundle(), "pie_chart")


def video(*holds: int) -> VideoSpec:
    return VideoSpec.model_validate({"scenes": [{"slide": spec().model_dump(), "hold_ms": hold} for hold in holds]})


def test_the_timeline_follows_the_scene_rules_and_is_clamped_by_scaling_the_holds() -> None:
    plain = timing.build_timeline(video(2500, 2500))
    assert plain.total_ms == 2 * (1400 + 2500) + 300 == 8100
    first, second = plain.scenes
    assert (first.start_ms, first.hold_from_ms, first.hold_to_ms, first.end_ms) == (0, 1400, 3900, 4200)
    assert (second.start_ms, second.hold_to_ms, second.end_ms) == (4200, 8100, 8100), "the last scene does not fade"
    assert first.hold_from_ms < first.hold_frame_ms < first.hold_to_ms
    assert plain.frame_count(30) == 243 and plain.frame_time(30, 30) == 1000

    short = timing.build_timeline(video(1500))
    assert short.total_ms == 6000 and short.scenes[0].hold_ms == 4600

    long = timing.build_timeline(video(6000, 6000, 6000, 6000, 6000))
    assert long.total_ms == 20000 and len({scene.hold_ms for scene in long.scenes[:-1]}) == 1
    assert all(scene.hold_ms < 6000 for scene in long.scenes)
    assert timing.build_timeline(video(6000, 6000, 6000), max_ms=10000).total_ms == 10000

    css = timing.timeline_css(plain)
    assert '.slide[data-scene="1"]{animation:c0-scene-1 8100ms linear 0ms 1 both}' in css
    assert "@keyframes c0-scene-0{0%{opacity:1}48.1481%{opacity:1}51.8519%,100%{opacity:0}}" in css


def png(
    color: tuple[int, int, int], size: tuple[int, int] = (20, 10), dot: tuple[int, int, int] | None = None
) -> bytes:
    image = Image.new("RGB", size, color)
    if dot is not None:
        image.putpixel((0, 0), dot)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def test_changed_share_counts_pixels_beyond_the_tolerance() -> None:
    base = png((10, 10, 10))
    assert timing.changed_share(base, base) == 0
    assert timing.changed_share(base, png((10, 10, 10), dot=(10, 10, 30))) == 1 / 200
    assert timing.changed_share(base, png((14, 10, 18)), tolerance=8) == 0
    assert timing.changed_share(base, png((14, 10, 19)), tolerance=8) == 1
    assert timing.changed_share(base, png((10, 10, 10), size=(20, 11))) == 1


def test_the_pdf_has_one_lossless_page_per_slide_in_order() -> None:
    pages = [png((200, 30, 30), (30, 40), dot=(1, 2, 3)), png((30, 200, 30), (60, 20))]
    reader = PdfReader(io.BytesIO(build_pdf(pages)))
    assert [(float(p.mediabox.width), float(p.mediabox.height)) for p in reader.pages] == [(30, 40), (60, 20)]
    first = reader.pages[0].images[0].image.convert("RGB")
    assert first.getpixel((0, 0)) == (1, 2, 3) and first.getpixel((5, 5)) == (200, 30, 30)
    assert reader.pages[1].images[0].image.convert("RGB").getpixel((0, 0)) == (30, 200, 30)
    with pytest.raises(RenderError):
        build_pdf([])
    with pytest.raises(RenderError):
        build_pdf([b"not a png"])


def test_exports_refuse_bad_input_and_say_what_to_install(tmp_path, settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(RenderError, match="no frames"):
        asyncio.run(export_mp4(tmp_path, 30, tmp_path / "out.mp4", pad_color="#101820"))
    (tmp_path / "frame_00000.png").write_bytes(png((1, 2, 3), (21, 10)))
    with pytest.raises(RenderError):
        asyncio.run(export_mp4(tmp_path, 30, tmp_path / "out.mp4", pad_color="red; rm -rf"))
    with pytest.raises(RenderError):
        asyncio.run(export_gif(tmp_path, 30, tmp_path / "out.gif", width=0, gif_fps=15))
    missing = tmp_path / "no-ffmpeg-here"
    monkeypatch.setattr(settings, "ffmpeg_path", missing)
    assert ffmpeg_path(settings) is None
    with pytest.raises(RenderError) as caught:
        asyncio.run(export_mp4(tmp_path, 30, tmp_path / "out.mp4", pad_color="#101820"))
    assert "ffmpeg" in (caught.value.hint or "") and not (tmp_path / "out.mp4").exists()


@pytest.mark.video
def test_tiny_odd_frames_are_padded_in_the_given_colour(tmp_path) -> None:  # type: ignore[no-untyped-def]
    frames = tmp_path / "frames"
    frames.mkdir()
    for index in range(6):
        (frames / f"frame_{index:05d}.png").write_bytes(png((40 * index, 90, 160), (65, 33)))
    info = asyncio.run(export_mp4(frames, 6, tmp_path / "out.mp4", pad_color="#C8702A"))
    assert (info.width, info.height, info.padded, info.frame_count, info.duration_ms) == (66, 34, True, 6, 1000)
    assert "right and bottom" in info.notes[0]
    even = tmp_path / "even"
    even.mkdir()
    for index in range(6):
        (even / f"frame_{index:05d}.png").write_bytes(png((40 * index, 90, 160), (64, 32)))
    info = asyncio.run(export_mp4(even, 6, tmp_path / "even.mp4", pad_color="#C8702A"))
    assert (info.width, info.height, info.padded, info.notes) == (64, 32, False, [])
    gif = asyncio.run(export_gif(even, 6, tmp_path / "even.gif", width=32, gif_fps=3))
    assert (gif.width, gif.height, gif.frame_count, gif.fps, gif.duration_ms) == (32, 16, 3, 3, 1000)
