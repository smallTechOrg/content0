"""Motion CSS: allow-list validation, the preset, the scene outline. (Slice P1-C.)

The model writes only how the parts of a page built by code move. What it may write (agent.md › Motion
video):

- at-rules: ``@keyframes`` only; at most 8 KB in all;
- selectors: ``[data-scene="n"] [data-part="…"]``, optionally with ``[data-item="k"]`` or ``:nth-child(k)``;
- in rules: ``animation`` and ``animation-*``, ``transform-origin``, and the starting values of ``opacity``,
  ``transform``, ``clip-path``;
- in keyframes: ``opacity``, ``transform``, ``clip-path``, ``stroke-dashoffset`` (and a timing function);
- delays are ``calc(var(--t0) + <n>ms)`` and the animation ends inside the intro window; one iteration; fill
  mode ``both`` or ``backwards`` (the brand motion uses ``backwards``: its end state is the element's own
  style, so nothing is left applied once a part has arrived and the resting frame equals the still);
- never: colours, fonts, sizes, positions, ``content``, ``url(``, ``@import``, ``!important``, other
  variables.
"""

from __future__ import annotations

import re

from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import MotionTokens
from content0.contracts.render import MotionIssue, OutlinePart, SceneOutline
from content0.contracts.specs import VideoSpec
from content0.render.video import INTRO_MS, build_timeline
from content0.render.visuals import visual_parts

MAX_CSS_BYTES = 8 * 1024
ANATOMY_PARTS: tuple[tuple[str, str], ...] = (
    ("logo", "logo"), ("series_label", "text"), ("headline", "text"), ("footer", "text"),
)
_RULE_PROPS = {"animation", "animation-name", "animation-duration", "animation-delay",
               "animation-timing-function", "animation-fill-mode", "animation-iteration-count",
               "animation-direction", "transform-origin", "opacity", "transform", "clip-path"}
_KEYFRAME_PROPS = {"opacity", "transform", "clip-path", "stroke-dashoffset", "animation-timing-function"}
_FORBIDDEN = (("url(", "url("), ("@import", "@import"), ("!important", "!important"),
              ("expression(", "expression("), ("\\", "a backslash escape"), ("<", "markup"), (">", "markup"),
              ("javascript:", "a script address"))
_SELECTOR = re.compile(
    r"""^\[data-scene=(["'])(\d+)\1\]\s+\[data-part=(["'])([a-z][a-z0-9_]*)\3\]"""
    r"""(?:\[data-item=(["'])\d+\5\]|:nth-child\(\d+\))?$""")
_KEYFRAME_NAME = re.compile(r"^-?[A-Za-z_][A-Za-z0-9_-]*$")
_KEYFRAME_STEP = re.compile(r"^(from|to|\d+(\.\d+)?%)$")
_DELAY = re.compile(r"^calc\(\s*var\(\s*--t0\s*\)\s*(?:\+\s*(\d+(?:\.\d+)?)(ms|s)\s*)?\)$|^var\(\s*--t0\s*\)$")
_TIME = re.compile(r"^(\d+(?:\.\d+)?|\.\d+)(ms|s)$")
_VALUE = re.compile(r"^[A-Za-z0-9\s.,%()+\-*/_]*$")
_VAR = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
_BAD_DIRECTIONS = {"reverse", "alternate", "alternate-reverse"}
_FILL_WORDS = {"forwards", "backwards", "both"}


def _issue(message: str) -> MotionIssue:
    return MotionIssue(kind="invalid_css", message=message)


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", css, flags=re.S)


