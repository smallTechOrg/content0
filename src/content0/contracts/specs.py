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
    source: Literal["llm", "preset"] = "preset"
    css: str = ""
    note: str = ""


class VideoSpec(Contract):
    scenes: list[Scene] = Field(min_length=1, max_length=5)
    motion: Motion = Motion()


AnySpec = ImageSpec | CarouselSpec | VideoSpec


def spec_model_for(kind: str) -> type[SlideSpec] | type[CarouselSpec] | type[VideoSpec]:
    """The spec model of an asset kind (``image``, ``carousel``, ``video``)."""
    return {"image": SlideSpec, "carousel": CarouselSpec, "video": VideoSpec}[kind]


def slides_of(spec: AnySpec) -> list[SlideSpec]:
    """Every slide of a spec, in order: one for an image, the slides, or each scene's slide."""
    if isinstance(spec, CarouselSpec):
        return list(spec.slides)
    if isinstance(spec, VideoSpec):
        return [scene.slide for scene in spec.scenes]
    return [spec]
