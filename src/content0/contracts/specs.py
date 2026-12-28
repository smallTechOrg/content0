"""On-image content: what the designer step writes and a person edits. Text only (agent.md)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from content0.contracts.base import Contract


class HeroNumberVisual(Contract):
    type: Literal["hero_number"]
    value: str = Field(max_length=24)
    caption: str = Field(default="", max_length=200)


class StatRow(Contract):
    value: str = Field(max_length=24)
    percent: float = Field(ge=0, le=100)
    caption: str = Field(default="", max_length=160)


class StatRowsVisual(Contract):
    type: Literal["stat_rows"]
    rows: list[StatRow] = Field(min_length=1, max_length=6)


class CompareBar(Contract):
    label: str = Field(max_length=60)
    value_text: str = Field(max_length=24)
    value: float


class CompareBarsVisual(Contract):
    type: Literal["compare_bars"]
    bars: list[CompareBar] = Field(min_length=2, max_length=2)
    changed_index: int = Field(default=1, ge=0, le=1)
    changed_role: str = "highlight"   # one of the type's changed_roles in the design system
    moved: bool = True                # False: both bars in the unchanged role, no arrow
    axis_label: str | None = Field(default=None, max_length=80)


class RankedBar(Contract):
    label: str = Field(max_length=60)
    value_text: str = Field(max_length=24)
    value: float


class RankedBarsVisual(Contract):
    type: Literal["ranked_bars"]
    bars: list[RankedBar] = Field(min_length=1, max_length=12)
    key_index: int = Field(default=0, ge=0)


class Step(Contract):
    title: str = Field(max_length=80)
    detail: str | None = Field(default=None, max_length=200)


class StepsVisual(Contract):
    type: Literal["steps"]
    steps: list[Step] = Field(min_length=1, max_length=10)


class QuoteVisual(Contract):
    type: Literal["quote"]
    text: str = Field(max_length=400)
    attribution: str | None = Field(default=None, max_length=120)


Visual = Annotated[
    HeroNumberVisual | StatRowsVisual | CompareBarsVisual | RankedBarsVisual | StepsVisual | QuoteVisual,
    Field(discriminator="type"),
]


class Footer(Contract):
    source: str | None = None
    basis: str | None = None


class SlideSpec(Contract):
    """One picture that follows the anatomy."""

    series_label: str = Field(default="", max_length=40)
    headline: str = Field(max_length=140)
    highlight: list[str] = []      # phrases that occur in the headline
    visual: Visual
    footer: Footer = Footer()


ImageSpec = SlideSpec


class CarouselSpec(Contract):
    slides: list[SlideSpec] = Field(min_length=3, max_length=10)


class Scene(Contract):
    slide: SlideSpec
    hold_ms: int = Field(default=2500, ge=1500, le=6000)


class Motion(Contract):
    # "brand": the brand's motion written by code, chosen on purpose ("Make a video", the editor, P3-B);
    # "preset": the same motion used because model-written motion did not pass (disclosed)
    source: Literal["llm", "preset", "brand"] = "preset"
    css: str = ""
    note: str = ""


class VideoSpec(Contract):
    scenes: list[Scene] = Field(min_length=1, max_length=5)
    motion: Motion = Motion()
    # Phase 3 (P3-B): the video editor's controls; None = the brand's motion tokens
    speed: float = Field(default=1.0, ge=0.5, le=2.0)     # 2.0 plays twice as fast
    style: Literal["rise", "fade", "wipe", "scale"] | None = None
    transition: Literal["fade", "slide", "wipe"] | None = None


class AnimationSpec(Contract):
    """A custom looping animation from a prompt (Phase 3, P3-B). Code builds the page around it: the brand's
    ground, fonts and colours as CSS variables, the logo or wordmark and the footer from the anatomy, and a
    clipped stage inside the margins. The model writes only the stage: its markup, CSS and an optional
    ``frame(t)`` script, all driven by one clock so that every frame can be rendered exactly."""

    prompt: str = Field(max_length=2000)
    title: str = Field(default="", max_length=140)
    html: str = Field(default="", max_length=60_000)
    css: str = Field(default="", max_length=60_000)
    js: str = Field(default="", max_length=60_000)
    loop_ms: int = Field(default=6000, ge=2000, le=12000)
    footer: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=600)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    attempts: int = 0                   # model calls it took (1 = passed first time)
    issues: list[str] = []              # what the last check still found (empty = passed)


AnySpec = ImageSpec | CarouselSpec | VideoSpec | AnimationSpec


def spec_model_for(kind: str) -> type[SlideSpec] | type[CarouselSpec] | type[VideoSpec] | type[AnimationSpec]:
    """The spec model of an asset kind (``image``, ``carousel``, ``video``, ``animation``)."""
    return {"image": SlideSpec, "carousel": CarouselSpec, "video": VideoSpec, "animation": AnimationSpec}[kind]


def slides_of(spec: AnySpec) -> list[SlideSpec]:
    """Every slide of a spec, in order: one for an image, the slides, or each scene's slide. An animation has
    none (its words live in its own markup and are checked in the browser)."""
    if isinstance(spec, AnimationSpec):
        return []
    if isinstance(spec, CarouselSpec):
        return list(spec.slides)
    if isinstance(spec, VideoSpec):
        return [scene.slide for scene in spec.scenes]
    return [spec]