def _blocks(css: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Top-level ``prelude { body }`` pairs, and what could not be read."""
    blocks: list[tuple[str, str]] = []
    problems: list[str] = []
    depth = 0
    start = 0
    prelude = ""
    body_start = 0
    for index, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                prelude = css[start:index].strip()
                body_start = index + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                problems.append("There is a closing brace with no opening brace.")
                depth = 0
                start = index + 1
            elif depth == 0:
                blocks.append((prelude, css[body_start:index]))
                start = index + 1
    if depth != 0:
        problems.append("A block is not closed.")
    rest = css[start:].strip() if depth == 0 else ""
    if rest:
        problems.append(f"Text outside any rule: {rest[:60]}")
    return blocks, problems


def _declarations(body: str) -> list[tuple[str, str]]:
    found = []
    for chunk in body.split(";"):
        if not chunk.strip():
            continue
        name, sep, value = chunk.partition(":")
        found.append((name.strip().lower(), value.strip()) if sep else (chunk.strip().lower(), ""))
    return found


def _split_top(value: str, separator: str) -> list[str]:
    """Split on a separator that is outside parentheses (whitespace when the separator is a space)."""
    parts: list[str] = []
    depth = 0
    current = ""
    for ch in value:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        is_sep = depth == 0 and (ch.isspace() if separator == " " else ch == separator)
        if is_sep:
            if current.strip():
                parts.append(current.strip())
            current = ""
        else:
            current += ch
    if current.strip():
        parts.append(current.strip())
    return parts


def _ms(match: re.Match[str], number_group: int = 1, unit_group: int = 2) -> float:
    number = float(match.group(number_group))
    return number * 1000 if match.group(unit_group) == "s" else number


def _delay_ms(value: str) -> float | None:
    match = _DELAY.match(value.strip())
    if match is None:
        return None
    return _ms(match) if match.group(1) else 0.0


def _check_value(prop: str, value: str, where: str, issues: list[MotionIssue]) -> None:
    if not value:
        issues.append(_issue(f"{where}: {prop} has no value."))
    elif not _VALUE.match(value):
        issues.append(_issue(f"{where}: the value of {prop} has characters that are not allowed."))
    for name in _VAR.findall(value):
        if name != "--t0":
            issues.append(_issue(f"{where}: the variable {name} is not allowed (only --t0)."))


def _check_keyframes(prelude: str, body: str, issues: list[MotionIssue]) -> None:
    name = prelude[len("@keyframes"):].strip()
    if not _KEYFRAME_NAME.match(name):
        issues.append(_issue(f"The keyframes name {name[:40]!r} is not a plain name."))
    steps, problems = _blocks(body)
    for problem in problems:
        issues.append(_issue(f"@keyframes {name[:40]}: {problem}"))
    if not steps:
        issues.append(_issue(f"@keyframes {name[:40]} has no steps."))
    for selector, declarations in steps:
        for step in (part.strip().lower() for part in selector.split(",")):
            if not _KEYFRAME_STEP.match(step):
                issues.append(_issue(f"@keyframes {name[:40]}: {step[:30]!r} is not a keyframe step."))
        for prop, value in _declarations(declarations):
            if prop not in _KEYFRAME_PROPS:
                issues.append(_issue(f"@keyframes {name[:40]}: the property {prop[:40]} is not allowed in "
                                     "keyframes (only opacity, transform, clip-path, stroke-dashoffset)."))
                continue
            _check_value(prop, value, f"@keyframes {name[:40]}", issues)
            if "var(" in value:
                issues.append(_issue(f"@keyframes {name[:40]}: variables are not allowed in keyframes."))


def _check_rule(prelude: str, body: str, parts: set[str], issues: list[MotionIssue]) -> None:
    where = prelude[:80]
    for selector in (part.strip() for part in prelude.split(",")):
        match = _SELECTOR.match(selector)
        if match is None:
            issues.append(_issue(f'The selector {selector[:80]!r} is not allowed: use [data-scene="n"] '
                                 '[data-part="…"], optionally with [data-item="k"] or :nth-child(k).'))
        elif match.group(4) not in parts:
            issues.append(_issue(f"The selector {selector[:80]!r} names a part this video does not have."))
    if "{" in body:
        issues.append(_issue(f"{where}: nested blocks are not allowed."))
        return
    animated = False
    fill_ok = False
    delays: list[float] = []
    durations: list[float] = []
    delay_stated = False
    for prop, value in _declarations(body):
        if prop not in _RULE_PROPS:
            issues.append(_issue(f"{where}: the property {prop[:40]} is not allowed."))
            continue
        _check_value(prop, value, where, issues)
        lowered = value.lower()
        if prop == "animation":
            animated = True
            for single in _split_top(value, ","):
                fills = []
                times = 0
                for token in _split_top(single, " "):
                    low = token.lower()
                    if low.startswith("calc(") or low.startswith("var("):
                        delay = _delay_ms(token)
                        delay_stated = True
                        if delay is None:
                            issues.append(_issue(f"{where}: the delay must be calc(var(--t0) + <n>ms)."))
                        else:
                            delays.append(delay)
                    elif _TIME.match(low):
                        times += 1
                        if times == 1:
                            durations.append(_ms(_TIME.match(low)))  # type: ignore[arg-type]
                        else:
                            delay_stated = True
                            issues.append(_issue(f"{where}: the delay must be calc(var(--t0) + <n>ms), not "
                                                 "a plain time."))
                    elif low in _FILL_WORDS:
                        fills.append(low)
                    elif low == "infinite" or re.fullmatch(r"\d+(\.\d+)?", low) and float(low) != 1:
                        issues.append(_issue(f"{where}: the animation must run exactly once."))
                    elif low in _BAD_DIRECTIONS:
                        issues.append(_issue(f"{where}: the animation direction {low} is not allowed."))
                    elif low == "paused":
                        issues.append(_issue(f"{where}: a paused animation is not allowed."))
                if fills in (["both"], ["backwards"]):
                    fill_ok = True
                elif fills:
                    issues.append(_issue(f"{where}: the fill mode must be both or backwards."))
        elif prop == "animation-delay":
            animated = delay_stated = True
            for single in _split_top(value, ","):
                delay = _delay_ms(single)
                if delay is None:
                    issues.append(_issue(f"{where}: the delay must be calc(var(--t0) + <n>ms)."))
                else:
                    delays.append(delay)
        elif prop == "animation-duration":
            animated = True
            for single in _split_top(lowered, ","):
                match = _TIME.match(single)
                if match is None:
                    issues.append(_issue(f"{where}: the duration must be a time in ms or s."))
                else:
                    durations.append(_ms(match))
        elif prop == "animation-iteration-count":
            animated = True
            if any(single.strip() not in ("1", "1.0") for single in lowered.split(",")):
                issues.append(_issue(f"{where}: the animation must run exactly once."))
        elif prop == "animation-fill-mode":
            animated = True
            if all(single.strip() in ("both", "backwards") for single in lowered.split(",")):
                fill_ok = True
            else:
                issues.append(_issue(f"{where}: the fill mode must be both or backwards."))
        elif prop == "animation-direction":
            animated = True
            if any(single.strip() != "normal" for single in lowered.split(",")):
                issues.append(_issue(f"{where}: the animation direction must be normal."))
        elif prop.startswith("animation-"):
            animated = True
    if not animated:
        return
    if not fill_ok:
        issues.append(_issue(f"{where}: the fill mode must be both or backwards."))
    if not delay_stated:
        issues.append(_issue(f"{where}: the animation needs a delay of calc(var(--t0) + <n>ms), so that it "
                             "starts with its scene."))
    if not durations:
        issues.append(_issue(f"{where}: the animation needs a duration."))
    elif max(delays, default=0.0) + max(durations) > INTRO_MS:
        issues.append(_issue(f"{where}: the animation ends after the intro window of {INTRO_MS} ms "
                             f"(delay {max(delays, default=0.0):g} ms + duration {max(durations):g} ms)."))


def validate_motion_css(css: str, parts: list[str], *, max_bytes: int = MAX_CSS_BYTES) -> list[MotionIssue]:
    """Allow-list of at-rules, selectors and properties (agent.md › Motion video). ``parts`` are the
    ``data-part`` values the video has. An empty list means the CSS may be used. (``max_bytes`` is the
    limit for model-written CSS; the preset of a video with many items is longer and is written by code.)"""
    issues: list[MotionIssue] = []
    if not css.strip():
        return [_issue("The motion is empty.")]
    if len(css.encode("utf-8")) > max_bytes:
        return [_issue(f"The motion CSS is larger than {max_bytes // 1024} KB.")]
    lowered = css.lower()
    for needle, label in _FORBIDDEN:
        if needle in lowered:
            issues.append(_issue(f"The motion CSS contains {label}, which is not allowed."))
    if issues:
        return issues
    blocks, problems = _blocks(_strip_comments(css))
    issues.extend(_issue(problem) for problem in problems)
    allowed = set(parts)
    rules = 0
    for prelude, body in blocks:
        if prelude.lower().startswith("@keyframes"):
            _check_keyframes(prelude, body, issues)
        elif prelude.startswith("@"):
            issues.append(_issue(f"The at-rule {prelude.split()[0][:30]} is not allowed (only @keyframes)."))
        else:
            rules += 1
            _check_rule(prelude, body, allowed, issues)
    if rules == 0 and not issues:
        issues.append(_issue("The motion has no animation rule."))
    return issues


def motion_parts(spec: VideoSpec) -> list[str]:
    """Every ``data-part`` value a video of this spec can have."""
    names = [name for name, _ in ANATOMY_PARTS]
    for scene in spec.scenes:
        for part in visual_parts(scene.slide):
            if part.part not in names:
                names.append(part.part)
    return names


_PRESET_KEYFRAMES = (
    "@keyframes c0-rise{from{opacity:0;transform:translateY(18px)}to{opacity:1;transform:none}}\n"
    "@keyframes c0-fade{from{opacity:0}to{opacity:1}}\n"
    "@keyframes c0-wipe{from{opacity:0;clip-path:inset(0 100% 0 0)}to{opacity:1;clip-path:inset(0 0 0 0)}}\n"
    "@keyframes c0-scale{from{opacity:0;transform:scale(0.92)}to{opacity:1;transform:none}}\n"
    "@keyframes c0-grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}\n"
    "@keyframes c0-draw{from{opacity:0;transform:scaleX(0)}to{opacity:1;transform:scaleX(1)}}\n"
    "@keyframes c0-pop{from{opacity:0;transform:scale(0.4)}to{opacity:1;transform:none}}\n"
)
_PRESET_DURATION = 520
NUMBER_DURATION = 900            # numbers count up over this long (the count-up reads the animation's progress)
EASINGS: dict[str, str] = {
    "standard": "cubic-bezier(0.2,0.7,0.2,1)",
    "gentle": "cubic-bezier(0.4,0,0.2,1)",
    "snappy": "cubic-bezier(0.16,1,0.3,1)",
    "linear": "linear",
}
_STYLE_DURATION = {"rise": 520, "fade": 600, "wipe": 640, "scale": 520}
_PRESET_ORIGIN = {"bar": "left center", "rule": "left center", "dot_row": "center"}


def _arrive(style: str, kind: str) -> str:
    """The keyframes a part of ``kind`` arrives with in the brand's ``style``."""
    if kind == "bar":
        return "c0-grow"
    if kind == "rule":
        return "c0-draw"
    if kind == "dot_row":
        return "c0-pop"
    if kind in ("card", "logo"):
        return "c0-fade"
    return {"rise": "c0-rise", "fade": "c0-fade", "wipe": "c0-wipe", "scale": "c0-scale"}[style]


def preset_motion(spec: VideoSpec, tokens: MotionTokens | None = None) -> str:
    """The brand motion: written by code from the design system's motion tokens (style, easing, stagger),
    overridden per video by ``spec.style``. Every part arrives inside the intro window: the logo, the label
    and the headline first, then the hero visual item by item (bars grow from their baseline, dots pop in
    one after another, numbers rise and count up), the footer last. Also the fallback when model-written
    motion does not pass."""
    tokens = tokens or MotionTokens()
    style = spec.style or tokens.style
    easing = EASINGS.get(tokens.easing, EASINGS["standard"])
    duration = _STYLE_DURATION.get(style, _PRESET_DURATION)
    last_start = INTRO_MS - duration
    lines = [_PRESET_KEYFRAMES.rstrip("\n")]

    def rule(scene: int, part: str, kind: str, delay: float, item: int | None = None) -> None:
        selector = f'[data-scene="{scene}"] [data-part="{part}"]'
        if item is not None:
            selector += f'[data-item="{item}"]'
        origin = f"transform-origin:{_PRESET_ORIGIN[kind]};" if kind in _PRESET_ORIGIN else ""
        length = NUMBER_DURATION if kind == "number" else duration
        start = max(0, min(INTRO_MS - length, round(delay)))
        lines.append(f"{selector}{{{origin}animation:{_arrive(style, kind)} {length}ms "
                     f"{easing} calc(var(--t0) + {start}ms) 1 backwards}}")

    for index, scene in enumerate(spec.scenes):
        rule(index, "logo", "logo", 0)
        rule(index, "series_label", "text", 60)
        rule(index, "headline", "text", 140)
        parts = visual_parts(scene.slide)
        most = max((part.items for part in parts), default=0)
        base = 320
        room = last_start - 80 - base
        step = min(float(tokens.stagger_ms), room / most) if most > 1 else 0.0
        offsets = {"card": 0, "text": 40, "number": 0, "bar": 80, "dot_row": 120, "rule": 60}
        for part in parts:
            offset = offsets.get(part.kind, 0)
            if part.items:
                for item in range(1, part.items + 1):
                    rule(index, part.part, part.kind, base + offset + (item - 1) * step, item)
            else:
                rule(index, part.part, part.kind, base + offset + (most * step if part.part in (
                    "axis", "attribution", "caption") else 0))
        rule(index, "footer", "text", last_start)
    return "\n".join(lines) + "\n"


def scene_outline(bundle: BrandBundle, spec: VideoSpec, size_key: str) -> list[SceneOutline]:
    """Parts, items and start times per scene, for the motion prompt. Parts are the ``data-part`` values of
    the page; items are numbered from 1 (``data-item``)."""
    design = bundle.design
    timeline = build_timeline(spec)
    mode = design.default_mode if design.default_mode in design.modes else next(iter(design.modes), None)
    # the logo part is there with or without an uploaded logo: without one it is the wordmark (A132)
    has_logo = design.region("logo") is not None and mode is not None
    footer_region = design.region("footer")
    outlines: list[SceneOutline] = []
    for scene, times in zip(spec.scenes, timeline.scenes, strict=True):
        parts: list[OutlinePart] = []
        if has_logo:
            parts.append(OutlinePart(part="logo", kind="logo"))
        if design.region("series_label") is not None and scene.slide.series_label.strip():
            parts.append(OutlinePart(part="series_label", kind="text"))
        if design.region("headline") is not None:
            parts.append(OutlinePart(part="headline", kind="text"))
        if design.region("hero_visual") is not None:
            parts.extend(visual_parts(scene.slide))
        if footer_region is not None and ((scene.slide.footer.source or "").strip()
                                          or (footer_region.missing_text or "").strip()):
            parts.append(OutlinePart(part="footer", kind="text"))
        outlines.append(SceneOutline(scene=times.index, start_ms=times.start_ms, hold_ms=times.hold_ms,
                                     parts=parts))
    return outlines
