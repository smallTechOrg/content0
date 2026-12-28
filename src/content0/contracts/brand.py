"""Brand profile, provenance and the bundle the renderer, preflight and agent read."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from content0.contracts.base import ApiModel, Channel, Contract, UtcDateTime
from content0.contracts.design_system import DesignIssue, DesignSystem, FontResolution


class Voice(Contract):
    description: str = ""
    traits: list[str] = []
    do: list[str] = []
    dont: list[str] = []


class Audience(Contract):
    name: str
    description: str = ""


class Offering(Contract):
    name: str
    description: str = ""
    priority: int = 1


class Pillar(Contract):
    name: str
    description: str = ""
    share: float = Field(default=0, ge=0, le=1)


class Series(Contract):
    label: str
    description: str = ""


class ProfileChannel(Contract):
    channel: Channel
    status: Literal["active", "planned"] = "active"
    notes: str = ""


class ExamplePost(Contract):
    channel: Channel
    text: str


class Hashtags(Contract):
    always: list[str] = []
    never: list[str] = []
    max_per_post: int = Field(default=5, ge=0, le=30)


class BrandProfile(Contract):
    name: str
    tagline: str | None = None
    summary: str = ""
    language: str = "en"
    voice: Voice = Voice()
    audience: list[Audience] = []
    offerings: list[Offering] = []
    pillars: list[Pillar] = []
    series: list[Series] = []
    channels: list[ProfileChannel] = []
    example_posts: list[ExamplePost] = []
    hashtags: Hashtags = Hashtags()
    logo_rules: list[str] = []
    goals: list[str] = []


ProvenanceStatus = Literal["source", "inferred", "default", "manual"]


class ProvenanceEntry(ApiModel):
    status: ProvenanceStatus
    source_id: str | None = None
    quote: str | None = None
    note: str | None = None
    updated_at: UtcDateTime


ProvenanceMap = dict[str, ProvenanceEntry]   # key = JSON pointer into {"profile": …, "design_system": …}


class FontRef(Contract):
    id: str
    family: str
    weight_min: int
    weight_max: int
    style: Literal["normal", "italic"]
    file_id: str
    source: Literal["bundled", "upload"]


class LogoRef(Contract):
    ground: Literal["light", "dark"]
    file_id: str
    format: Literal["svg", "png"]
    width: int
    height: int


class BrandBundle(Contract):
    """Everything the renderer, preflight and agent need about a brand."""

    brand_id: str
    brand_name: str
    version_id: str
    version: int
    profile: BrandProfile
    design: DesignSystem
    fonts: list[FontRef]
    logos: dict[str, LogoRef]            # key = ground ("light" | "dark")


class ProposalData(Contract):
    profile: BrandProfile
    design_system: DesignSystem
    provenance: dict[str, ProvenanceEntry]
    issues: list[DesignIssue]
    font_resolution: list[FontResolution]
    unmapped: list[str]
