"""``content0`` command: serve | migrate | check-llm | gen-secret-key | selfcheck."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from content0.config import check_startup, get_settings
from content0.errors import ConfigError


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from content0.api.app import create_app
    from content0.db import revision
    from content0.logging import configure_logging, get_logger

    settings = get_settings()
    configure_logging(settings.resolved_log_format, settings.log_level)
    check_startup(settings)
    log = get_logger("content0.cli")
    if not revision.is_at_head():
        if not settings.auto_migrate:
            raise ConfigError("The database is not at the latest migration and CONTENT0_AUTO_MIGRATE is off. "
                              "Run `uv run content0 migrate`")
        revision.upgrade_to_head()
        log.info("database_migrated", revision=revision.current_revision())
    app = create_app(settings)
    uvicorn.run(app, host=args.host or settings.host, port=args.port or settings.port, log_config=None,
                access_log=False)
    return 0


def _migrate(_args: argparse.Namespace) -> int:
    from content0.db import revision

    get_settings()
    revision.upgrade_to_head()
    print(f"Database at revision {revision.current_revision()} (head {revision.head_revision()})")
    return 0


def _check_llm(_args: argparse.Namespace) -> int:
    from content0.llm.check import main as check_main

    return check_main()


def _gen_secret_key(_args: argparse.Namespace) -> int:
    from cryptography.fernet import Fernet

    print(Fernet.generate_key().decode("ascii"))
    return 0


# --- selfcheck ---------------------------------------------------------------------------------------------------

SELFCHECK_KEEP = ("CONTENT0_BROWSER_CHANNEL", "CONTENT0_FFMPEG_PATH", "CONTENT0_RENDER_TIMEOUT_S", "CONTENT0_LOG_LEVEL")
SELFCHECK_SIZE = "linkedin_landscape"
SELFCHECK_FPS = 10
SELFCHECK_SECONDS = 2


def _selfcheck(_args: argparse.Namespace) -> int:
    """Render one neutral sample image and a two-second video with the bundled fonts, on a throwaway database
    and file directory (never the configured ones). Exit 1 unless the browser, ffmpeg and the fonts work."""
    from content0 import config
    from content0.db.engine import reset_engine
    from content0.db.revision import upgrade_to_head
    from content0.deps import get_deps, reset_deps

    workdir = Path(tempfile.mkdtemp(prefix="content0-selfcheck-"))
    saved = {key: value for key, value in os.environ.items() if key.startswith("CONTENT0_")}
    saved_env_file = config.ENV_FILE
    try:
        for key in saved:
            if key not in SELFCHECK_KEEP:
                del os.environ[key]
        os.environ.update({
            "CONTENT0_ENV": "test", "CONTENT0_JOB_MODE": "inline", "CONTENT0_FILES_BACKEND": "local",
            "CONTENT0_DATABASE_URL": f"sqlite:///{workdir / 'selfcheck.sqlite3'}",
            "CONTENT0_FILES_DIR": str(workdir / "files"), "CONTENT0_VIDEO_FPS": str(SELFCHECK_FPS),
        })
        config.ENV_FILE = None
        config.reset_settings()
        reset_engine()
        reset_deps()
        upgrade_to_head()
        settings = config.get_settings()
        results = asyncio.run(selfcheck_render(settings, get_deps().files, workdir))
    finally:
        reset_deps()
        reset_engine()
        config.reset_settings()
        config.ENV_FILE = saved_env_file
        for key in [key for key in os.environ if key.startswith("CONTENT0_")]:
            del os.environ[key]
        os.environ.update(saved)
        shutil.rmtree(workdir, ignore_errors=True)
    for name, ok, detail in results:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}")
    failed = [name for name, ok, _ in results if not ok]
    print("selfcheck passed" if not failed else f"selfcheck failed: {', '.join(failed)}")
    return 0 if not failed else 1


async def selfcheck_render(settings: Any, files: Any, workdir: Path) -> list[tuple[str, bool, str]]:
    """The checks of ``content0 selfcheck`` on the given file store: [(name, ok, detail)]."""
    import io

    from PIL import Image

    from content0.contracts.brand import BrandBundle, BrandProfile, FontRef
    from content0.contracts.specs import HeroNumberVisual, Scene, SlideSpec, VideoSpec
    from content0.design.defaults import resolve_color_roles, starter_design_system, starter_family
    from content0.errors import AppError
    from content0.fonts.catalog import FONT_MIMES, find_bundled_family
    from content0.render.engine import RenderEngine
    from content0.render.export import export_mp4, ffmpeg_path
    from content0.tenancy.context import system_context

    results: list[tuple[str, bool, str]] = []
    ffmpeg = ffmpeg_path(settings)
    results.append(("ffmpeg", ffmpeg is not None, str(ffmpeg) if ffmpeg else "not found"))
    family = find_bundled_family(starter_family())
    if family is None:
        return [*results, ("fonts", False, "the starter family is not among the bundled fonts")]
    ctx = system_context("selfcheck")
    refs = []
    for number, file in enumerate(family.files):
        ext = file.file.rsplit(".", 1)[-1].lower()
        stored = files.put(ctx, kind="font", data=family.path(file).read_bytes(), ext=ext,
                           mime=FONT_MIMES.get(ext, "application/octet-stream"))
        refs.append(FontRef(id=f"selfcheck-{number}", family=family.family, weight_min=file.weight_min,
                            weight_max=file.weight_max, style=file.style, file_id=stored.id, source="bundled"))
    design = starter_design_system()
    bundle = BrandBundle(brand_id="br_selfcheck", brand_name="Selfcheck", version_id="bv_selfcheck", version=1,
                         profile=BrandProfile(name="Selfcheck"), design=design, fonts=refs, logos={})
    slide = SlideSpec(series_label="Self check", headline="Every part of the renderer works",
                      highlight=["renderer"],
                      visual=HeroNumberVisual(type="hero_number", value="100%", caption="browser, fonts and video"))
    size = next(item for item in design.sizes if item.key == SELFCHECK_SIZE)
    try:
        async with RenderEngine(settings, files).open(ctx) as session:
            still = await session.render_image(bundle, slide, SELFCHECK_SIZE)
            video = await session.render_video(bundle, VideoSpec(scenes=[Scene(slide=slide, hold_ms=1500)]),
                                               SELFCHECK_SIZE, workdir=workdir)
    except AppError as exc:
        return [*results, ("browser", False, f"{exc.code}: {exc.message} {exc.hint or ''}".strip())]
    results.append(("browser", True, f"{settings.browser_channel} rendered a still and {video.frame_count} frames"))

    with Image.open(io.BytesIO(still.png)) as image:
        extrema = image.convert("RGB").getextrema()
        drawn = image.size == (size.width, size.height) and any(low != high for low, high in extrema)
        results.append(("image", drawn, f"{image.width}x{image.height} PNG, {len(still.png)} bytes"))
    texts = still.dom.texts
    unloaded = [text.part for text in texts if not text.font_loaded
                or family.family.casefold() not in text.font_family.casefold()]
    results.append(("fonts", bool(texts) and not unloaded,
                    f"{len(texts)} text layers in {family.family}" if not unloaded
                    else f"not drawn in {family.family}: {', '.join(unloaded)}"))
    offline = not still.dom.blocked_requests and not still.dom.console_errors
    results.append(("page", offline, "no blocked requests or script errors" if offline
                    else f"blocked {len(still.dom.blocked_requests)}, errors {len(still.dom.console_errors)}"))

    if ffmpeg is None:
        return [*results, ("video", False, "ffmpeg is missing")]
    frames = sorted(video.frames_dir.glob("frame_*.png"))
    keep = SELFCHECK_FPS * SELFCHECK_SECONDS
    for extra in frames[keep:]:
        extra.unlink()
    out = workdir / "selfcheck.mp4"
    try:
        await export_mp4(video.frames_dir, SELFCHECK_FPS, out,
                         pad_color=resolve_color_roles(design, design.default_mode or "light")["ground"])
    except AppError as exc:
        return [*results, ("video", False, f"{exc.code}: {exc.message} {exc.hint or ''}".strip())]
    probe = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(out), "-f", "null", "-"],  # noqa: S603
                           capture_output=True, check=False, timeout=120)
    found = re.search(r"Duration: (\d+):(\d+):([\d.]+)", probe.stderr.decode("utf-8", "replace"))
    seconds = int(found.group(1)) * 3600 + int(found.group(2)) * 60 + float(found.group(3)) if found else 0.0
    good = probe.returncode == 0 and abs(seconds - SELFCHECK_SECONDS) <= 0.25
    results.append(("video", good, f"MP4 {out.stat().st_size} bytes, {seconds:.2f} s, {min(len(frames), keep)} frames"))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content0", description="content0: content operations agent")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API and the web app (http://127.0.0.1:8010/)")
    serve.add_argument("--host", default=None, help="bind address (default CONTENT0_HOST)")
    serve.add_argument("--port", type=int, default=None, help="port (default CONTENT0_PORT)")
    serve.set_defaults(run=_serve)
    commands.add_parser("migrate", help="apply database migrations").set_defaults(run=_migrate)
    commands.add_parser("check-llm", help="one minimal real call per configured model").set_defaults(run=_check_llm)
    commands.add_parser("gen-secret-key", help="print a new CONTENT0_SECRET_KEY").set_defaults(run=_gen_secret_key)
    commands.add_parser("selfcheck", help="render a sample image and a two-second video (browser, ffmpeg, fonts)"
                        ).set_defaults(run=_selfcheck)
    args = parser.parse_args(argv)
    try:
        return int(args.run(args) or 0)
    except ConfigError as exc:
        print(f"content0 cannot start: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
