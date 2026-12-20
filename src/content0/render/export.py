"""ffmpeg MP4 / GIF export and the carousel PDF. (Slice P1-C fills in the exports; ``ffmpeg_path`` is
complete because ``GET /api/session`` reports whether video is available.)"""

from __future__ import annotations

import shutil
from pathlib import Path

from content0.config import Settings
from content0.contracts.render import ExportInfo

_OWNER = "P1-C: render/export.py"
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


async def export_mp4(frames_dir: Path, fps: int, out: Path, *, pad_color: str) -> ExportInfo:
    """H.264, yuv420p, faststart, no audio. Pads an odd width or height by 1 px in ``pad_color`` (A09)."""
    raise NotImplementedError(_OWNER)


async def export_gif(frames_dir: Path, fps: int, out: Path, *, width: int, gif_fps: int) -> ExportInfo:
    raise NotImplementedError(_OWNER)


def build_pdf(pngs: list[bytes]) -> bytes:
    """One PDF page per slide, in order."""
    raise NotImplementedError(_OWNER)
