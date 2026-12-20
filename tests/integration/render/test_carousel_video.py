"""A carousel with its PDF and a short motion video with its MP4 and GIF, on the real browser and ffmpeg."""

from __future__ import annotations

import asyncio
import io
import re
import subprocess
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from content0.contracts.specs import CarouselSpec, VideoSpec
from content0.design.defaults import resolve_color_roles
from content0.render import video as timing
from content0.render.export import build_pdf, export_gif, export_mp4, ffmpeg_path
from content0.render.motion import motion_parts, preset_motion, validate_motion_css

pytestmark = pytest.mark.browser


def slide(headline: str, highlight: str, visual: dict) -> dict:
    return {"series_label": "Field notes", "headline": headline, "highlight": [highlight], "visual": visual,
            "footer": {"source": "Example Co survey 2026", "basis": "412 teams"}}


SLIDES = [
    slide("Most teams still ship on Fridays", "ship on Fridays",
          {"type": "hero_number", "value": "68%", "caption": "deploy at the end of the week"}),
    slide("Where the review time goes", "review time", {"type": "stat_rows", "rows": [
        {"value": "68%", "percent": 68, "caption": "waiting for a first reviewer"},
        {"value": "21%", "percent": 21, "caption": "back and forth on comments"}]}),
    slide("What slows a release down", "slows a release", {"type": "ranked_bars", "key_index": 0, "bars": [
        {"label": "Manual testing", "value_text": "34%", "value": 34},
        {"label": "Waiting for review", "value_text": "27%", "value": 27},
        {"label": "Flaky pipelines", "value_text": "18%", "value": 18}]}),
    slide("Three steps to a calmer release", "calmer release", {"type": "steps", "steps": [
        {"title": "Freeze the scope", "detail": "Agree on what ships."},
        {"title": "Test the real path", "detail": None}]}),
]


def probe(path: Path, settings) -> dict:  # type: ignore[no-untyped-def]
    """Decode the whole file with ffmpeg and read what it says: size, frames, duration, pixel format."""
    ffmpeg = ffmpeg_path(settings)
    assert ffmpeg is not None
    done = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(path), "-f", "null", "-"],
                          capture_output=True, check=True)
    text = done.stderr.decode("utf-8", "replace")
    stream = re.search(r"Video: (\w+).*?, (\w+)[(,].*?(\d{2,5})x(\d{2,5})", text)
    hours, minutes, seconds = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text).groups()  # type: ignore[union-attr]
    assert stream is not None, text
    return {"codec": stream.group(1), "pix_fmt": stream.group(2), "width": int(stream.group(3)),
            "height": int(stream.group(4)), "frames": int(re.findall(r"frame=\s*(\d+)", text)[-1]),
            "duration": int(hours) * 3600 + int(minutes) * 60 + float(seconds), "audio": "Audio:" in text}


def test_a_carousel_renders_each_slide_with_its_page_number_and_a_pdf(engine, ctx, brand, samples_dir) -> None:  # type: ignore[no-untyped-def]
    brand.design.anatomy.carousel.page_indicator = True
    spec = CarouselSpec.model_validate({"slides": SLIDES})

    async def run():  # type: ignore[no-untyped-def]
        async with engine.open(ctx) as session:
            return await session.render_carousel(brand, spec, "linkedin_portrait", mode="light")

    stills = asyncio.run(run())
    assert len(stills) == 4
    for number, still in enumerate(stills, start=1):
        with Image.open(io.BytesIO(still.png)) as image:
            assert image.size == (1080, 1350)
        indicator = [text for text in still.dom.texts if text.part == "page_indicator"]
        assert [text.text for text in indicator] == [f"{number} / 4"]
        assert all(text.font_loaded and not text.overflow for text in still.dom.texts)
        assert still.dom.blocked_requests == [] and still.dom.console_errors == []
        footer = next(text for text in still.dom.texts if text.part == "footer")
        assert footer.box.x + footer.box.w <= indicator[0].box.x, "the footer must not run into the page number"
        if samples_dir is not None:
            (samples_dir / f"carousel__slide_{number}.png").write_bytes(still.png)
    headlines = [next(t.text for t in still.dom.texts if t.part == "headline") for still in stills]
    assert headlines == [item["headline"] for item in SLIDES]

    pdf = build_pdf([still.png for still in stills])
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 4
    for page, still in zip(reader.pages, stills, strict=True):
        assert (float(page.mediabox.width), float(page.mediabox.height)) == (1080.0, 1350.0)
        embedded = page.images[0].image.convert("RGB")
        with Image.open(io.BytesIO(still.png)) as original:
            assert embedded.tobytes() == original.convert("RGB").tobytes(), "the PDF holds the slide losslessly"
    if samples_dir is not None:
        (samples_dir / "carousel.pdf").write_bytes(pdf)


