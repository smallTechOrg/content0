"""Pipeline step ``design``: the words and data on the image, carousel or storyboard.

The model writes text only. Code applies what the request fixed (series label, source, basis, visual type,
slide count, duration), checks the spec against the brand's rules and sends violations back once.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from content0.agent import blocks
from content0.agent.state import AssetDraft, PostState, Run
from content0.agent.steps import fix
from content0.contracts.design_system import DesignSystem
from content0.contracts.preflight import SpecViolation
from content0.contracts.specs import (
    AnySpec,
    CarouselSpec,
    CompareBar,
    CompareBarsVisual,
    Footer,
    HeroNumberVisual,
    Motion,
    QuoteVisual,
    RankedBar,
    RankedBarsVisual,
    Scene,
    SlideSpec,
    StatRow,
    StatRowsVisual,
    Step,
    StepsVisual,
    VideoSpec,
    slides_of,
    spec_model_for,
)
from content0.design.defaults import visual_options
from content0.llm.client import LLMError, LLMInvalidOutput
from content0.logging import get_logger
from content0.preflight.spec_check import check_spec
from content0.preflight.text import share_stated
from content0.render.video import INTRO_MS, SCENE_FADE_MS

log = get_logger(__name__)

IMAGE_BATCH = 4
_VISUAL_MODELS: dict[str, type[BaseModel]] = {
    "hero_number": HeroNumberVisual, "stat_rows": StatRowsVisual, "compare_bars": CompareBarsVisual,
    "ranked_bars": RankedBarsVisual, "steps": StepsVisual, "quote": QuoteVisual,
}
_ITEM_MODELS: dict[str, tuple[str, type[BaseModel]]] = {
    "stat_rows": ("rows", StatRow), "compare_bars": ("bars", CompareBar), "ranked_bars": ("bars", RankedBar),
    "steps": ("steps", Step),
}


class _Option(blocks.Reply):
    spec: dict[str, Any]
    note: str = ""


class _ImagePost(blocks.Reply):
    id: str
    options: list[_Option] = Field(min_length=1)


class _ImageReply(blocks.Reply):
    posts: list[_ImagePost]


class _CarouselReply(blocks.Reply):
    slides: list[dict[str, Any]] = Field(min_length=1)
    note: str = ""


class _VideoReply(blocks.Reply):
    scenes: list[dict[str, Any]] = Field(min_length=1)
    note: str = ""


# --- from the model's JSON to a valid spec -----------------------------------------------------------------

def _keep(model: type[BaseModel], data: Any) -> Any:
    """Drop keys the model does not have (specs forbid unknown keys; the model may add harmless ones)."""
    if not isinstance(data, dict):
        return data
    return {key: value for key, value in data.items() if key in model.model_fields}


def _clean_visual(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    model = _VISUAL_MODELS.get(str(data.get("type")))
    if model is None:
        return data
    kept = _keep(model, data)
    items = _ITEM_MODELS.get(str(data.get("type")))
    if items is not None and isinstance(kept.get(items[0]), list):
        kept[items[0]] = [_keep(items[1], item) for item in kept[items[0]]]
    for name in ("attribution", "axis_label"):
        if isinstance(kept.get(name), str) and not kept[name].strip():
            kept[name] = None
    if kept.get("caption") is None and "caption" in kept:
        kept["caption"] = ""
    return kept


def _clean_slide(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    kept = _keep(SlideSpec, data)
    if "visual" in kept:
        kept["visual"] = _clean_visual(kept["visual"])
    if isinstance(kept.get("footer"), dict):
        kept["footer"] = _keep(Footer, kept["footer"])
    elif "footer" in kept:
        kept.pop("footer")
    if kept.get("series_label") is None:
        kept.pop("series_label", None)
    if isinstance(kept.get("highlight"), str):
        kept["highlight"] = [kept["highlight"]]
    elif kept.get("highlight") is None:
        kept.pop("highlight", None)
    for name in ("headline", "series_label"):
        if isinstance(kept.get(name), str):
            kept[name] = " ".join(kept[name].split())
    return kept


def clean_raw(kind: str, raw: Any) -> Any:
    if not isinstance(raw, dict):
        return raw
    if kind == "carousel":
        slides = raw.get("slides")
        return {"slides": [_clean_slide(slide) for slide in slides] if isinstance(slides, list) else slides}
    if kind == "video":
        scenes = raw.get("scenes")
        if not isinstance(scenes, list):
            return {"scenes": scenes}
        cleaned = []
        for scene in scenes:
            if isinstance(scene, dict):
                slide = scene.get("slide") if "slide" in scene else scene
                item: dict[str, Any] = {"slide": _clean_slide(slide)}
                hold = scene.get("hold_ms")
                if isinstance(hold, int | float) and not isinstance(hold, bool):
                    item["hold_ms"] = int(max(1500, min(6000, hold)))
                cleaned.append(item)
            else:
                cleaned.append(scene)
        return {"scenes": cleaned}
    return _clean_slide(raw)


def schema_errors(exc: ValidationError) -> list[str]:
    lines = []
    for error in exc.errors()[:10]:
        location = ".".join(str(part) for part in error["loc"]) or "(the design)"
        lines.append(f"The design does not have the required shape at {location}: {error['msg']}.")
    return lines


def parse_spec(kind: str, raw: Any) -> tuple[AnySpec | None, list[str]]:
    try:
        return spec_model_for(kind).model_validate(clean_raw(kind, raw)), []
    except ValidationError as exc:
        return None, schema_errors(exc)


# --- what code decides ---------------------------------------------------------------------------------------

def _normalise_slide(post: PostState, slide: SlideSpec) -> None:
    design: DesignSystem = post.bundle.design
    direction, plan = post.request.direction, post.plan
    label = blocks.series_label_for(post)
    if design.region("series_label") is None:
        slide.series_label = ""
    elif label:
        slide.series_label = label
    else:
        tagline = post.bundle.profile.tagline or ""
        same = tagline and "".join(ch for ch in slide.series_label.casefold() if ch.isalnum()) == "".join(
            ch for ch in tagline.casefold() if ch.isalnum())
        slide.series_label = "" if same else slide.series_label.strip()[:40]
    source = direction.source or (plan.source if plan else None)
    basis = direction.basis or (plan.basis if plan else None)
    slide.footer = Footer(source=source, basis=basis if source else None) if design.region("footer") else Footer()

    region = design.region("headline")
    limit = region.highlight.max if region is not None and region.highlight is not None else 0
    headline = slide.headline.casefold()
    kept = [phrase.strip() for phrase in slide.highlight if phrase.strip() and phrase.strip().casefold() in headline]
    slide.highlight = list(dict.fromkeys(kept))[:limit]

    visual = slide.visual
    options = visual_options(design, visual.type)
    if visual.type == "stat_rows":
        for row in visual.rows:
            stated = share_stated(row.value)
            if stated is not None and 0 <= stated <= 100:
                row.percent = round(stated, 2)
    elif visual.type == "compare_bars":
        roles = [str(role) for role in options.get("changed_roles") or []]
        if roles and visual.changed_role not in roles:
            visual.changed_role = roles[0]
        if visual.bars[0].value == visual.bars[1].value:
            visual.moved = False
    elif visual.type == "ranked_bars":
        key = visual.bars[min(visual.key_index, len(visual.bars) - 1)]
        if options.get("sort") == "desc":
            visual.bars = sorted(visual.bars, key=lambda bar: -bar.value)
        visual.key_index = next(index for index, bar in enumerate(visual.bars) if bar is key)
    elif visual.type == "quote" and options.get("attribution") is False:
        visual.attribution = None


def normalise(post: PostState, spec: AnySpec) -> AnySpec:
    """Apply everything code decides to a spec the model (or a person's instruction) produced."""
    for slide in slides_of(spec):
        _normalise_slide(post, slide)
    duration = post.request.direction.duration_s
    if isinstance(spec, VideoSpec) and duration:
        count = len(spec.scenes)
        room = duration * 1000 - count * INTRO_MS - (count - 1) * SCENE_FADE_MS
        total = sum(scene.hold_ms for scene in spec.scenes) or 1
        for scene in spec.scenes:
            scene.hold_ms = int(max(1500, min(6000, round(scene.hold_ms * room / total))))
    return spec


def violations_of(post: PostState, spec: AnySpec) -> list[SpecViolation]:
    """``check_spec`` plus what the request fixed."""
    found = list(check_spec(post.bundle, spec, post.source_texts()))
    direction = post.request.direction
    if direction.visual_type:
        for index, slide in enumerate(slides_of(spec)):
            if slide.visual.type != direction.visual_type:
                found.append(SpecViolation(rule="visual_allowed", slide_index=index,
                                           message=f"The visual is \"{slide.visual.type}\" but the request fixes "
                                                   f"the visual type \"{direction.visual_type}\"."))
    if isinstance(spec, CarouselSpec) and direction.slide_count and len(spec.slides) != direction.slide_count:
        found.append(SpecViolation(rule="visual_allowed",
                                   message=f"The carousel has {len(spec.slides)} slides but the request fixes "
                                           f"{direction.slide_count}."))
    return found


def placeholder_spec(post: PostState, kind: str) -> AnySpec:
    """A valid, honest stand-in stored with a failed asset (a spec is always stored)."""
    plan = post.plan
    headline = blocks.clip((plan.title if plan and plan.title else post.request.topic) or "Untitled", 140)
    text = blocks.clip(plan.key_message if plan else post.request.topic, 400)
    slide = SlideSpec(headline=headline, visual=QuoteVisual(type="quote", text=text))
    if kind == "carousel":
        return CarouselSpec(slides=[slide.model_copy(deep=True) for _ in range(3)])
    if kind == "video":
        return VideoSpec(scenes=[Scene(slide=slide)], motion=Motion())
    return slide


def failed_asset(post: PostState, kind: str, option_index: int, message: str,
                 code: str = "design_failed") -> AssetDraft:
    asset = AssetDraft(kind=kind, option_index=option_index, spec=placeholder_spec(post, kind), mode=post.mode)
    asset.fail(code, message, "Use Refine on the visual, or change the direction and regenerate.")
    return asset


async def settle(run: Run, post: PostState, kind: str, option_index: int, raw: Any, note: str) -> AssetDraft:
    """From the model's JSON to an asset draft: validate, apply what code decides, check the brand's rules,
    and send violations back once. An asset that still has no valid spec is ``failed`` with the reason."""
    spec, errors = parse_spec(kind, raw)
    violations: list[SpecViolation] = []
    if spec is not None:
        normalise(post, spec)
        violations = violations_of(post, spec)
    if errors or violations:
        current = blocks.spec_json(spec) if spec is not None else json.dumps(raw, ensure_ascii=False, indent=1)[:12000]
        lines = errors + fix.violation_lines(kind, violations)
        try:
            fixed_raw, fixed_note = await fix.design_fix(run, post, kind, current, lines)
        except LLMError as exc:
            log.warning("design_fix_failed", error=exc.code)
            fixed_raw, fixed_note = None, ""
        if fixed_raw is not None:
            fixed, fixed_errors = parse_spec(kind, fixed_raw)
            if fixed is not None:
                normalise(post, fixed)
                remaining = violations_of(post, fixed)
                if spec is None or len(remaining) <= len(violations):
                    spec, violations = fixed, remaining
                    note = "\n".join(part for part in (note, fixed_note) if part)
            elif spec is None:
                errors = fixed_errors
    if spec is None:
        return failed_asset(post, kind, option_index,
                            "The designer did not return a usable design: " + " ".join(errors[:2]))
    if isinstance(spec, VideoSpec):
        spec.motion = Motion()
    return AssetDraft(kind=kind, option_index=option_index, spec=spec, note=note.strip(), mode=post.mode,
                      violations=violations)


# --- the calls -------------------------------------------------------------------------------------------------

def option_count(post: PostState) -> int:
    """A05: single images get ``process.design_options`` options, at most 2; a forced visual type gives one."""
    if post.request.direction.visual_type:
        return 1
    return max(1, min(2, int(post.bundle.design.process.design_options)))


def _post_entry(item_id: str, post: PostState, heading: bool = True) -> str:
    lines = [f"### POST {item_id}"] if heading else []
    if post.format == "image":
        count = option_count(post)
        lines.append(f"Options to return: {count}")
    lines += [f"TOPIC\n{post.request.topic.strip()}", f"PLAN\n{blocks.plan_lines(post)}",
              blocks.direction_block(post), f"CAPTIONS\n{blocks.captions_copy(post)}"]
    if heading:
        lines += [blocks.facts_block(post.facts), "FIXED FOR THIS POST\n" + blocks.post_rules(post)]
    return "\n\n".join(lines)


async def design_image_batch(run: Run, posts: list[PostState]) -> None:
    """Up to four image posts of one brand in one call. Raises ``LLMError`` when a post got no option."""
    ids = {f"p{number}": post for number, post in enumerate(posts, start=1)}
    reply: _ImageReply = await blocks.ask(run, posts[0].bundle, "design_image", {
        "visuals": blocks.visuals_block(posts[0].bundle),
        "rules": blocks.rules_block(posts[0].bundle),
        "posts": "\n\n".join(_post_entry(item_id, post) for item_id, post in ids.items()),
    }, schema=_ImageReply, temperature=0.6)
    by_id = {item.id.strip().lower(): item for item in reply.posts}
    if len(ids) == 1 and len(reply.posts) == 1:
        by_id.setdefault("p1", reply.posts[0])
    if any(item_id not in by_id for item_id in ids):
        raise LLMInvalidOutput("The designer skipped some posts.")
    for item_id, post in ids.items():
        options = by_id[item_id].options[:option_count(post)]
        post.assets = [await settle(run, post, "image", index, option.spec, option.note)
                       for index, option in enumerate(options)]


async def design_single(run: Run, posts: list[PostState]) -> None:
    """A carousel or a video storyboard: one post per call."""
    post = posts[0]
    direction = post.request.direction
    values = {"facts": blocks.facts_block(post.facts), "visuals": blocks.visuals_block(post.bundle),
              "rules": blocks.design_rules(post), "post": _post_entry("p1", post, heading=False)}
    if post.format == "carousel":
        values["slide_count"] = (f"Write exactly {direction.slide_count} slides (fixed by the request)."
                                 if direction.slide_count else
                                 "Write 3 to 10 slides: as many as the content has distinct points, usually 4 to 6.")
        reply: _CarouselReply = await blocks.ask(run, post.bundle, "design_carousel", values,
                                                 schema=_CarouselReply, temperature=0.6)
        raw: dict[str, Any] = {"slides": reply.slides}
    else:
        seconds = f" The video will be {direction.duration_s} seconds long." if direction.duration_s else ""
        values["scene_count"] = f"Write 1 to 5 scenes; 2 or 3 is usual.{seconds}"
        reply_video: _VideoReply = await blocks.ask(run, post.bundle, "design_video", values,
                                                    schema=_VideoReply, temperature=0.6)
        raw = {"scenes": reply_video.scenes}
        reply = reply_video  # type: ignore[assignment]
    post.assets = [await settle(run, post, post.format, 0, raw, reply.note)]


def asset_failed(post: PostState, error: Exception) -> None:
    """The design call failed for this post: the asset is saved ``failed``; captions and the post are kept."""
    message = getattr(error, "message", "") or "The designer could not be reached."
    post.assets = [failed_asset(post, post.format, 0, f"The design could not be written: {message}")]
