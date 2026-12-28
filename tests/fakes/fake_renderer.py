"""``FakeRenderer``: a ``RenderEnginePort`` with no browser.

It "renders" a slide as a PNG of the right size in the mode's ground colour and a ``DomReport`` built from
the spec, good enough for the copy rules of preflight (``canvas_size``, ``max_words``, ``question_marks``,
``numbers_match``, ``headline``, ``text_fits``, ``visual_allowed``). A headline wraps every
``chars_per_line`` characters, so a long headline runs over the line limit exactly as a real one would.

    renderer = FakeRenderer()
    wiring.engine = renderer            # then reset_deps(wiring)
    renderer.calls                      # ("image" | "carousel" | "video", size_key, mode)
    renderer.error = FontMissing("X")   # every render raises it
    renderer.open_error = RenderError() # the browser will not start
    renderer.motion_ok = lambda css: False   # model-written motion never passes its check

``install_fake_video_export(monkeypatch)`` replaces ffmpeg in ``content0.agent.rendering``.
"""

from __future__ import annotations

import io
import math
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from content0.contracts.brand import BrandBundle
from content0.contracts.render import (
    Box,
    DomReport,
    ExportInfo,
    HighlightRun,
    MotionCheck,
    MotionIssue,
    RenderedStill,
    RenderedVideo,
    TextLayer,
)
from content0.contracts.specs import CarouselSpec, ImageSpec, SlideSpec, VideoSpec
from content0.design.defaults import resolve_color_roles
from content0.preflight.text import footer_text, visual_texts
from content0.render.motion import motion_parts, validate_motion_css
from content0.render.video import build_timeline
from content0.tenancy.context import TenantContext

_VISUAL_PARTS = {"hero_number": "value", "stat_rows": "stat_caption", "compare_bars": "bar_label",
                 "ranked_bars": "bar_label", "steps": "step_title", "quote": "quote"}


def _png(width: int, height: int, color: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color or "#000000").save(buffer, "PNG", compress_level=1)
    return buffer.getvalue()


@dataclass
class FakeRenderer:
    chars_per_line: int = 22
    overflow_chars: int = 200
    error: Exception | None = None
    open_error: Exception | None = None
    motion_ok: Callable[[str], bool] = lambda css: True
    calls: list[tuple[str, str, str | None]] = field(default_factory=list)
    specs: list[Any] = field(default_factory=list)
    sessions: int = 0
    tenants: list[str] = field(default_factory=list)

    def open(self, ctx: TenantContext) -> AbstractAsyncContextManager[FakeSession]:
        return self._open(ctx)

    @asynccontextmanager
    async def _open(self, ctx: TenantContext) -> AsyncIterator[FakeSession]:
        if self.open_error is not None:
            raise self.open_error
        self.sessions += 1
        self.tenants.append(ctx.tenant)
        yield FakeSession(self)

    def count(self, kind: str) -> int:
        return sum(1 for call in self.calls if call[0] == kind)


