"""ffmpeg MP4 / GIF export and the carousel PDF. (Slice P1-C; ``ffmpeg_path`` is what ``GET /api/session``
uses to report whether video is available.)"""

from __future__ import annotations

import asyncio
import io
import shutil
import subprocess
import zlib
from pathlib import Path

from PIL import Image

from content0.config import Settings, get_settings
from content0.contracts.render import ExportInfo
from content0.design.color import is_hex
from content0.errors import RenderError

FRAME_PATTERN = "frame_%05d.png"
_FFMPEG_TIMEOUT_S = 600
_USUAL_LOCATIONS = ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg")
FFMPEG_MISSING_REASON = ("ffmpeg was not found. Install it (for example `brew install ffmpeg`) or set "
                         "CONTENT0_FFMPEG_PATH, then restart.")


def ffmpeg_path(settings: Settings) -> Path | None:
    """``CONTENT0_FFMPEG_PATH``, else ``PATH``, else the usual install locations (A45)."""
    if settings.ffmpeg_path is not None:
        return settings.ffmpeg_path if settings.ffmpeg_path.is_file() else None
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)
    for location in _USUAL_LOCATIONS:
        if Path(location).is_file():
            return Path(location)
    return None


def _frames(frames_dir: Path) -> list[Path]:
    frames = sorted(Path(frames_dir).glob("frame_*.png"))
    if not frames:
        raise RenderError("The video has no frames to encode.")
    return frames


def _binary() -> Path:
    found = ffmpeg_path(get_settings())
    if found is None:
        raise RenderError("The video could not be encoded.", hint=FFMPEG_MISSING_REASON)
    return found


async def _run(arguments: list[str]) -> None:
    def call() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True,  # noqa: S603
                              timeout=_FFMPEG_TIMEOUT_S, check=False)

    try:
        done = await asyncio.to_thread(call)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RenderError("The video could not be encoded.", hint=f"ffmpeg: {type(exc).__name__}") from exc
    if done.returncode != 0:
        tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RenderError("The video could not be encoded.", hint="ffmpeg: " + " | ".join(tail)[:400])


async def export_mp4(frames_dir: Path, fps: int, out: Path, *, pad_color: str) -> ExportInfo:
    """H.264, yuv420p, faststart, no audio. Pads an odd width or height by 1 px in ``pad_color`` (A09)."""
    if not is_hex(pad_color):
        raise RenderError("The padding colour of the video is not a colour.")
    if fps <= 0:
        raise RenderError("The frame rate of the video must be positive.")
    frames = _frames(frames_dir)
    with Image.open(frames[0]) as first:
        width, height = first.size
    out_width, out_height = width + width % 2, height + height % 2
    padded = (out_width, out_height) != (width, height)
    filters = []
    notes = []
    if padded:
        filters.append(f"pad={out_width}:{out_height}:0:0:color=0x{pad_color.lstrip('#')}")
        edges = " and ".join(name for name, odd in (("right", width % 2), ("bottom", height % 2)) if odd)
        notes.append(f"Padded by one pixel on the {edges} in the ground colour: the video format needs even "
                     f"dimensions ({width}×{height} became {out_width}×{out_height}).")
    filters += ["scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int",
                "format=yuv420p"]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    await _run([str(_binary()), "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(fps),
                "-start_number", "0", "-i", str(Path(frames_dir) / FRAME_PATTERN), "-vf", ",".join(filters),
                "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-color_range", "tv", "-r", str(fps), "-movflags", "+faststart", "-an", str(out)])
    return ExportInfo(path=out, bytes=out.stat().st_size, width=out_width, height=out_height,
                      duration_ms=round(len(frames) * 1000 / fps), fps=fps, frame_count=len(frames),
                      padded=padded, notes=notes)


async def export_gif(frames_dir: Path, fps: int, out: Path, *, width: int, gif_fps: int) -> ExportInfo:
    """A GIF ``width`` px wide at ``gif_fps``, with a palette made from the frames themselves."""
    if fps <= 0 or gif_fps <= 0 or width <= 0:
        raise RenderError("The frame rates and the width of the GIF must be positive.")
    _frames(frames_dir)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    graph = (f"fps={gif_fps},scale={width}:-1:flags=lanczos,split[a][b];"
             "[a]palettegen=stats_mode=full:reserve_transparent=0[p];"
             "[b][p]paletteuse=dither=none:diff_mode=rectangle")
    await _run([str(_binary()), "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(fps),
                "-start_number", "0", "-i", str(Path(frames_dir) / FRAME_PATTERN), "-filter_complex", graph,
                "-loop", "0", str(out)])
    with Image.open(out) as gif:
        out_width, out_height = gif.size
        count = int(getattr(gif, "n_frames", 1))
    return ExportInfo(path=out, bytes=out.stat().st_size, width=out_width, height=out_height,
                      duration_ms=round(count * 1000 / gif_fps), fps=gif_fps, frame_count=count)


def build_pdf(pngs: list[bytes]) -> bytes:
    """One PDF page per slide, in order. Each page is the slide's pixel size in points and holds the picture
    losslessly."""
    if not pngs:
        raise RenderError("The carousel has no slides to put in a PDF.")
    objects: list[bytes] = [b"", b""]          # 1 = catalog, 2 = pages; filled in below
    page_ids: list[int] = []
    for png in pngs:
        try:
            with Image.open(io.BytesIO(png)) as source:
                image = source.convert("RGB")
        except Exception as exc:
            raise RenderError("A slide could not be read for the PDF.") from exc
        width, height = image.size
        pixels = zlib.compress(image.tobytes(), 6)
        content = f"q {width} 0 0 {height} 0 0 cm /Im0 Do Q".encode("ascii")
        image_id = len(objects) + 1
        objects.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                       b"/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
                       % (width, height, len(pixels)) + pixels + b"\nendstream")
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /XObject "
                       b"<< /Im0 %d 0 R >> >> /Contents %d 0 R >>" % (width, height, image_id, image_id + 1))
        page_ids.append(image_id + 2)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (
        len(page_ids), b" ".join(b"%d 0 R" % page_id for page_id in page_ids))
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)
