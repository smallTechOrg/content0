"""Video timeline, frame stepping and scene holds (A28), and the pixel comparisons of the render check."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageChops

from content0.contracts.specs import VideoSpec

INTRO_MS = 1400          # time a scene's parts get to arrive
SCENE_FADE_MS = 300      # fade-out of every scene but the last
MIN_TOTAL_MS = 6000      # A08
MAX_TOTAL_MS = 20000
MIN_HOLD_MS = 300        # a hold is never scaled below this

STATIC_MIN_SHARE = 0.01          # a scene's first frame must differ from its hold frame in this share of pixels
FINAL_MAX_SHARE = 0.001          # a hold frame may differ from the still in at most this share of pixels
FINAL_CHANNEL_TOLERANCE = 8      # ... by more than this much per channel (of 255)

# Runs in the page: pause every animation and put it at time ``t`` (ms).
# The list is taken once, at the first seek (time 0, when every animation is still current): an animation
# that has finished and fills only backwards is no longer returned by getAnimations().
SEEK_JS = """async (t) => {
  if (!window.__c0anims) window.__c0anims = document.getAnimations();
  const list = window.__c0anims;
  for (const a of list) { a.pause(); a.currentTime = t; }
  await Promise.all(list.map((a) => a.ready.catch(() => null)));
  for (const a of list) { a.currentTime = t; }
  if (window.__c0tick) window.__c0tick();
  return list.length;
}"""


@dataclass(frozen=True)
class SceneTime:
    index: int
    start_ms: int        # the scene becomes visible; ``--t0``
    hold_ms: int         # after scaling
    hold_from_ms: int    # the parts have arrived
    hold_to_ms: int      # the fade-out begins (or the video ends)
    end_ms: int          # the scene is gone

    @property
    def hold_frame_ms(self) -> int:
        return (self.hold_from_ms + self.hold_to_ms) // 2


@dataclass(frozen=True)
class Timeline:
    scenes: tuple[SceneTime, ...]
    total_ms: int

    def frame_count(self, fps: int) -> int:
        return max(1, round(self.total_ms * fps / 1000))

    def frame_time(self, frame: int, fps: int) -> float:
        return frame * 1000 / fps


def build_timeline(spec: VideoSpec, *, min_ms: int = MIN_TOTAL_MS, max_ms: int = MAX_TOTAL_MS) -> Timeline:
    """A scene is visible from its start, gets ``INTRO_MS`` for its parts to arrive, holds, and (except the
    last) fades out over ``SCENE_FADE_MS``. The total is clamped to ``min_ms``..``max_ms`` by scaling the
    holds (A08)."""
    count = len(spec.scenes)
    fixed = count * INTRO_MS + (count - 1) * SCENE_FADE_MS
    holds = [scene.hold_ms for scene in spec.scenes]
    wanted = fixed + sum(holds)
    target = max(min_ms, min(max(max_ms, min_ms), wanted))
    if target != wanted and sum(holds) > 0:
        scale = max(0.0, (target - fixed)) / sum(holds)
        holds = [max(MIN_HOLD_MS, round(hold * scale)) for hold in holds]
        drift = target - fixed - sum(holds)
        if holds[-1] + drift >= MIN_HOLD_MS:
            holds[-1] += drift
    scenes: list[SceneTime] = []
    cursor = 0
    for index, hold in enumerate(holds):
        hold_from = cursor + INTRO_MS
        hold_to = hold_from + hold
        last = index == count - 1
        end = hold_to if last else hold_to + SCENE_FADE_MS
        scenes.append(SceneTime(index=index, start_ms=cursor, hold_ms=hold, hold_from_ms=hold_from,
                                hold_to_ms=hold_to, end_ms=end))
        cursor = end
    return Timeline(scenes=tuple(scenes), total_ms=cursor)


_LEAVE: dict[str, tuple[str, str]] = {     # a scene that leaves: (while shown, when gone)
    "fade": ("opacity:1", "opacity:0"),
    "slide": ("opacity:1;transform:none", "opacity:0;transform:translateX(-8%)"),
    "wipe": ("opacity:1;clip-path:inset(0 0 0 0)", "opacity:1;clip-path:inset(0 0 0 100%)"),
}


def timeline_css(timeline: Timeline, transition: str = "fade") -> str:
    """The scene timeline, written by code: which scene is visible when, and how it leaves (the brand's
    scene transition: fade, slide or wipe)."""
    shown, gone = _LEAVE.get(transition, _LEAVE["fade"])
    total = max(1, timeline.total_ms)

    def at(ms: float) -> str:
        return f"{max(0.0, min(100.0, ms / total * 100)):.4f}%"

    rules: list[str] = []
    last = len(timeline.scenes) - 1
    for scene in timeline.scenes:
        frames: list[str] = []
        if scene.start_ms > 0:
            frames.append(f"0%,{at(scene.start_ms - 0.5)}{{opacity:0}}")
            frames.append(f"{at(scene.start_ms)}{{opacity:1}}")
        else:
            frames.append("0%{opacity:1}")
        if scene.index == last:
            frames.append("100%{opacity:1}")
        else:
            frames.append(f"{at(scene.hold_to_ms)}{{{shown}}}")
            frames.append(f"{at(scene.end_ms)},100%{{{gone}}}")
        name = f"c0-scene-{scene.index}"
        rules.append(f"@keyframes {name}{{{''.join(frames)}}}")
        rules.append(f'.slide[data-scene="{scene.index}"]{{animation:{name} {total}ms linear 0ms 1 both}}')
    return "\n".join(rules)


def _rgb(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png)).convert("RGB")


def changed_share(a_png: bytes, b_png: bytes, tolerance: int = 0) -> float:
    """The share of pixels whose largest channel difference is above ``tolerance`` (1.0 for unequal
    sizes)."""
    a, b = _rgb(a_png), _rgb(b_png)
    if a.size != b.size:
        return 1.0
    red, green, blue = ImageChops.difference(a, b).split()
    worst = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    histogram = worst.histogram()
    changed = sum(histogram[tolerance + 1:])
    return changed / float(a.size[0] * a.size[1])
