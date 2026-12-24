"""What the renderer returns: the measured page (DomReport), stills and videos; and its ports."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from content0.contracts.base import Contract
from content0.contracts.specs import CarouselSpec, ImageSpec, VideoSpec

if TYPE_CHECKING:
    from content0.contracts.brand import BrandBundle
    from content0.tenancy.context import TenantContext


class Box(Contract):
    x: float
    y: float
    w: float
    h: float


class HighlightRun(Contract):
    text: str
    color: str                       # "#RRGGBB"


class TextLayer(Contract):
    part: str
    text_role: str
    text: str
    scene: int = 0
    font_family: str
    font_weight: int
    font_loaded: bool
    font_size_px: float
    letter_spacing_em: float
    text_transform: str
    color: str                       # "#RRGGBB"
    highlight_runs: list[HighlightRun] = []
    box: Box
    lines: int
    overflow: bool


class ShapeLayer(Contract):
    part: str
    role: str
    fill: str | None
    stroke: str | None
    stroke_width: float
    radius: float
    box: Box
    scene: int = 0


class ImageLayer(Contract):
    part: str
    file_id: str
    box: Box
    natural_ratio: float
    scene: int = 0


class DomReport(Contract):
    width: int
    height: int
    background: str
    mode: str
    size_key: str
    texts: list[TextLayer] = []
    shapes: list[ShapeLayer] = []
    images: list[ImageLayer] = []
    effects: list[str] = []          # "gradient" | "shadow" | "outline" | "photo" found in computed styles
    blocked_requests: list[str] = []
    console_errors: list[str] = []


class RenderedStill(Contract):
    png: bytes
    html: str
    dom: DomReport


class MotionIssue(Contract):
    kind: Literal["invalid_css", "console_error", "static", "final_state_differs", "timeout"]
    message: str


class MotionCheck(Contract):
    ok: bool
    issues: list[MotionIssue] = []


class RenderedVideo(Contract):
    html: str
    frames_dir: Path
    frame_count: int
    fps: int
    duration_ms: int
    scene_holds: list[RenderedStill]     # the fully composed frame of each scene
    check: MotionCheck
    motion_source: Literal["llm", "preset", "brand"]


class OutlinePart(Contract):
    part: str                            # data-part value
    kind: Literal["text", "number", "bar", "dot_row", "rule", "card", "logo"]
    items: int = 0                       # number of data-item children (rows, bars, dots, steps)


class SceneOutline(Contract):
    """What the motion prompt is told about one scene."""

    scene: int
    start_ms: int
    hold_ms: int
    parts: list[OutlinePart]


class ExportInfo(Contract):
    path: Path
    bytes: int
    width: int
    height: int
    duration_ms: int = 0
    fps: int = 0
    frame_count: int = 0
    padded: bool = False                 # one pixel of padding was added for an odd dimension (A09)
    notes: list[str] = []


class RenderSessionPort(Protocol):
    """One open browser. ``render/engine.py :: RenderSession`` and ``tests/fakes/fake_renderer.py``."""

    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str) -> RenderedStill: ...

    async def render_carousel(self, bundle: BrandBundle, spec: CarouselSpec,
                              size_key: str) -> list[RenderedStill]: ...

    async def render_video(self, bundle: BrandBundle, spec: VideoSpec, size_key: str, *,
                           workdir: Path) -> RenderedVideo: ...


class RenderEnginePort(Protocol):
    def open(self, ctx: TenantContext) -> AbstractAsyncContextManager[RenderSessionPort]: ...
