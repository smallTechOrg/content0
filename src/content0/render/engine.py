"""``RenderEngine`` and ``RenderSession``: one headless browser per session. (Slice P1-C.)

Pages are offline. Every request is intercepted: the page itself, ``/font/<file_id>`` and ``/logo/<file_id>``
on ``https://render.invalid`` are answered (fonts and logos from the tenant's ``FileStore``, and only the
files the bundle names); anything else is aborted and listed in ``DomReport.blocked_requests``.

The mode is ``mode=`` when given, else the design system's ``default_mode``, else its first mode.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from content0.config import Settings
from content0.contracts.brand import BrandBundle
from content0.contracts.render import DomReport, MotionCheck, MotionIssue, RenderedStill, RenderedVideo
from content0.contracts.specs import AnimationSpec, CarouselSpec, ImageSpec, SlideSpec, VideoSpec
from content0.errors import FontMissing, RenderError
from content0.render import video as timing
from content0.render.animation import AnimationRender
from content0.render.document import (
    PAGE_URL,
    RENDER_ORIGIN,
    VideoPlan,
    build_page,
    collect_script,
    resolve_families,
    resolve_mode,
    resolve_size,
    used_file_ids,
)
from content0.render.motion import motion_parts, preset_motion, validate_motion_css
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

__all__ = ["FontMissing", "RenderEngine", "RenderError", "RenderSession"]
log = logging.getLogger(__name__)

_LAUNCH_ARGS = ["--force-color-profile=srgb", "--hide-scrollbars", "--disable-lcd-text",
                "--font-render-hinting=none", "--disable-extensions", "--mute-audio"]
_LOGO_MIMES = {"svg": "image/svg+xml", "png": "image/png"}
_READY_JS = "document.documentElement.getAttribute('data-ready') === '1'"
_IMAGES_JS = """() => Promise.all(Array.from(document.images).map((img) =>
  img.complete ? null : new Promise((done) => { img.onload = img.onerror = () => done(null); })))"""


_PAUSE_JS = """(() => {
  window.__c0paused = true;
  const sheet = new CSSStyleSheet();
  sheet.replaceSync('*, *::before, *::after { animation-play-state: paused !important; }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
})();"""


class _Page:
    """One loaded page with its issue lists."""

    def __init__(self, context: Any, page: Any, html: str, blocked: list[str], errors: list[str]) -> None:
        self.context = context
        self.page = page
        self.html = html
        self.blocked = blocked
        self.errors = errors
        self._cdp: Any = None

    async def collect(self) -> dict[str, Any]:
        return await self.page.evaluate(collect_script())

    async def shot(self, width: int, height: int, *, fast: bool = False) -> bytes:
        if fast:
            try:
                if self._cdp is None:
                    self._cdp = await self.context.new_cdp_session(self.page)
                result = await self._cdp.send("Page.captureScreenshot", {
                    "format": "png", "optimizeForSpeed": True, "captureBeyondViewport": False,
                    "clip": {"x": 0, "y": 0, "width": width, "height": height, "scale": 1}})
                return base64.b64decode(result["data"])
            except Exception:  # noqa: BLE001  (fall back to the ordinary screenshot)
                log.debug("fast capture failed; using the ordinary screenshot", exc_info=True)
        return await self.page.screenshot(type="png", clip={"x": 0, "y": 0, "width": width, "height": height},
                                          animations="allow", caret="hide", scale="css")

    async def close(self) -> None:
        try:
            await self.context.close()
        except Exception:  # noqa: BLE001
            log.debug("closing a render context failed", exc_info=True)


class RenderSession:
    def __init__(self, browser: Any, settings: Settings, files: FileStore, ctx: TenantContext) -> None:
        self._browser = browser
        self._settings = settings
        self._files = files
        self._ctx = ctx
        self._bytes: dict[str, bytes | None] = {}

    # ------------------------------------------------------------------ public

    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str, *,
                           mode: str | None = None) -> RenderedStill:
        return await self._still(bundle, spec, size_key, mode, page=None)

    async def render_carousel(self, bundle: BrandBundle, spec: CarouselSpec, size_key: str, *,
                              mode: str | None = None) -> list[RenderedStill]:
        total = len(spec.slides)
        return [await self._still(bundle, slide, size_key, mode, page=(number, total))
                for number, slide in enumerate(spec.slides, start=1)]

    async def render_video(self, bundle: BrandBundle, spec: VideoSpec, size_key: str, *, workdir: Path,
                           mode: str | None = None) -> RenderedVideo:
        """Uses ``spec.motion.css`` when present and valid, else the preset; never raises for bad motion
        CSS. Frames are written to ``workdir/frames`` as ``frame_00000.png`` …"""
        size = resolve_size(bundle.design, size_key)
        fps = int(self._settings.video_fps)
        timeline = timing.build_timeline(spec, max_ms=int(self._settings.video_max_seconds * 1000))
        issues: list[MotionIssue] = []
        css = spec.motion.css.strip() if spec.motion.source == "llm" else ""
        source = "llm"
        if css:
            issues = validate_motion_css(css, motion_parts(spec))
        tokens = bundle.design.motion
        if not css or issues:
            css, source = preset_motion(spec, tokens), "brand" if spec.motion.source == "brand" else "preset"
        slides = [scene.slide for scene in spec.scenes]
        speed = float(spec.speed or 1.0)
        html = build_page(bundle, slides, size_key, mode, video=VideoPlan(
            timeline=timeline, motion_css=css, transition=spec.transition or tokens.transition,
            count_up=tokens.count_up, speed=speed))
        frames_dir = Path(workdir) / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        for stale in frames_dir.glob("frame_*.png"):
            stale.unlink()
        page = await self._load(bundle, html, size.width, size.height, paused=True)
        try:
            # speed: the frames step through the same timeline faster or slower (the editor's speed control)
            frame_count = max(1, round(timeline.total_ms / speed * fps / 1000))
            for frame in range(frame_count):
                await page.page.evaluate(timing.SEEK_JS, timeline.frame_time(frame, fps) * speed)
                data = await page.shot(size.width, size.height)
                await asyncio.to_thread((frames_dir / f"frame_{frame:05d}.png").write_bytes, data)
            starts: list[bytes] = []
            holds: list[RenderedStill] = []
            for scene in timeline.scenes:
                await page.page.evaluate(timing.SEEK_JS, scene.start_ms + 1)
                starts.append(await page.shot(size.width, size.height))
                await page.page.evaluate(timing.SEEK_JS, scene.hold_frame_ms)
                png = await page.shot(size.width, size.height)
                collected = await page.collect()
                holds.append(RenderedStill(png=png, html=html, dom=self._report(
                    collected, scene.index, size.width, size.height, resolve_mode(bundle.design, mode),
                    size_key, page)))
            console_errors = list(page.errors)
        finally:
            await page.close()

        for message in console_errors:
            issues.append(MotionIssue(kind="console_error", message=message[:300]))
        for scene, start_png, hold in zip(timeline.scenes, starts, holds, strict=True):
            if timing.changed_share(start_png, hold.png) < timing.STATIC_MIN_SHARE:
                issues.append(MotionIssue(kind="static",
                                          message=f"Scene {scene.index} shows no motion: its first frame is "
                                                  "the same picture as its composed frame."))
        for scene, hold in zip(timeline.scenes, holds, strict=True):
            still = await self._still(bundle, slides[scene.index], size_key, mode, page=None)
            share = timing.changed_share(still.png, hold.png, timing.FINAL_CHANNEL_TOLERANCE)
            if share > timing.FINAL_MAX_SHARE:
                issues.append(MotionIssue(
                    kind="final_state_differs",
                    message=f"Scene {scene.index} does not come to rest on the still composition "
                            f"({share * 100:.2f}% of the pixels differ)."))
        return RenderedVideo(html=html, frames_dir=frames_dir, frame_count=frame_count, fps=fps,
                             duration_ms=round(timeline.total_ms / speed), scene_holds=holds,
                             check=MotionCheck(ok=not issues, issues=issues),
                             motion_source=source)  # type: ignore[arg-type]

    async def render_animation(self, bundle: BrandBundle, spec: AnimationSpec, size_key: str, *,
                               mode: str | None = None, workdir: Path | None = None) -> AnimationRender:
        """Check a prompt-to-animation stage in the real browser (``render/animation.py``) and, with a
        ``workdir``, capture its frames for export (whole loops, at least six seconds). Never raises for what
        the model wrote: a page that cannot load is an issue."""
        from content0.render import animation as anim

        size = resolve_size(bundle.design, size_key)
        brief = anim.brief_of(bundle, size_key, mode)
        stage = brief.stage
        html = anim.build_animation_page(bundle, spec, size_key, mode)
        check = anim.AnimationCheck(issues=anim.validate_animation(spec))
        result = AnimationRender(html=html, check=check, width=size.width, height=size.height)
        if check.issues:
            return result
        try:
            page = await self._load(bundle, html, size.width, size.height, paused=True)
        except RenderError as exc:
            check.issues.append(anim.AnimationIssue("script_error", f"The page did not load: {exc.hint or exc}"))
            return result
        loop = int(spec.loop_ms)
        allowed = {family.casefold() for family in brief.families}
        colors = list(brief.colors.values())
        seek = "(t) => window.__c0seek(t)"
        try:
            shots: list[bytes] = []
            fonts: set[str] = set()
            outside: list[str] = []
            overlaps: list[str] = []
            span = 0.0
            words = 0
            for share in anim.SAMPLES:
                await page.page.evaluate(seek, share * loop)
                shots.append(await page.shot(size.width, size.height))
                measured = await page.page.evaluate(anim.MEASURE_JS)
                fonts.update(anim.first_family(family) for family in measured["fonts"])
                outside.extend(measured["outside"])
                overlaps.extend(measured["overlaps"])
                span = max(span, float(measured.get("span") or 0.0))
                words = max(words, int(measured["words"]))
            await page.page.evaluate(seek, loop)
            end = await page.shot(size.width, size.height)
            if workdir is not None:
                frames_dir = Path(workdir) / "frames"
                frames_dir.mkdir(parents=True, exist_ok=True)
                for stale in frames_dir.glob("frame_*.png"):
                    stale.unlink()
                fps = int(self._settings.video_fps)
                speed = float(spec.speed or 1.0)
                length = anim.video_length_ms(loop)
                count = max(1, round(length / speed * fps / 1000))
                for frame in range(count):
                    await page.page.evaluate(seek, frame * 1000 / fps * speed)
                    data = await page.shot(size.width, size.height)
                    await asyncio.to_thread((frames_dir / f"frame_{frame:05d}.png").write_bytes, data)
                result.frames_dir, result.frame_count, result.fps = frames_dir, count, fps
                result.duration_ms = round(length / speed)
            errors, blocked = list(page.errors), list(page.blocked)
        finally:
            await page.close()

        issues = check.issues
        for message in errors[:5]:
            issues.append(anim.AnimationIssue("script_error", message[:300]))
        for url in blocked[:3]:
            issues.append(anim.AnimationIssue("blocked_request", f"The page asked for {url[:120]}; nothing may be "
                                                                 "loaded from outside."))
        looped = anim.stage_changed(shots[0], end, stage)
        if looped > anim.LOOP_TOLERANCE:
            issues.append(anim.AnimationIssue("not_looping", f"The frame at t={loop} ms differs from the frame at "
                                                             f"t=0 in {looped * 100:.1f}% of the stage: the loop "
                                                             "jumps. Make every motion periodic with the loop."))
        moved = max((anim.stage_changed(a, b, stage) for a, b in zip(shots, shots[1:], strict=False)), default=0.0)
        if moved < anim.MOTION_MIN_SHARE:
            issues.append(anim.AnimationIssue("no_motion", "Nothing visible moves between the sampled frames."))
        if max(anim.stage_stdev(png, stage) for png in shots) < anim.BLANK_STDEV:
            issues.append(anim.AnimationIssue("blank", "The stage shows nothing but the ground colour."))
        worst = max(anim.off_palette_share(png, stage, colors) for png in shots)
        if worst > anim.PALETTE_MAX_SHARE:
            issues.append(anim.AnimationIssue("off_palette", f"{worst * 100:.1f}% of the stage is in colours that "
                                                             "are not the brand's. Use only the colour variables."))
        strangers = sorted(family for family in fonts if family and family.casefold() not in allowed)
        if strangers:
            issues.append(anim.AnimationIssue("off_brand_font", f"Text is set in {', '.join(strangers)}; use only "
                                                                "the font variables."))
        if outside:
            issues.append(anim.AnimationIssue("outside_safe_area", "Text leaves the stage: "
                                              + "; ".join(sorted(set(outside))[:4])))
        if overlaps:
            issues.append(anim.AnimationIssue("text_overlap", "Text runs into a shape: "
                                              + "; ".join(sorted(set(overlaps))[:4])
                                              + ". Give the text its own room, or put it inside the shape's element."))
        if span < anim.MIN_SPAN:
            issues.append(anim.AnimationIssue("small_composition", f"The animation spans only {span * 100:.0f}% of "
                                              "the stage. Scale the main graphic and text up so that the "
                                              "composition fills the stage."))
        check.words = words
        if brief.max_words and words > brief.max_words:
            issues.append(anim.AnimationIssue("too_many_words", f"{words} words are on screen at once; the brand "
                                              f"allows {brief.max_words}.", severity="warn"))
        check.measured = {"span": span, "loop_change": looped, "motion": moved, "off_palette": worst, "words": words}
        result.poster = shots[2]
        return result

    async def render_html(self, bundle: BrandBundle, html: str, size_key: str, *,
                          mode: str | None = None) -> RenderedStill:
        """Render a stored page again (re-export) through the same offline routing and measurement."""
        size = resolve_size(bundle.design, size_key)
        page = await self._load(bundle, html, size.width, size.height)
        try:
            collected = await page.collect()
            png = await page.shot(size.width, size.height)
            dom = self._report(collected, 0, size.width, size.height, resolve_mode(bundle.design, mode),
                               size_key, page)
        finally:
            await page.close()
        return RenderedStill(png=png, html=html, dom=dom)

    # ---------------------------------------------------------------- internal

    async def _still(self, bundle: BrandBundle, slide: SlideSpec, size_key: str, mode: str | None, *,
                     page: tuple[int, int] | None) -> RenderedStill:
        html = build_page(bundle, [slide], size_key, mode, pages=[page] if page else None)
        return await self.render_html(bundle, html, size_key, mode=mode)

    def _report(self, collected: dict[str, Any], scene: int, width: int, height: int, mode: str,
                size_key: str, page: _Page) -> DomReport:
        slide = next((item for item in collected["slides"] if item["scene"] == scene), None)
        if slide is None:
            raise RenderError("The rendered page has no slide to measure.")
        for text in slide["texts"]:
            text["color"] = text["color"] or ""
            for run in text["highlight_runs"]:
                run["color"] = run["color"] or ""
        return DomReport(width=width, height=height, background=slide["background"] or "", mode=mode,
                         size_key=size_key, texts=slide["texts"], shapes=slide["shapes"],
                         images=slide["images"], effects=collected["effects"],
                         blocked_requests=list(page.blocked), console_errors=list(page.errors))

    async def _read(self, file_id: str) -> bytes | None:
        if file_id not in self._bytes:
            try:
                self._bytes[file_id] = await asyncio.to_thread(self._files.read, self._ctx, file_id)
            except Exception:  # noqa: BLE001  (a missing or foreign file is simply not served)
                self._bytes[file_id] = None
        return self._bytes[file_id]

    async def _check_fonts(self, bundle: BrandBundle) -> None:
        """``FontMissing`` when a family the page needs has no readable font file and the policy is
        ``fail``."""
        families = {family.casefold() for family in resolve_families(bundle).values()}
        readable: set[str] = set()
        for ref in bundle.fonts:
            if ref.family.casefold() in families and await self._read(ref.file_id) is not None:
                readable.add(ref.family.casefold())
        if bundle.design.fonts.on_missing == "fail":
            for family in sorted(families - readable):
                named = next((ref.family for ref in bundle.fonts if ref.family.casefold() == family), family)
                raise FontMissing(named)

    async def _load(self, bundle: BrandBundle, html: str, width: int, height: int, *,
                    paused: bool = False) -> _Page:
        await self._check_fonts(bundle)
        fonts, logos = used_file_ids(bundle)
        blocked: list[str] = []
        errors: list[str] = []
        timeout_ms = float(self._settings.render_timeout_s) * 1000

        async def route(route: Any) -> None:
            url = route.request.url
            try:
                if url == PAGE_URL:
                    await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                    return
                kind, _, file_id = url.removeprefix(RENDER_ORIGIN + "/").partition("/")
                if url.startswith(RENDER_ORIGIN + "/") and (
                        (kind == "font" and file_id in fonts) or (kind == "logo" and file_id in logos)):
                    data = await self._read(file_id)
                    if data is not None:
                        mime = "font/ttf" if kind == "font" else _LOGO_MIMES.get(logos[file_id].format,
                                                                                 "application/octet-stream")
                        await route.fulfill(status=200, content_type=mime, body=data,
                                            headers={"Access-Control-Allow-Origin": "*",
                                                     "X-Content-Type-Options": "nosniff"})
                        return
                blocked.append(url[:300])
                await route.abort("blockedbyclient")
            except Exception:  # noqa: BLE001  (the page went away mid-request)
                log.debug("render route failed for %s", url[:120], exc_info=True)

        try:
            context = await self._browser.new_context(
                viewport={"width": width, "height": height}, device_scale_factor=1, service_workers="block",
                accept_downloads=False, color_scheme="light", reduced_motion="no-preference")
        except Exception as exc:
            raise RenderError("The browser could not open a page.") from exc
        try:
            await context.route("**/*", route)
            page = await context.new_page()
            page.set_default_timeout(timeout_ms)
            if paused:
                # No animation ever runs on its own: every frame is a time the capture loop sets (A28).
                await page.add_init_script(_PAUSE_JS)
            page.on("console", lambda message: errors.append(message.text[:300])
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(str(error)[:300]))
            page.on("dialog", lambda dialog: asyncio.ensure_future(dialog.dismiss()))
            await page.goto(PAGE_URL, wait_until="load", timeout=timeout_ms)
            await page.wait_for_function(_READY_JS, timeout=timeout_ms)
            await page.evaluate(_IMAGES_JS)
        except Exception as exc:
            await context.close()
            raise RenderError("The page could not be rendered in the browser.",
                              hint=f"{type(exc).__name__}: {str(exc)[:200]}") from exc
        # a blocked request also logs a console error; keep the error list to real script and page errors
        errors[:] = [e for e in errors if "ERR_BLOCKED_BY_CLIENT" not in e and "ERR_FAILED" not in e]
        return _Page(context, page, html, blocked, errors)


class RenderEngine:
    def __init__(self, settings: Settings, files: FileStore) -> None:
        self.settings = settings
        self.files = files

    def open(self, ctx: TenantContext) -> AbstractAsyncContextManager[RenderSession]:
        """One browser per session. Raises ``RenderError`` when the browser will not start."""
        return self._open(ctx)

    @asynccontextmanager
    async def _open(self, ctx: TenantContext) -> AsyncIterator[RenderSession]:
        try:
            from playwright.async_api import async_playwright

            driver = await async_playwright().start()
        except Exception as exc:
            raise RenderError("The browser driver could not be started.",
                              hint="Install the project's dependencies (Playwright).") from exc
        try:
            try:
                channel = self.settings.browser_channel
                options: dict[str, Any] = {"headless": True, "args": _LAUNCH_ARGS}
                if channel and channel != "chromium":
                    options["channel"] = channel
                browser = await driver.chromium.launch(**options)
            except Exception as exc:
                raise RenderError(
                    "The browser could not be started.",
                    hint="Install Google Chrome, or set CONTENT0_BROWSER_CHANNEL=chromium and run "
                         "`uv run playwright install chromium`.") from exc
            try:
                yield RenderSession(browser, self.settings, self.files, ctx)
            finally:
                try:
                    await browser.close()
                except Exception:  # noqa: BLE001
                    log.debug("closing the browser failed", exc_info=True)
        finally:
            try:
                await driver.stop()
            except Exception:  # noqa: BLE001
                log.debug("stopping the browser driver failed", exc_info=True)