@pytest.mark.video
def test_a_short_video_moves_lands_on_the_stills_and_exports(engine, ctx, brand, settings, tmp_path,  # type: ignore[no-untyped-def]
                                                               samples_dir) -> None:
    spec = VideoSpec.model_validate({"scenes": [{"slide": SLIDES[0], "hold_ms": 1500},
                                                {"slide": SLIDES[2], "hold_ms": 1500}]})
    size_key = "linkedin_landscape"          # 1200 x 627: an odd height

    async def run():  # type: ignore[no-untyped-def]
        async with engine.open(ctx) as session:
            video = await session.render_video(brand, spec, size_key, workdir=tmp_path, mode="dark")
            stills = [await session.render_image(brand, scene.slide, size_key, mode="dark")
                      for scene in spec.scenes]
        ground = resolve_color_roles(brand.design, "dark")["ground"]
        mp4 = await export_mp4(video.frames_dir, video.fps, tmp_path / "out.mp4", pad_color=ground)
        gif = await export_gif(video.frames_dir, video.fps, tmp_path / "out.gif", width=settings.gif_width,
                               gif_fps=settings.gif_fps)
        return video, stills, mp4, gif

    video, stills, mp4, gif = asyncio.run(run())

    # two scenes of 1.4 s intro + 1.5 s hold and one fade are 6.1 s: within 6-20 s, nothing scaled
    assert video.duration_ms == 2 * (timing.INTRO_MS + 1500) + timing.SCENE_FADE_MS == 6100
    assert video.fps == settings.video_fps == 30
    assert video.frame_count == 183 == len(list(video.frames_dir.glob("frame_*.png")))
    assert video.motion_source == "preset"
    assert video.check.ok, video.check.issues
    assert validate_motion_css(preset_motion(spec), motion_parts(spec)) == []

    # every scene comes to rest on exactly the still, measured and in pixels
    assert len(video.scene_holds) == 2
    for index, (hold, still) in enumerate(zip(video.scene_holds, stills, strict=True)):
        assert timing.changed_share(hold.png, still.png, 8) <= 0.001
        assert [(t.part, t.text, t.box) for t in hold.dom.texts] == [(t.part, t.text, t.box) for t in still.dom.texts]
        assert all(t.scene == index and t.font_loaded and not t.overflow for t in hold.dom.texts)
        assert hold.dom.console_errors == [] and hold.dom.blocked_requests == []

    # it moves: the first frame is the bare ground, the frames differ along the way, the last is scene 2
    frames = sorted(video.frames_dir.glob("frame_*.png"))
    first, middle, last = frames[0].read_bytes(), frames[20].read_bytes(), frames[-1].read_bytes()
    with Image.open(io.BytesIO(first)) as image:
        assert image.size == (1200, 627)
        assert len(image.convert("RGB").getcolors(maxcolors=1 << 20)) <= 3, "nothing has arrived at t = 0"
    assert timing.changed_share(first, middle) > 0.01
    assert timing.changed_share(last, video.scene_holds[1].png, 8) <= 0.001
    assert timing.changed_share(video.scene_holds[0].png, video.scene_holds[1].png) > 0.01

    # MP4: H.264 yuv420p, the odd height padded by one pixel and disclosed
    assert (mp4.width, mp4.height, mp4.padded) == (1200, 628, True)
    assert "one pixel" in mp4.notes[0] and "1200×627" in mp4.notes[0]
    assert (mp4.frame_count, mp4.fps, mp4.duration_ms) == (183, 30, 6100)
    seen = probe(mp4.path, settings)
    assert (seen["codec"], seen["pix_fmt"], seen["width"], seen["height"]) == ("h264", "yuv420p", 1200, 628)
    assert seen["frames"] == 183 and abs(seen["duration"] - 6.1) < 0.05 and not seen["audio"]
    assert mp4.bytes == mp4.path.stat().st_size > 10_000
    assert b"moov" in mp4.path.read_bytes()[:4096], "faststart puts the index at the front"

    # GIF: the configured width and frame rate
    assert (gif.width, gif.fps) == (540, 15) and gif.frame_count >= 10 and not gif.padded
    with Image.open(gif.path) as image:
        assert image.format == "GIF" and image.size == (540, gif.height) and image.n_frames == gif.frame_count
    assert abs(gif.duration_ms - 6100) <= 100

    if samples_dir is not None:
        (samples_dir / "video.mp4").write_bytes(mp4.path.read_bytes())
        (samples_dir / "video.gif").write_bytes(gif.path.read_bytes())
        for name, number in (("video__frame_010.png", 10), ("video__frame_020.png", 20),
                             ("video__frame_110.png", 110)):
            (samples_dir / name).write_bytes(frames[number].read_bytes())
        for index, hold in enumerate(video.scene_holds):
            (samples_dir / f"video__scene_{index}_hold.png").write_bytes(hold.png)
