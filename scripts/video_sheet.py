"""Video contact sheet (Phase 3, P3-B): real brand-motion videos for the demo brand, to look at.

    uv run python scripts/video_sheet.py --out data/video-sheet [--replay]

Imports the demo input (``tests/fixtures/smalltech/``) through the API like ``contact_sheet.py`` (the real LLM,
or ``--replay`` for the recorded extraction replies), then turns every sample image spec and the sample
carousel into a video the way "Make a video" does (``posts/video.py :: scenes_from``) and renders it with the
brand's motion in a spread of styles and platform sizes. For each video it writes the MP4, the GIF and the
poster, and puts frames from the arrival of the parts, the count-up and the scene changes on
``video-sheet.png``. Every scene's resting frame goes through content0's preflight. Exits non-zero when a
render fails, the motion check fails or a resting frame fails a brand check. A person looks at the sheet.
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.contact_sheet import Row, _import_brand, _isolate, build_sheet  # noqa: E402

# (sample, motion style, scene transition, size key)
PLAN: tuple[tuple[str, str | None, str | None, str | None], ...] = (
    ("image-hero_number", None, None, None),
    ("image-stat_rows", "rise", None, "linkedin_square"),
    ("image-compare_bars", "scale", None, None),
    ("image-ranked_bars", "wipe", None, "x_landscape"),
    ("image-steps", "rise", None, "instagram_story"),
    ("image-quote", "fade", None, None),
    ("carousel", None, "slide", "linkedin_square"),
    ("carousel", "wipe", "wipe", "x_landscape"),
)
FRAMES_AT = (0.04, 0.12, 0.22, 0.45, 0.75, 0.97)     # shares of the video's length


async def _videos(ctx, bundle, workdir: Path, out: Path) -> list[Row]:  # type: ignore[no-untyped-def]
    from content0.contracts.preflight import PreflightContext
    from content0.contracts.specs import CarouselSpec, Motion, SlideSpec, VideoSpec
    from content0.deps import get_deps
    from content0.design.defaults import resolve_color_roles
    from content0.posts.video import scenes_from
    from content0.preflight.runner import run_preflight
    from content0.render.export import export_gif, export_mp4
    from tests.fixtures.smalltech import demo

    deps = get_deps()
    design = bundle.design
    modes = list(design.modes)
    rows: list[Row] = []
    async with deps.engine.open(ctx) as session:
        for number, (sample_name, style, transition, size_key) in enumerate(PLAN, start=1):
            sample = demo.load_sample(sample_name)
            source = CarouselSpec.model_validate(sample.spec) if sample_name == "carousel" \
                else SlideSpec.model_validate(sample.spec)
            spec = VideoSpec(scenes=scenes_from(source), motion=Motion(source="preset"), style=style,
                             transition=transition)
            size = size_key or design.default_size
            mode = modes[number % len(modes)]
            label = f"{sample_name.removeprefix('image-')} · {size} · {mode} · " \
                    f"{style or design.motion.style}/{transition or design.motion.transition}"
            print(f"  rendering {label}", flush=True)
            target = workdir / f"v{number}"
            rendered = await session.render_video(bundle, spec, size, workdir=target, mode=mode)
            frames = sorted(rendered.frames_dir.glob("frame_*.png"))
            name = f"{number:02d}-{sample_name}-{size}"
            ground = resolve_color_roles(design, mode).get("ground", "#000000")
            mp4 = await export_mp4(rendered.frames_dir, rendered.fps, out / f"{name}.mp4", pad_color=ground)
            await export_gif(rendered.frames_dir, rendered.fps, out / f"{name}.gif",
                             width=int(deps.settings.gif_width), gif_fps=int(deps.settings.gif_fps))
            (out / f"{name}-poster.png").write_bytes(rendered.scene_holds[-1].png)
            section = (f"{label} · {rendered.duration_ms / 1000:.1f} s · {len(spec.scenes)} scene(s) · "
                       f"check {'ok' if rendered.check.ok else 'FAILED'}")
            for share in FRAMES_AT:
                index = min(len(frames) - 1, round(share * (len(frames) - 1)))
                png = frames[index].read_bytes()
                rows.append(Row(section=section, name=f"{index / rendered.fps:.1f} s", file=frames[index].name,
                                size=f"{mp4.width}×{mp4.height}", png=png,
                                oracle=[f"{issue.kind}: {issue.message}" for issue in rendered.check.issues]
                                if share == FRAMES_AT[0] else None))
            for index, (scene, hold) in enumerate(zip(spec.scenes, rendered.scene_holds, strict=True)):
                report = run_preflight(bundle, scene.slide, hold, PreflightContext(
                    kind="video_scene", source_texts=[sample.topic, sample.source or "", sample.basis or ""],
                    slide_index=index))
                failed = [f"{result.rule}: {result.message}" for result in report.results if result.status == "fail"]
                rows.append(Row(section=section, name=f"scene {index + 1} at rest", file=f"{name}-scene{index + 1}.png",
                                size="", png=hold.png, preflight=failed))
            shutil.rmtree(target, ignore_errors=True)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", default="data/video-sheet")
    parser.add_argument("--replay", action="store_true", help="recorded extraction replies instead of the LLM")
    args = parser.parse_args(argv)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="content0-video-sheet-"))
    _isolate(workdir)
    ctx, bundle, how = _import_brand(args.replay)
    rows = asyncio.run(_videos(ctx, bundle, workdir, out))
    sheet = build_sheet(rows, f"content0 brand motion · {bundle.brand_name} · import: {how}", columns=4)
    (out / "video-sheet.png").write_bytes(sheet)
    bad = [row for row in rows if not row.ok]
    for row in bad:
        print(f"FAILED {row.section} · {row.name}: {row.preflight or row.oracle}")
    print(f"video_sheet: {len(rows)} tiles, {len(bad)} failing; wrote {out / 'video-sheet.png'}")
    shutil.rmtree(workdir, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
