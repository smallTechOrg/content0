"""The motion allow-list, the preset and the scene outline."""

from __future__ import annotations

import pytest

from content0.contracts.specs import VideoSpec
from content0.render.motion import MAX_CSS_BYTES, motion_parts, preset_motion, scene_outline, validate_motion_css
from content0.render.video import INTRO_MS, build_timeline
from tests.support.design_fixtures import bundle

PARTS = ["logo", "series_label", "headline", "footer", "value", "caption", "bar"]
KEYFRAMES = "@keyframes rise { from { opacity: 0; transform: translateY(20px) } to { opacity: 1; transform: none } }\n"


def rule(body: str, selector: str = '[data-scene="0"] [data-part="headline"]') -> str:
    return KEYFRAMES + selector + " { " + body + " }"


GOOD = "animation: rise 500ms ease-out calc(var(--t0) + 200ms) 1 both"


def messages(css: str) -> list[str]:
    issues = validate_motion_css(css, PARTS)
    assert all(issue.kind == "invalid_css" for issue in issues)
    return [issue.message for issue in issues]


@pytest.mark.parametrize("css", [
    rule(GOOD),
    rule(GOOD, '[data-scene="2"] [data-part="bar"][data-item="3"]'),
    rule(GOOD, "[data-scene='0'] [data-part='bar']:nth-child(2)"),
    rule(GOOD, '[data-scene="0"] [data-part="logo"], [data-scene="0"] [data-part="footer"]'),
    rule("animation: rise 0.5s cubic-bezier(0.2, 0.7, 0.2, 1) calc(var(--t0) + 0.9s) both"),
    rule("animation-name: rise; animation-duration: 400ms; animation-delay: calc(var(--t0) + 100ms); "
         "animation-fill-mode: both; animation-iteration-count: 1; animation-timing-function: ease"),
    rule("opacity: 0; transform: scaleX(0); transform-origin: left center; clip-path: inset(0 100% 0 0); " + GOOD),
    "/* a comment */\n" + rule(GOOD),
    KEYFRAMES + "@keyframes wipe { 0% { clip-path: inset(0 100% 0 0) } 60%, 100% { clip-path: inset(0 0 0 0) } }\n"
    '[data-scene="0"] [data-part="value"] { animation: wipe 600ms linear calc(var(--t0) + 800ms) 1 both }',
])
def test_motion_inside_the_allow_list_passes(css: str) -> None:
    assert messages(css) == []


@pytest.mark.parametrize(("css", "needle"), [
    ("", "empty"),
    (rule(GOOD) + " " * MAX_CSS_BYTES, "larger than 8 KB"),
    (rule(GOOD) + '@import "x.css";', "@import"),
    (rule("background: url(https://x.test/a.png); " + GOOD), "url("),
    (rule("opacity: 0 !important; " + GOOD), "!important"),
    (rule(GOOD, '[data-scene="0"] [data-part="headline"]::after') + rule("content: 'x'"), "selector"),
    (rule(GOOD) + "@media (min-width: 1px) { a { opacity: 0 } }", "@media"),
    (rule(GOOD) + "@font-face { font-family: x }", "@font-face"),
    (rule(GOOD, "body"), "selector"),
    (rule(GOOD, ".slide"), "selector"),
    (rule(GOOD, '[data-scene="0"]'), "selector"),
    (rule(GOOD, '[data-scene="0"] [data-part="headline"] span'), "selector"),
    (rule(GOOD, '[data-scene="0"] [data-part="nonsense"]'), "does not have"),
    (rule("color: red; " + GOOD), "color is not allowed"),
    (rule("font-size: 90px; " + GOOD), "font-size is not allowed"),
    (rule("position: absolute; left: 0; " + GOOD), "position is not allowed"),
    (rule("content: 'x'; " + GOOD), "content is not allowed"),
    (rule("opacity: var(--secret); " + GOOD), "--secret"),
    (rule("animation: rise 500ms ease-out 200ms 1 both"), "calc(var(--t0)"),
    (rule("animation: rise 500ms ease-out 1 both"), "needs a delay"),
    (rule("animation: rise 500ms ease-out calc(var(--other) + 200ms) 1 both"), "calc(var(--t0)"),
    (rule("animation: rise 500ms ease-out calc(var(--t0) + 200ms) 1 forwards"), "fill mode must be both"),
    (rule("animation: rise 500ms ease-out calc(var(--t0) + 200ms) 1"), "fill mode must be both"),
    (rule("animation: rise 500ms ease-out calc(var(--t0) + 200ms) infinite both"), "exactly once"),
    (rule("animation: rise 500ms ease-out calc(var(--t0) + 200ms) 3 both"), "exactly once"),
    (rule("animation: rise 500ms ease-out calc(var(--t0) + 200ms) 1 both reverse"), "direction"),
    (rule("animation: rise 900ms ease-out calc(var(--t0) + 600ms) 1 both"), "intro window"),
    (rule("animation: rise 2s ease-out calc(var(--t0) + 0ms) 1 both"), "intro window"),
    (rule("animation-name: rise; animation-delay: calc(var(--t0) + 1ms); animation-fill-mode: both"), "duration"),
    ("@keyframes bad { from { color: red } to { opacity: 1 } }\n" + rule(GOOD), "color is not allowed in keyframes"),
    ("@keyframes bad { from { width: 0 } to { width: 100% } }\n" + rule(GOOD), "width is not allowed in keyframes"),
    ("@keyframes bad { start { opacity: 0 } }\n" + rule(GOOD), "keyframe step"),
    ("@keyframes bad { from { opacity: var(--t0) } }\n" + rule(GOOD), "variables are not allowed"),
    (rule(GOOD) + " }", "closing brace"),
    (rule(GOOD)[:-1], "not closed"),
    (rule(GOOD) + "</style><script>alert(1)</script>", "markup"),
    (rule("transform: translate\\58 (1px); " + GOOD), "backslash"),
    (KEYFRAMES, "no animation rule"),
])
def test_motion_outside_the_allow_list_is_refused_and_says_why(css: str, needle: str) -> None:
    found = messages(css)
    assert found and any(needle in message for message in found), found