class FakeSession:
    def __init__(self, renderer: FakeRenderer) -> None:
        self.renderer = renderer

    def _mode(self, bundle: BrandBundle, mode: str | None) -> str:
        design = bundle.design
        if mode and mode in design.modes:
            return mode
        return design.default_mode if design.default_mode in design.modes else next(iter(design.modes))

    def _still(self, bundle: BrandBundle, slide: SlideSpec, size_key: str, mode: str | None,
               scene: int = 0) -> RenderedStill:
        if self.renderer.error is not None:
            raise self.renderer.error
        design = bundle.design
        size = design.size(size_key)
        assert size is not None, size_key
        used = self._mode(bundle, mode)
        roles = resolve_color_roles(design, used)
        margin = design.margins.safe_px
        family = design.fonts.families[0] if design.fonts.families else "fake"
        texts: list[TextLayer] = []
        cursor = float(margin)

        def layer(part: str, role: str, text: str, *, lines: int = 1, runs: list[HighlightRun] | None = None) -> None:
            nonlocal cursor
            height = 40.0 * lines
            texts.append(TextLayer(
                part=part, text_role=role, text=text, scene=scene, font_family=family, font_weight=400,
                font_loaded=True, font_size_px=32, letter_spacing_em=0, text_transform="none",
                color=roles.get("text", ""), highlight_runs=runs or [],
                box=Box(x=margin, y=cursor, w=size.width - 2 * margin, h=height), lines=lines,
                overflow=len(text) > self.renderer.overflow_chars))
            cursor += height + 4

        if slide.series_label and design.region("series_label") is not None:
            layer("series_label", "label", slide.series_label)
        lines = max(1, math.ceil(len(slide.headline) / self.renderer.chars_per_line))
        layer("headline", "headline", slide.headline, lines=lines,
              runs=[HighlightRun(text=phrase, color=roles.get("highlight", "")) for phrase in slide.highlight])
        for text in visual_texts(slide.visual):
            layer(_VISUAL_PARTS[slide.visual.type], "body", text)
        footer = footer_text(design, slide)
        if footer:
            layer("footer", "footer", footer)
        dom = DomReport(width=size.width, height=size.height, background=roles.get("ground", ""), mode=used,
                        size_key=size_key, texts=texts)
        return RenderedStill(png=_png(size.width, size.height, roles.get("ground", "")), html="<html>fake</html>",
                             dom=dom)

    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str, *,
                           mode: str | None = None) -> RenderedStill:
        self.renderer.calls.append(("image", size_key, mode))
        self.renderer.specs.append(spec.model_copy(deep=True))
        return self._still(bundle, spec, size_key, mode)

    async def render_carousel(self, bundle: BrandBundle, spec: CarouselSpec, size_key: str, *,
                              mode: str | None = None) -> list[RenderedStill]:
        self.renderer.calls.append(("carousel", size_key, mode))
        self.renderer.specs.append(spec.model_copy(deep=True))
        return [self._still(bundle, slide, size_key, mode) for slide in spec.slides]

    async def render_video(self, bundle: BrandBundle, spec: VideoSpec, size_key: str, *, workdir: Path,
                           mode: str | None = None) -> RenderedVideo:
        self.renderer.calls.append(("video", size_key, mode))
        self.renderer.specs.append(spec.model_copy(deep=True))
        holds = [self._still(bundle, scene.slide, size_key, mode, scene=index)
                 for index, scene in enumerate(spec.scenes)]
        issues: list[MotionIssue] = []
        source = "preset"
        css = spec.motion.css.strip() if spec.motion.source == "llm" else ""
        if css:
            issues = validate_motion_css(css, motion_parts(spec))
            if not issues:
                source = "llm"
                if not self.renderer.motion_ok(css):
                    issues = [MotionIssue(kind="static", message="Scene 0 shows no motion: its first frame is "
                                                                 "the same picture as its composed frame.")]
        frames = Path(workdir) / "frames"
        frames.mkdir(parents=True, exist_ok=True)
        for index in range(2):
            (frames / f"frame_{index:05d}.png").write_bytes(_png(8, 8, "#000000"))
        timeline = build_timeline(spec)
        return RenderedVideo(html="<html>fake video</html>", frames_dir=frames, frame_count=2, fps=30,
                             duration_ms=timeline.total_ms, scene_holds=holds,
                             check=MotionCheck(ok=not issues, issues=issues), motion_source=source)  # type: ignore[arg-type]


def install_fake_video_export(monkeypatch: Any, *, padded: bool = False) -> list[str]:
    """Replace ffmpeg in the pipeline: files are written with marker bytes. Returns the list of exports made."""
    from content0.agent import rendering

    made: list[str] = []

    async def export_mp4(frames_dir: Path, fps: int, out: Path, *, pad_color: str) -> ExportInfo:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-mp4")
        made.append("mp4")
        notes = ["Padded by one pixel on the bottom in the ground colour."] if padded else []
        return ExportInfo(path=out, bytes=8, width=1080, height=1350, duration_ms=6000, fps=fps, frame_count=180,
                          padded=padded, notes=notes)

    async def export_gif(frames_dir: Path, fps: int, out: Path, *, width: int, gif_fps: int) -> ExportInfo:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-gif")
        made.append("gif")
        return ExportInfo(path=out, bytes=8, width=width, height=675, duration_ms=6000, fps=gif_fps, frame_count=90)

    monkeypatch.setattr(rendering, "export_mp4", export_mp4)
    monkeypatch.setattr(rendering, "export_gif", export_gif)
    monkeypatch.setattr(rendering, "video_available", lambda run: True)
    return made
