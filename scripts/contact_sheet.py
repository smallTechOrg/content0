"""Contact sheet: what the imported demo brand really looks like, checked twice.

    uv run python scripts/contact_sheet.py --out data/contact-sheet

1. Imports the demo input (``tests/fixtures/smalltech/``: the guidelines document and both logos) through the
   normal path over HTTP with the real LLM from ``.env``: create the brand, upload, extract, save.
2. With the imported design system and the sample specs in ``tests/fixtures/smalltech/specs/`` renders every
   allowed visual type in every mode at the brand's default size, every type once more at the widest size
   (the two-column flow), one carousel, and one motion video (six evenly spaced frames, plus the MP4).
3. Runs content0's preflight and the independent oracle (``tests/support/oracle.py``) on every still.
4. Writes each file and ``contact-sheet.png`` to ``--out``, prints a pass/fail table, and exits non-zero on
   any failure. A person looks at the sheet before the phase is declared done.

Everything runs against a throwaway database and file directory: ``data/content0.db`` and the real file store
are never touched. ``--replay`` replaces the real LLM by the recorded extraction replies (for working on the
renderer without a gateway); the table says so, and the gate runs without it.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

TILE_W = 400
GAP = 28
LABEL_H = 64
SHEET_BG, SHEET_INK, SHEET_MUTED = "#FFFFFF", "#111111", "#666666"
PASS, FAIL, NOTE = "#1E8E3E", "#C5221F", "#5F6368"


@dataclass
class Row:
    section: str
    name: str
    file: str
    size: str
    png: bytes
    preflight: list[str] | None = None        # failed rules; None = not applicable (a frame in motion)
    oracle: list[str] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.preflight and not self.oracle


def _isolate(workdir: Path) -> None:
    """Point every setting at throwaway places before ``content0`` is imported. The LLM settings are the
    only thing read from ``.env``."""
    for key in [key for key in os.environ if key.startswith("CONTENT0_") and not key.startswith("CONTENT0_LLM_")]:
        del os.environ[key]
    os.environ.update({
        "CONTENT0_ENV": "local",
        "CONTENT0_JOB_MODE": "inline",
        "CONTENT0_DATABASE_URL": f"sqlite:///{workdir / 'contact-sheet.sqlite3'}",
        "CONTENT0_FILES_DIR": str(workdir / "files"),
        "CONTENT0_LOG_LEVEL": "WARNING",
    })


def _import_brand(replay: bool) -> tuple[Any, Any, str]:
    """(developer context, bundle, how it was imported): the fixture through the HTTP API."""
    from fastapi.testclient import TestClient

    from content0.api.app import create_app
    from content0.brands import service as brands
    from content0.db.revision import upgrade_to_head
    from content0.deps import build_deps, get_deps, reset_deps
    from content0.tenancy.deps import get_ctx
    from tests.fixtures.smalltech import demo

    upgrade_to_head()
    script = None
    how = "real LLM"
    if replay:
        from pydantic import SecretStr

        from tests.fakes import replies_brand
        from tests.fakes.fake_llm import FakeLLM

        wiring = build_deps()
        wiring.settings = wiring.settings.model_copy(update={
            "llm_base_url": "http://llm.invalid/v1", "llm_api_key": SecretStr("replay"), "llm_model": "replay"})
        wiring.llm = FakeLLM()
        reset_deps(wiring)
        fake = wiring.llm

        def script(source_id: str) -> None:
            replies_brand.install(fake, source_id)
        how = "REPLAYED recorded replies (not the gate run)"
    elif not get_deps().settings.llm_configured:
        raise SystemExit("contact_sheet: CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL must "
                         "be set in .env (the import uses the real LLM)")

    with TestClient(create_app()) as client:
        print(f"Importing {demo.GUIDELINES.name} and both logos through the API ({how}) ...", flush=True)
        imported = demo.import_brand(client, "Contact sheet", script=script)
    usage = imported.job["usage"]
    print(f"  extraction: {usage['llm_calls']} LLM calls, {usage['completion_tokens']} completion tokens; "
          f"saved as version {imported.detail['version']}", flush=True)
    ctx = get_ctx()
    return ctx, brands.load_bundle(ctx, imported.brand_id), how


async def _render(ctx: Any, bundle: Any, workdir: Path) -> tuple[list[Row], bytes | None]:
    from content0.contracts.preflight import PreflightContext
    from content0.contracts.specs import CarouselSpec, SlideSpec, VideoSpec
    from content0.deps import get_deps
    from content0.design.defaults import resolve_color_roles
    from content0.preflight.runner import run_preflight, with_motion
    from content0.render.export import export_mp4, ffmpeg_path
    from tests.fixtures.smalltech import demo
    from tests.support.oracle import Oracle

    deps = get_deps()
    design = bundle.design
    oracle = Oracle.from_guidelines(demo.GUIDELINES)
    by_type = demo.image_samples()
    default_size = design.default_size
    wide = max(design.sizes, key=lambda size: size.width / size.height)
    rows: list[Row] = []
    mp4: bytes | None = None

    def judged(section: str, name: str, file: str, spec: Any, still: Any, kind: str, sample: Any,
               index: int = 0, motion: Any = None) -> Row:
        context = PreflightContext(source_texts=[sample.topic, sample.source or "", sample.basis or ""],
                                   kind=kind, slide_index=index)  # type: ignore[arg-type]
        report = run_preflight(bundle, spec, still, context)
        if motion is not None:
            report = with_motion(report, bundle, motion.check, motion.motion_source)
        failed = [f"{result.rule}: {result.message}" for result in report.results if result.status == "fail"]
        return Row(section=section, name=name, file=file, size=f"{still.dom.width}×{still.dom.height}",
                   png=still.png, preflight=failed, oracle=oracle.problems(still.png, still.dom),
                   notes=[f"{result.rule}: {result.message}" for result in report.results
                          if result.status == "warn"])

    async with deps.engine.open(ctx) as session:
        number = 0
        for mode in design.modes:
            for allowed in design.visuals.allowed:
                number += 1
                sample = by_type.get(allowed.type)
                if sample is None:
                    rows.append(Row(f"{mode} · {default_size}", f"{allowed.type} · {mode}", "", "", b"",
                                    preflight=[f"no sample spec for the allowed visual type {allowed.type}"]))
                    continue
                spec = SlideSpec.model_validate(sample.spec)
                print(f"  rendering {allowed.type} in {mode}", flush=True)
                still = await session.render_image(bundle, spec, default_size, mode=mode)
                rows.append(judged(f"{mode} · {default_size}", f"{allowed.type} · {mode}",
                                   f"{number:02d}-{allowed.type}-{mode}.png", spec, still, "image", sample))
        for position, allowed in enumerate(design.visuals.allowed):
            sample = by_type.get(allowed.type)
            if sample is None:
                continue
            number += 1
            mode = list(design.modes)[position % len(design.modes)]
            spec = SlideSpec.model_validate(sample.spec)
            print(f"  rendering {allowed.type} at {wide.key} in {mode}", flush=True)
            still = await session.render_image(bundle, spec, wide.key, mode=mode)
            rows.append(judged(f"two columns · {wide.key}", f"{allowed.type} · {mode}",
                               f"{number:02d}-{allowed.type}-{wide.key}-{mode}.png", spec, still, "image", sample))

        sample = demo.load_sample("carousel")
        carousel = CarouselSpec.model_validate(sample.spec)
        mode = "light" if "light" in design.modes else next(iter(design.modes))
        print(f"  rendering the carousel ({len(carousel.slides)} slides) in {mode}", flush=True)
        stills = await session.render_carousel(bundle, carousel, default_size, mode=mode)
        for index, (slide, still) in enumerate(zip(carousel.slides, stills, strict=True)):
            rows.append(judged(f"carousel · {mode}", f"slide {index + 1} · {slide.visual.type}",
                               f"carousel-slide-{index + 1:02d}.png", slide, still, "carousel_slide", sample, index))

        sample = demo.load_sample("video")
        video = VideoSpec.model_validate(sample.spec)
        mode = "dark" if "dark" in design.modes else next(iter(design.modes))
        print(f"  rendering the video ({len(video.scenes)} scenes) in {mode}", flush=True)
        rendered = await session.render_video(bundle, video, default_size, workdir=workdir / "video", mode=mode)
        frames = sorted(rendered.frames_dir.glob("frame_*.png"))
        seconds = rendered.duration_ms / 1000
        for pick in range(6):
            frame_index = round(pick * (len(frames) - 1) / 5)
            png = frames[frame_index].read_bytes()
            row = Row(section=f"video · {mode} · {seconds:.1f} s at {rendered.fps} fps · {rendered.motion_source} "
                              "motion",
                      name=f"frame {frame_index + 1} of {len(frames)} · {frame_index / rendered.fps:.1f} s",
                      file=f"video-frame-{pick + 1}.png", size="", png=png)
            row.size, problems = _frame_size(png, design.size(default_size))
            row.oracle = problems
            rows.append(row)
        for index, (scene, hold) in enumerate(zip(video.scenes, rendered.scene_holds, strict=True)):
            rows.append(judged(f"video scenes at rest · {mode}", f"scene {index + 1} · {scene.slide.visual.type}",
                               f"video-scene-{index + 1}.png", scene.slide, hold, "video_scene", sample, index,
                               motion=rendered))
        if ffmpeg_path(deps.settings) is not None:
            ground = resolve_color_roles(design, mode).get("ground", "#000000")
            info = await export_mp4(rendered.frames_dir, rendered.fps, workdir / "video" / "video.mp4",
                                    pad_color=ground)
            mp4 = info.path.read_bytes()
        else:
            rows.append(Row("video", "MP4 export", "", "", b"", preflight=["ffmpeg is not available"]))
    return rows, mp4


def _frame_size(png: bytes, size: Any) -> tuple[str, list[str]]:
    from PIL import Image

    image = Image.open(io.BytesIO(png))
    problems = [] if image.size == (size.width, size.height) else [
        f"the frame is {image.size[0]}×{image.size[1]}, not {size.width}×{size.height}"]
    return f"{image.size[0]}×{image.size[1]}", problems


def _fonts() -> tuple[Any, Any, Any]:
    """Label fonts for the sheet itself (the first bundled family; PIL's default if it cannot be read)."""
    from PIL import ImageFont

    try:
        from content0.fonts.catalog import bundled_catalog

        family = bundled_catalog()[0]
        path = str(family.path(family.file_for(400, "normal") or family.files[0]))
        fonts = [ImageFont.truetype(path, size) for size in (30, 19, 15)]
        for font in fonts:
            try:
                font.set_variation_by_axes([500])          # a variable file opens at its lightest weight
            except Exception:  # noqa: BLE001 - a static file has no axes
                pass
        return fonts[0], fonts[1], fonts[2]
    except Exception:  # noqa: BLE001 - the sheet is still useful with the default font
        default = ImageFont.load_default()
        return default, default, default


def build_sheet(rows: list[Row], title: str, columns: int = 6) -> bytes:
    from PIL import Image, ImageDraw

    big, medium, small = _fonts()
    sections: dict[str, list[Row]] = {}
    for row in rows:
        if row.png:
            sections.setdefault(row.section, []).append(row)
    tiles: list[tuple[str, list[tuple[Row, Image.Image]]]] = []
    for name, members in sections.items():
        thumbs = []
        for row in members:
            image = Image.open(io.BytesIO(row.png)).convert("RGB")
            height = round(image.height * TILE_W / image.width)
            thumbs.append((row, image.resize((TILE_W, height), Image.LANCZOS)))
        tiles.append((name, thumbs))

    width = GAP + columns * (TILE_W + GAP)
    height = GAP + 70
    for _name, thumbs in tiles:
        height += 50
        for start in range(0, len(thumbs), columns):
            height += max(thumb.height for _, thumb in thumbs[start:start + columns]) + LABEL_H + GAP
    sheet = Image.new("RGB", (width, height + GAP), SHEET_BG)
    draw = ImageDraw.Draw(sheet)
    failed = sum(1 for row in rows if not row.ok)
    draw.text((GAP, GAP), title, fill=SHEET_INK, font=big)
    summary = "every check passed" if not failed else f"{failed} of {len(rows)} FAILED"
    draw.text((GAP, GAP + 40), f"{len(rows)} pictures · {summary}", fill=PASS if not failed else FAIL, font=medium)
    y = GAP + 70
    for name, thumbs in tiles:
        draw.text((GAP, y + 12), name, fill=SHEET_INK, font=medium)
        y += 50
        for start in range(0, len(thumbs), columns):
            line = thumbs[start:start + columns]
            tallest = max(thumb.height for _, thumb in line)
            for column, (row, thumb) in enumerate(line):
                x = GAP + column * (TILE_W + GAP)
                sheet.paste(thumb, (x, y))
                draw.rectangle((x - 1, y - 1, x + TILE_W, y + thumb.height), outline="#BBBBBB")
                colour = PASS if row.ok else FAIL
                draw.rectangle((x, y + thumb.height + 6, x + 10, y + thumb.height + 46), fill=colour)
                draw.text((x + 18, y + thumb.height + 4), row.name[:44], fill=SHEET_INK, font=small)
                verdict = _verdict(row)
                draw.text((x + 18, y + thumb.height + 26), verdict[:52], fill=colour if not row.ok else SHEET_MUTED,
                          font=small)
            y += tallest + LABEL_H + GAP
    out = io.BytesIO()
    sheet.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _verdict(row: Row) -> str:
    if row.preflight is None:
        return f"{row.size} · " + ("size ok" if not row.oracle else "; ".join(row.oracle))
    parts = [row.size,
             "preflight pass" if not row.preflight else f"preflight FAIL ({len(row.preflight)})",
             "oracle pass" if not row.oracle else f"oracle FAIL ({len(row.oracle)})"]
    return " · ".join(parts)


def print_table(rows: list[Row]) -> None:
    name_width = max(len(f"{row.section} / {row.name}") for row in rows)
    print()
    print(f"{'picture'.ljust(name_width)}  {'size':<10} {'preflight':<10} {'oracle':<8} file")
    print("-" * (name_width + 60))
    for row in rows:
        preflight = "-" if row.preflight is None else ("pass" if not row.preflight else "FAIL")
        oracle = "-" if row.oracle is None else ("pass" if not row.oracle else "FAIL")
        print(f"{f'{row.section} / {row.name}'.ljust(name_width)}  {row.size:<10} {preflight:<10} {oracle:<8} "
              f"{row.file}")
        for problem in row.preflight or []:
            print(f"    preflight: {problem}")
        for problem in row.oracle or []:
            print(f"    oracle: {problem}")
        for note in row.notes:
            print(f"    warning: {note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="directory for the pictures and contact-sheet.png")
    parser.add_argument("--replay", action="store_true",
                        help="replay the recorded extraction instead of calling the LLM (not the gate run)")
    args = parser.parse_args(argv)
    out: Path = args.out if args.out.is_absolute() else Path.cwd() / args.out

    workdir = Path(tempfile.mkdtemp(prefix="content0-contact-sheet-"))
    _isolate(workdir)
    try:
        ctx, bundle, how = _import_brand(args.replay)
        rows, mp4 = asyncio.run(_render(ctx, bundle, workdir))

        out.mkdir(parents=True, exist_ok=True)
        for stale in [*out.glob("*.png"), out / "video.mp4", out / "report.json"]:
            if stale.is_file():
                stale.unlink()
        for row in rows:
            if row.png and row.file:
                (out / row.file).write_bytes(row.png)
        if mp4:
            (out / "video.mp4").write_bytes(mp4)
        design = bundle.design
        title = (f"{bundle.brand_name}: {len(design.visuals.allowed)} visual types × {len(design.modes)} modes, "
                 f"a carousel and a video · import: {how}")
        (out / "contact-sheet.png").write_bytes(build_sheet(rows, title))
        (out / "report.json").write_text(json.dumps({
            "import": how, "brand_version": bundle.version, "default_size": design.default_size,
            "rows": [{"section": row.section, "name": row.name, "file": row.file, "size": row.size, "ok": row.ok,
                      "preflight_failed": row.preflight, "oracle_problems": row.oracle, "warnings": row.notes}
                     for row in rows]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        print_table(rows)
        failed = [row for row in rows if not row.ok]
        print()
        print(f"import: {how}")
        print(f"wrote {sum(1 for row in rows if row.png)} pictures"
              f"{', video.mp4' if mp4 else ''}, report.json and contact-sheet.png to {out}")
        if failed:
            print(f"FAILED: {len(failed)} of {len(rows)} pictures did not pass")
            return 1
        print(f"PASSED: all {len(rows)} pictures pass preflight and the oracle")
        return 0
    finally:
        try:
            from content0.db.engine import reset_engine
            from content0.jobs import runner

            runner.reset_job_pool()
            reset_engine()
        except Exception:  # noqa: BLE001 - nothing to release when the import itself failed
            pass
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
