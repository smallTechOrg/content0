"""Prompt to animation (Phase 3, P3-B): the page around a model-written stage, its checks, and frame capture.

Code owns everything that makes the result on-brand and safe: the canvas size, the ground colour, the brand's
fonts and colours (as CSS variables), the logo or wordmark and the footer where the anatomy puts them, the
margins (a clipped ``#stage`` inside them), a content security policy that lets no request out and allows
exactly two scripts by hash (the model's and the player), and one clock. The model writes only the stage: its
markup, CSS, and an optional ``frame(t)``.

The player drives every frame from a time ``t`` (ms): CSS animations are paused and set to ``t``, then
``frame(t)`` is called. Capture and the live preview use the same seek, so what is checked is what is shown.

Checks (``AnimationIssue.kind``): ``invalid`` (forbidden code, before any browser), ``script_error``,
``blocked_request``, ``no_motion``, ``not_looping`` (the frame at ``loop_ms`` differs from the frame at 0),
``blank``, ``off_palette`` (stage pixels that are not a brand colour or a blend of two), ``off_brand_font``,
``outside_safe_area`` (text outside the stage), ``text_overlap`` (text crossing a shape it is not inside),
``too_many_words`` (a warning).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import Size
from content0.contracts.specs import AnimationSpec
from content0.design.defaults import resolve_color_roles, resolve_text_role
from content0.render.document import (
    RENDER_ORIGIN,
    _font_faces,
    css_string,
    is_hex,
    logo_url,
    resolve_families,
    resolve_mode,
    resolve_size,
)

LOOP_TOLERANCE = 0.005          # share of stage pixels that may differ between t=0 and t=loop_ms
MOTION_MIN_SHARE = 0.002        # some pair of sampled frames must differ in at least this share of the stage
PALETTE_DISTANCE = 30.0         # RGB distance from the nearest blend of two brand colours
PALETTE_MAX_SHARE = 0.03        # share of stage pixels allowed off the brand's colours (anti-aliasing, glows)
BLANK_STDEV = 2.0
SAMPLES = (0.0, 0.2, 0.4, 0.6, 0.8)       # shares of the loop at which the stage is checked
MIN_SPAN = 0.35                 # the composition spans at least this share of the stage's area
MIN_VIDEO_MS = 6000              # A08: a loop shorter than this is repeated in the exported video
MAX_VIDEO_MS = 20000

_FORBIDDEN_JS: tuple[tuple[str, str], ...] = (
    (r"\bfetch\s*\(", "network requests (fetch)"), (r"XMLHttpRequest", "network requests (XMLHttpRequest)"),
    (r"WebSocket|EventSource|sendBeacon", "network connections"), (r"\bimport\s*\(", "dynamic imports"),
    (r"localStorage|sessionStorage|indexedDB|document\.cookie", "browser storage"),
    (r"\beval\s*\(|new\s+Function\b", "eval"), (r"setTimeout|setInterval", "timers (use frame(t))"),
    (r"requestAnimationFrame", "requestAnimationFrame (the player calls frame(t))"),
    (r"Date\.now|new\s+Date\b|performance\.now", "the clock (use the t given to frame(t))"),
    (r"Math\.random", "Math.random (every frame must follow from t alone; use a seeded function of t)"),
    (r"window\.(top|parent|opener)|document\.write|location\s*=|\.location\b", "page navigation"),
    (r"<\s*/?\s*script", "script tags"),
)
_FORBIDDEN_MARKUP: tuple[tuple[str, str], ...] = (
    (r"<\s*(script|style|iframe|object|embed|link|meta|base|form|input|video|audio)\b", "that tag"),
    (r"\son[a-z]+\s*=", "inline event handlers"), (r"javascript:", "script addresses"),
    (r"(src|href)\s*=\s*[\"']?\s*(https?:|//)", "outside addresses"),
)
_FORBIDDEN_CSS: tuple[tuple[str, str], ...] = (
    (r"@import", "@import"), (r"url\(\s*[\"']?\s*(https?:|//)", "outside addresses"),
    (r"position\s*:\s*fixed", "position: fixed (stay inside the stage)"), (r"<\s*/?\s*style", "style tags"),
    (r"expression\s*\(", "expression()"),
)


@dataclass
class AnimationIssue:
    kind: str
    message: str
    severity: str = "fail"          # "fail" | "warn"


@dataclass
class AnimationCheck:
    issues: list[AnimationIssue] = field(default_factory=list)
    words: int = 0
    measured: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not [issue for issue in self.issues if issue.severity == "fail"]


@dataclass
class AnimationRender:
    html: str
    check: AnimationCheck
    width: int
    height: int
    poster: bytes = b""
    frames_dir: Path | None = None
    frame_count: int = 0
    fps: int = 0
    duration_ms: int = 0


@dataclass(frozen=True)
class Stage:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class AnimationBrief:
    """What the model is told about the canvas, in its own words."""

    width: int
    height: int
    stage: Stage
    colors: dict[str, str]          # CSS variable name -> hex
    fonts: dict[str, str]           # CSS variable name -> family
    families: list[str]
    max_words: int | None


def _hash(source: str) -> str:
    return base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")


@lru_cache(maxsize=1)
def _player_template() -> str:
    return _PLAYER


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-") or "colour"


def stage_of(bundle: BrandBundle, size: Size) -> tuple[Stage, int, int]:
    """The stage box, and the heights kept for the logo band at the top and the footer band at the bottom."""
    design = bundle.design
    short = min(size.width, size.height)
    safe = design.margins.safe_px
    logo = design.region("logo")
    logo_h = max((logo.height_ratio or 0.05) * short, float(logo.min_height_px or 0)) if logo else 0.0
    band = round(logo_h + max(design.margins.gutter_px, short * 0.03)) if logo else 0
    footer = design.region("footer")
    foot = round(short * 0.05) if footer else 0
    top = safe + (band if logo and logo.slot == "top" else 0)
    bottom = safe + foot + (band if logo and logo.slot == "bottom" else 0)
    return Stage(x=safe, y=top, width=size.width - 2 * safe, height=max(1, size.height - top - bottom)), band, foot


def brief_of(bundle: BrandBundle, size_key: str, mode: str | None) -> AnimationBrief:
    design = bundle.design
    size = resolve_size(design, size_key)
    mode_key = resolve_mode(design, mode)
    stage, _band, _foot = stage_of(bundle, size)
    colors: dict[str, str] = {}
    for role, value in resolve_color_roles(design, mode_key).items():
        if is_hex(value):
            colors[f"--{role.replace('_', '-')}"] = value
    for color in design.palette:
        colors.setdefault(f"--c-{_slug(color.token or color.name)}", color.hex)
    families = resolve_families(bundle)
    fonts: dict[str, str] = {}
    for role in ("headline", "body", "label", "hero_number", "quote"):
        found = resolve_text_role(design, role)
        if found is not None and found.family:
            fonts[f"--font-{role.replace('_', '-')}"] = families.get(found.family, found.family)
    fonts.setdefault("--font-body", next(iter(fonts.values()), "sans-serif"))
    fonts.setdefault("--font-headline", fonts["--font-body"])
    return AnimationBrief(width=size.width, height=size.height, stage=stage, colors=colors, fonts=fonts,
                          families=sorted(set(fonts.values())), max_words=design.copy_rules.max_words)


def validate_animation(spec: AnimationSpec) -> list[AnimationIssue]:
    """Forbidden code, before the browser runs anything."""
    issues: list[AnimationIssue] = []
    for source, rules, where in ((spec.js, _FORBIDDEN_JS, "script"), (spec.html, _FORBIDDEN_MARKUP, "markup"),
                                 (spec.css, _FORBIDDEN_CSS, "CSS")):
        for pattern, what in rules:
            if re.search(pattern, source, flags=re.I):
                issues.append(AnimationIssue("invalid", f"The {where} uses {what}, which is not allowed."))
    if not spec.html.strip() and not spec.js.strip():
        issues.append(AnimationIssue("invalid", "There is nothing on the stage: give markup or a frame(t) script."))
    for prelude in re.findall(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", spec.css, flags=re.S)):
        head = prelude.strip()
        if not head or head.startswith("@") or re.fullmatch(r"(from|to|[\d.]+%)(\s*,\s*(from|to|[\d.]+%))*", head):
            continue
        for selector in head.split(","):
            if not selector.strip().startswith("#stage"):
                issues.append(AnimationIssue("invalid", f"The CSS selector \"{selector.strip()[:60]}\" must start "
                                                        "with #stage."))
                break
    return issues


def build_animation_page(bundle: BrandBundle, spec: AnimationSpec, size_key: str, mode: str | None) -> str:
    """The whole page: brand frame by code, the stage by the model, the player."""
    design = bundle.design
    size = resolve_size(design, size_key)
    mode_key = resolve_mode(design, mode)
    brief = brief_of(bundle, size_key, mode_key)
    stage, band, foot = stage_of(bundle, size)
    roles = resolve_color_roles(design, mode_key)
    ground, text = roles["ground"], roles["text"]       # required roles (REQUIRED_COLOR_ROLES)
    muted = roles.get("muted_text", text)
    families = resolve_families(bundle)
    faces = "".join(f'@font-face{{font-family:{face["family_css"]};src:url("{face["url"]}");'
                    f'font-weight:{face["weight"]};font-style:{face["style"]};font-display:block}}'
                    for face in _font_faces(bundle, families))
    variables = ";".join(f"{name}:{value}" for name, value in brief.colors.items())
    font_vars = ";".join(f"{name}:{css_string(value)}" for name, value in brief.fonts.items())
    short = min(size.width, size.height)
    safe = design.margins.safe_px

    chrome: list[str] = []
    logo_region = design.region("logo")
    if logo_region is not None:
        logo = bundle.logos.get(design.modes[mode_key].logo_ground) if mode_key in design.modes else None
        height = max((logo_region.height_ratio or 0.05) * short, float(logo_region.min_height_px or 0))
        top = safe if logo_region.slot == "top" else size.height - safe - height
        justify = {"left": "flex-start", "center": "center", "right": "flex-end"}.get(logo_region.align, "flex-start")
        if logo is not None:
            inner = f'<img src="{logo_url(logo.file_id)}" alt="" style="height:{height:.1f}px;width:auto">'
        else:
            name = " ".join(bundle.brand_name.split())
            inner = (f'<span style="font-family:var(--font-headline);font-weight:700;font-size:{height * 0.8:.1f}px;'
                     f'line-height:1;color:{text}">{_escape(name)}</span>')
        chrome.append(f'<div class="c0-logo" data-part="logo" style="top:{top:.1f}px;height:{height:.1f}px;'
                      f'justify-content:{justify}">{inner}</div>')
    footer_region = design.region("footer")
    footer_text = spec.footer.strip()      # only a source the animation names; no placeholder text
    if footer_region is not None and footer_text:
        align = footer_region.align if footer_region.align in ("left", "center", "right") else "left"
        chrome.append(f'<div class="c0-footer" data-part="footer" style="bottom:{safe}px;height:{foot}px;'
                      f'text-align:{align};font-size:{max(12.0, short * 0.018):.1f}px;color:{muted}">'
                      f'{_escape(footer_text)}</div>')
    del band

    player = _player_template().replace("__LOOP__", str(int(spec.loop_ms))).replace("__SPEED__", f"{spec.speed:g}")
    scripts = [_hash(player)]
    if spec.js.strip():
        scripts.append(_hash(spec.js))
    csp = ("default-src 'none'; img-src data: " + RENDER_ORIGIN + "; font-src data: " + RENDER_ORIGIN
           + "; style-src 'unsafe-inline'; script-src " + " ".join(f"'sha256-{item}'" for item in scripts)
           + "; base-uri 'none'; form-action 'none'")
    base_css = (
        f"{faces}:root{{{variables};{font_vars};--stage-w:{stage.width}px;--stage-h:{stage.height}px}}"
        f"html,body{{margin:0;padding:0;width:{size.width}px;height:{size.height}px;overflow:hidden;"
        f"background:{ground};color:{text};font-family:var(--font-body)}}"
        f"#stage{{position:absolute;left:{stage.x}px;top:{stage.y}px;width:{stage.width}px;height:{stage.height}px;"
        f"overflow:hidden;contain:paint;color:{text};font-family:var(--font-body)}}"
        f".c0-logo{{position:absolute;left:{safe}px;right:{safe}px;display:flex;align-items:center}}"
        f".c0-footer{{position:absolute;left:{safe}px;right:{safe}px;display:block;line-height:{foot}px;"
        f"font-family:var(--font-body);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}"
        "*,*::before,*::after{animation-play-state:paused!important}"
    )
    model_js = f"<script>{spec.js}</script>\n" if spec.js.strip() else ""
    return (
        f'<!doctype html>\n<html lang="{_escape(bundle.profile.language or "en")}" data-kind="animation" '
        f'data-mode="{_escape(mode_key)}" data-size="{_escape(size.key)}">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">\n'
        f'<title>{_escape(spec.title or bundle.brand_name)}</title>\n<style id="base">{base_css}</style>\n'
        f'<style id="model">{spec.css}</style>\n</head>\n<body>\n'
        f'<div id="stage">{spec.html}</div>\n{"".join(chrome)}\n{model_js}<script>{player}</script>\n</body>\n</html>\n'
    )


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


# The player: one clock for capture and the live preview. Written by code, allowed by its hash.
_PLAYER = """(() => {
  const LOOP = __LOOP__, SPEED = __SPEED__;
  const root = document.documentElement;
  let list = null;
  const seek = (t) => {
    if (!list) list = document.getAnimations();
    for (const a of list) { a.pause(); a.currentTime = t; }
    if (typeof window.frame === "function") {
      try { window.frame(t); } catch (error) { console.error("frame(t) failed: " + (error && error.message || error)); }
    }
  };
  window.__c0seek = seek;
  window.__c0loop = LOOP;
  const ready = () => {
    seek(0);
    root.setAttribute("data-ready", "1");
    if (window.__c0paused) return;
    const start = performance.now();
    const tick = () => { seek((performance.now() - start) * SPEED); requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  };
  (document.fonts ? document.fonts.ready : Promise.resolve()).then(ready, ready);
})();"""


# Every visible text node in the stage: its font, whether it sits inside the stage, how many words.
MEASURE_JS = """() => {
  const stage = document.getElementById("stage");
  const box = stage.getBoundingClientRect();
  const out = { fonts: [], outside: [], overlaps: [], words: 0, texts: 0 };
  // painted shapes that hold no text: a text may not cross one unless it sits inside it
  const shapes = [];
  for (const el of stage.querySelectorAll("*")) {
    if ((el.textContent || "").trim()) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.display === "none" || parseFloat(cs.opacity || "1") < 0.05) continue;
    const painted = (cs.backgroundColor && !/rgba\(.*,\s*0\)$|transparent/.test(cs.backgroundColor))
      || (el instanceof SVGGraphicsElement && !(el instanceof SVGSVGElement) && !(el instanceof SVGGElement))
      || el instanceof HTMLCanvasElement;
    if (!painted) continue;
    const r = el.getBoundingClientRect();
    if (r.width >= 2 && r.height >= 2) shapes.push({ el, r });
  }
  const walker = document.createTreeWalker(stage, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const text = (node.textContent || "").trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.display === "none") continue;
    let opacity = 1;
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      opacity *= parseFloat(getComputedStyle(e).opacity || "1");
    }
    if (opacity < 0.05) continue;
    out.texts += 1;
    out.words += text.split(/\\s+/).length;
    out.fonts.push(cs.fontFamily);
    const range = document.createRange();
    range.selectNodeContents(node);
    let crossed = false;
    for (const r of range.getClientRects()) {
      if (r.width < 1 || r.height < 1) continue;
      if (r.left < box.left - 1 || r.top < box.top - 1 || r.right > box.right + 1 || r.bottom > box.bottom + 1) {
        out.outside.push(text.slice(0, 50));
        break;
      }
      for (const s of shapes) {
        if (crossed || s.el.contains(el) || el.contains(s.el)) continue;
        const w = Math.min(r.right, s.r.right) - Math.max(r.left, s.r.left);
        const h = Math.min(r.bottom, s.r.bottom) - Math.max(r.top, s.r.top);
        if (w > 3 && h > 3) { out.overlaps.push(text.slice(0, 50)); crossed = true; }
      }
    }
  }
  // how much of the stage the composition spans (the union of every visible text and shape)
  let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
  const grow = (x) => {
    l = Math.min(l, x.left); t = Math.min(t, x.top); r = Math.max(r, x.right); b = Math.max(b, x.bottom);
  };
  for (const s of shapes) grow(s.r);
  const all = document.createTreeWalker(stage, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = all.nextNode())) {
    if (!(n.textContent || "").trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    for (const x of range.getClientRects()) if (x.width >= 1 && x.height >= 1) grow(x);
  }
  const area = (Math.min(r, box.right) - Math.max(l, box.left)) * (Math.min(b, box.bottom) - Math.max(t, box.top));
  out.span = r > l && b > t ? area / (box.width * box.height) : 0;
  return out;
}"""


def first_family(css_family: str) -> str:
    return css_family.split(",")[0].strip().strip("\"'").strip()


def _rgb(hex_value: str) -> tuple[int, int, int]:
    value = hex_value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _segment_distance(p: tuple[int, int, int], a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ap = (p[0] - a[0], p[1] - a[1], p[2] - a[2])
    length = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2
    t = 0.0 if length == 0 else max(0.0, min(1.0, (ap[0] * ab[0] + ap[1] * ab[1] + ap[2] * ab[2]) / length))
    q = (a[0] + t * ab[0] - p[0], a[1] + t * ab[1] - p[1], a[2] + t * ab[2] - p[2])
    return math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)


def off_palette_share(png: bytes, stage: Stage, colors: list[str]) -> float:
    """Share of the stage's pixels that are neither a brand colour nor a blend of two brand colours (what
    opacity, anti-aliasing and gradients between brand colours produce)."""
    image = Image.open(io.BytesIO(png)).convert("RGB").crop(
        (stage.x, stage.y, stage.x + stage.width, stage.y + stage.height))
    scale = min(1.0, 160 / max(1, image.width))
    small = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.NEAREST)
    counted = small.getcolors(maxcolors=small.width * small.height) or []
    points = sorted({_rgb(color) for color in colors if is_hex(color)})
    pairs = [(a, b) for index, a in enumerate(points) for b in points[index:]]
    total = sum(count for count, _ in counted) or 1
    off = 0
    for count, pixel in counted:
        if min((_segment_distance(pixel, a, b) for a, b in pairs), default=0.0) > PALETTE_DISTANCE:
            off += count
    return off / total


def stage_stdev(png: bytes, stage: Stage) -> float:
    image = Image.open(io.BytesIO(png)).convert("L").crop(
        (stage.x, stage.y, stage.x + stage.width, stage.y + stage.height))
    return float(ImageStat.Stat(image).stddev[0])


def stage_changed(a_png: bytes, b_png: bytes, stage: Stage, tolerance: int = 8) -> float:
    from content0.render.video import changed_share

    def crop(png: bytes) -> bytes:
        out = io.BytesIO()
        Image.open(io.BytesIO(png)).convert("RGB").crop(
            (stage.x, stage.y, stage.x + stage.width, stage.y + stage.height)).save(out, "PNG")
        return out.getvalue()

    return changed_share(crop(a_png), crop(b_png), tolerance)


def video_length_ms(loop_ms: int) -> int:
    """Whole loops, at least six seconds, at most twenty (A08)."""
    loops = max(1, math.ceil(MIN_VIDEO_MS / loop_ms))
    while loops > 1 and loops * loop_ms > MAX_VIDEO_MS:
        loops -= 1
    return loops * loop_ms


def describe(issues: list[AnimationIssue]) -> str:
    return "\n".join(f"{number}. [{issue.kind}] {issue.message}" for number, issue in enumerate(issues, start=1))


def brief_text(brief: AnimationBrief) -> str:
    """The canvas as the prompt describes it."""
    return json.dumps({
        "canvas_px": [brief.width, brief.height],
        "stage_px": [brief.stage.width, brief.stage.height],
        "colours": brief.colors,
        "fonts": brief.fonts,
        "max_words_on_screen": brief.max_words,
    }, indent=1)
