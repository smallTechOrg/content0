"""``content0 selfcheck``: a sample image and a two-second video on the real browser, ffmpeg and bundled fonts."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from content0.cli import selfcheck_render

pytestmark = [pytest.mark.browser, pytest.mark.video]


def test_selfcheck_renders_an_image_and_a_two_second_video(deps, settings, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings = settings.model_copy(update={"video_fps": 10})
    results = asyncio.run(selfcheck_render(settings, deps.files, tmp_path))
    assert [name for name, _, _ in results] == ["ffmpeg", "browser", "image", "fonts", "page", "video"]
    assert all(ok for _, ok, _ in results), results
