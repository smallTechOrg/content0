"""``RenderEngine`` and ``RenderSession``: one headless browser per session. (Slice P1-C fills this in.)"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from pathlib import Path

from content0.config import Settings
from content0.contracts.brand import BrandBundle
from content0.contracts.render import RenderedStill, RenderedVideo
from content0.contracts.specs import CarouselSpec, ImageSpec, VideoSpec
from content0.errors import FontMissing, RenderError
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

__all__ = ["FontMissing", "RenderEngine", "RenderError", "RenderSession"]
_OWNER = "P1-C: render/engine.py"


class RenderSession:
    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str) -> RenderedStill:
        raise NotImplementedError(_OWNER)

    async def render_carousel(self, bundle: BrandBundle, spec: CarouselSpec,
                              size_key: str) -> list[RenderedStill]:
        raise NotImplementedError(_OWNER)

    async def render_video(self, bundle: BrandBundle, spec: VideoSpec, size_key: str, *,
                           workdir: Path) -> RenderedVideo:
        """Uses ``spec.motion.css`` when present and valid, else the preset; never raises for bad motion
        CSS."""
        raise NotImplementedError(_OWNER)


class RenderEngine:
    def __init__(self, settings: Settings, files: FileStore) -> None:
        self.settings = settings
        self.files = files

    def open(self, ctx: TenantContext) -> AbstractAsyncContextManager[RenderSession]:
        """One browser per session. Raises ``RenderError`` when the browser will not start."""
        raise NotImplementedError(_OWNER)