def test_the_same_css_always_gives_the_same_issues() -> None:
    css = rule("color: red; animation: rise 5s linear 1s infinite")
    assert validate_motion_css(css, PARTS) == validate_motion_css(css, PARTS)
    assert len(validate_motion_css(css, PARTS)) >= 4


def slide(visual: dict, label: str = "Notes", source: str | None = "Survey") -> dict:
    return {"series_label": label, "headline": "A headline", "highlight": [], "visual": visual,
            "footer": {"source": source, "basis": None}}


VISUALS = [
    {"type": "hero_number", "value": "68%", "caption": "of teams"},
    {"type": "stat_rows", "rows": [{"value": f"{n}%", "percent": n, "caption": "c"} for n in (10, 20, 30, 40, 50, 60)]},
    {"type": "compare_bars", "bars": [{"label": "a", "value_text": "1", "value": 1},
                                      {"label": "b", "value_text": "2", "value": 2}], "axis_label": "axis"},
    {"type": "ranked_bars", "bars": [{"label": str(n), "value_text": str(n), "value": n} for n in range(12)]},
    {"type": "steps", "steps": [{"title": f"s{n}", "detail": "d"} for n in range(10)]},
]


def test_the_preset_passes_the_allow_list_for_every_visual_and_stays_inside_the_intro() -> None:
    spec = VideoSpec.model_validate({"scenes": [{"slide": slide(v)} for v in VISUALS]})
    css = preset_motion(spec)
    assert validate_motion_css(css, motion_parts(spec), max_bytes=64 * 1024) == []
    assert css == preset_motion(spec), "deterministic"
    for scene in range(5):
        assert f'[data-scene="{scene}"] [data-part="headline"]' in css
    assert '[data-scene="3"] [data-part="bar"][data-item="12"]' in css
    assert '[data-part="bar"][data-item="13"]' not in css

    quote = VideoSpec.model_validate({"scenes": [{"slide": slide({"type": "quote", "text": "q", "attribution": "a"})}]})
    assert validate_motion_css(preset_motion(quote), motion_parts(quote)) == []
    assert "quote_mark" in preset_motion(quote)


def test_the_outline_lists_the_parts_of_each_scene_with_its_start() -> None:
    spec = VideoSpec.model_validate({"scenes": [
        {"slide": slide(VISUALS[0]), "hold_ms": 2000},
        {"slide": slide(VISUALS[3], label="", source=None), "hold_ms": 3000}]})
    outline = scene_outline(bundle(), spec, "linkedin_portrait")
    timeline = build_timeline(spec)
    assert [(o.scene, o.start_ms, o.hold_ms) for o in outline] == [(0, 0, 2000), (1, INTRO_MS + 2000 + 300, 3000)]
    assert outline[1].start_ms == timeline.scenes[1].start_ms
    assert [(p.part, p.kind, p.items) for p in outline[0].parts] == [
        ("logo", "logo", 0), ("series_label", "text", 0), ("headline", "text", 0), ("value", "number", 0),
        ("caption", "text", 0), ("footer", "text", 0)]
    second = [(p.part, p.kind, p.items) for p in outline[1].parts]
    assert ("series_label", "text", 0) not in second, "an empty label is not on the page"
    assert ("bar", "bar", 12) in second and ("bar_value", "number", 12) in second
    assert second[-1] == ("footer", "text", 0), "the missing-source wording is still a footer"
    every_part = {p.part for o in outline for p in o.parts}
    assert every_part <= set(motion_parts(spec))
