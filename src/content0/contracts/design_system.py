"""The design system: the only thing the renderer and preflight read about a brand (agent.md).

The models enforce types, vocabularies and hard numeric bounds. Counts and cross-references (palette size,
required roles, unknown tokens, fonts with no file, …) are reported by ``design/validate.py`` as
``DesignIssue``s, so an incomplete proposal can still be stored, shown and edited.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, get_args

from pydantic import Field

from content0.contracts.base import ApiModel, Channel, Contract

ColorRole = Literal[
    "ground", "text", "highlight",
    "muted_text", "line", "on_highlight", "card_ground", "card_border",
    "neutral_mark", "empty_mark", "positive_mark", "negative_mark", "pending_mark",
]
REQUIRED_COLOR_ROLES: tuple[str, ...] = ("ground", "text", "highlight")
COLOR_ROLES: tuple[str, ...] = get_args(ColorRole)

TextRoleName = Literal[
    "headline", "label", "body", "footer",
    "caption", "hero_number", "stat_number", "step_number", "axis", "quote",
]
REQUIRED_TEXT_ROLES: tuple[str, ...] = ("headline", "label", "body", "footer")
TEXT_ROLES: tuple[str, ...] = get_args(TextRoleName)

AnatomyPart = Literal[
    "logo", "series_label", "headline", "subhead", "hero_visual", "cta", "footer", "page_indicator",
]
ANATOMY_PARTS: tuple[str, ...] = get_args(AnatomyPart)
Slot = Literal["top", "upper", "middle", "lower", "bottom"]
SLOTS: tuple[str, ...] = get_args(Slot)
Flow = Literal["stack", "split"]
Align = Literal["left", "center", "right"]
VisualType = Literal["hero_number", "stat_rows", "compare_bars", "ranked_bars", "steps", "quote"]
VISUAL_TYPES: tuple[str, ...] = get_args(VisualType)
PreflightRule = Literal[
    "canvas_size", "safe_margin", "fonts", "logo", "color_mode", "approved_colors", "contrast",
    "numbers_match", "source_footer", "question_marks", "max_words", "anatomy", "headline", "text_fits",
    "mark_share", "effects", "text_case", "label_not_tagline", "visual_allowed", "render_clean", "motion",
]
PREFLIGHT_RULES: tuple[str, ...] = get_args(PreflightRule)
LogoGround = Literal["light", "dark"]
TextCase = Literal["sentence", "upper", "title", "as_given"]
Severity = Literal["fail", "warn"]

HEX_PATTERN = r"^#[0-9A-Fa-f]{6}$"
TOKEN_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
KEY_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,39}$"


class PaletteColor(Contract):
    token: str = Field(pattern=TOKEN_PATTERN, max_length=40)
    name: str = Field(max_length=80)
    hex: str = Field(pattern=HEX_PATTERN)
    usage: str = ""


class Mode(Contract):
    label: str
    logo_ground: LogoGround
    roles: dict[ColorRole, str] = {}


class RolesOnlyOnRule(Contract):
    kind: Literal["roles_only_on"]
    roles: list[ColorRole]
    parts: list[str]


class MaxAreaShareRule(Contract):
    kind: Literal["max_area_share"]
    roles: list[ColorRole]
    max_share: float = Field(ge=0, le=1)


class TextColorMinRoleRule(Contract):
    kind: Literal["text_color_min_role"]
    role: ColorRole
    modes: list[str]
    text_roles: list[TextRoleName]


class TextOnRoleRule(Contract):
    kind: Literal["text_on_role"]
    on: ColorRole
    use: ColorRole


ColorRule = Annotated[
    RolesOnlyOnRule | MaxAreaShareRule | TextColorMinRoleRule | TextOnRoleRule,
    Field(discriminator="kind"),
]


class Effects(Contract):
    gradients: bool = False
    shadows: bool = False
    outlines: bool = False
    photos: bool = False


class CardShape(Contract):
    border_width_px: float = Field(default=1, ge=0, le=40)
    radius_px: float = Field(default=0, ge=0, le=400)


class DotShape(Contract):
    shape: Literal["circle", "square"] = "circle"
    size_ratio: float = Field(default=0.022, gt=0, le=0.2)


class Shapes(Contract):
    card: CardShape = CardShape()
    rule_width_px: float = Field(default=1, ge=0, le=40)
    bar_radius_px: float = Field(default=0, ge=0, le=400)
    dot: DotShape = DotShape()


class Fonts(Contract):
    families: list[str] = []
    on_missing: Literal["fail", "fallback"] = "fail"
    fallback_family: str | None = None


class TextSize(Contract):
    start: float = Field(ge=0.01, le=0.6)
    min: float = Field(ge=0.01, le=0.6)


class TextRole(Contract):
    family: str
    weight: int = Field(ge=100, le=900)
    style: Literal["normal", "italic"] = "normal"
    tracking_em: float = Field(default=0, ge=-0.2, le=0.5)
    case: TextCase = "as_given"
    size: TextSize
    line_height: float = Field(default=1.2, ge=0.9, le=2.0)
    max_lines: int = Field(default=3, ge=1, le=12)


class Size(Contract):
    key: str = Field(pattern=KEY_PATTERN)
    label: str
    channel: Channel
    width: int = Field(ge=320, le=4096)
    height: int = Field(ge=320, le=4096)
    flow: Flow = "stack"
    default_for_channel: bool = False


class Margins(Contract):
    safe_px: int = Field(default=48, ge=0, le=400)
    gutter_px: int = Field(default=24, ge=0, le=200)


class HighlightBounds(Contract):
    min: int = Field(default=0, ge=0, le=6)
    max: int = Field(default=1, ge=0, le=6)
    role: ColorRole = "highlight"


class Region(Contract):
    """One anatomy region. Options that do not apply to the part stay None."""

    part: AnatomyPart
    slot: Slot
    align: Align = "left"
    required: bool = True
    text_role: TextRoleName | None = None
    # logo
    height_ratio: float | None = Field(default=None, ge=0.02, le=0.2)
    min_height_px: int | None = Field(default=None, ge=0, le=400)
    clear_space_ratio: float | None = Field(default=None, ge=0, le=2)
    # series_label
    forbid_tagline: bool | None = None
    # headline
    max_lines: int | None = Field(default=None, ge=1, le=12)
    highlight: HighlightBounds | None = None
    # footer
    template: str | None = None
    missing_text: str | None = None


class CarouselAnatomy(Contract):
    page_indicator: bool = False


class Anatomy(Contract):
    regions: list[Region] = []
    carousel: CarouselAnatomy = CarouselAnatomy()


class AllowedVisual(Contract):
    type: VisualType
    when: str = ""
    options: dict[str, Any] = {}


class VisualRules(Contract):
    chart_when_numbers: bool = True
    only_numbers_from_copy: bool = True
    max_hero_visuals: int = Field(default=1, ge=1, le=4)


class Visuals(Contract):
    allowed: list[AllowedVisual] = []
    rules: VisualRules = VisualRules()


class CopyRules(Contract):
    max_words: int | None = Field(default=None, ge=1, le=400)
    max_words_parts: list[AnatomyPart] = ["headline", "hero_visual"]
    forbid_question_marks: bool = False
    case: Literal["sentence", "as_given"] = "as_given"
    one_idea: bool = True
    never_add_claims: bool = True
    numbers_verbatim: bool = True
    forbidden_words: list[str] = []


class PreflightRuleConfig(Contract):
    rule: PreflightRule
    severity: Severity = "fail"
    params: dict[str, Any] = {}


class Process(Contract):
    design_options: int = Field(default=1, ge=1, le=2)
    ask_mode: bool = False
    design_note: bool = True


MotionStyle = Literal["rise", "fade", "wipe", "scale"]
MotionEasing = Literal["standard", "gentle", "snappy", "linear"]
SceneTransition = Literal["fade", "slide", "wipe"]


class MotionTokens(Contract):
    """How the brand moves (Phase 3, P3-B). Code turns these into the brand motion of every video."""

    style: MotionStyle = "rise"            # how parts arrive
    easing: MotionEasing = "standard"
    stagger_ms: int = Field(default=110, ge=40, le=300)   # between items of a list, bars, dots, steps
    transition: SceneTransition = "fade"   # between scenes
    count_up: bool = True                  # numbers count up to their value


class DesignSystem(Contract):
    schema_version: Literal[1] = 1
    palette: list[PaletteColor] = Field(default=[], max_length=24)
    modes: dict[str, Mode] = {}
    default_mode: str | None = None
    color_rules: list[ColorRule] = []
    effects: Effects = Effects()
    shapes: Shapes = Shapes()
    fonts: Fonts = Fonts()
    text_roles: dict[TextRoleName, TextRole] = {}
    sizes: list[Size] = Field(default=[], max_length=12)
    default_size: str = ""
    margins: Margins = Margins()
    anatomy: Anatomy = Anatomy()
    visuals: Visuals = Visuals()
    copy_rules: CopyRules = CopyRules()
    preflight: list[PreflightRuleConfig] = []
    process: Process = Process()
    motion: MotionTokens = MotionTokens()

    def color(self, token: str) -> str | None:
        """The hex value of a palette token, or None."""
        for entry in self.palette:
            if entry.token == token:
                return entry.hex
        return None

    def size(self, key: str) -> Size | None:
        for size in self.sizes:
            if size.key == key:
                return size
        return None

    def region(self, part: str) -> Region | None:
        for region in self.anatomy.regions:
            if region.part == part:
                return region
        return None

    def allowed_visual(self, visual_type: str) -> AllowedVisual | None:
        for visual in self.visuals.allowed:
            if visual.type == visual_type:
                return visual
        return None

    def rule(self, name: str) -> PreflightRuleConfig | None:
        """The configuration of an enabled preflight rule; None means the rule is off."""
        for rule in self.preflight:
            if rule.rule == name:
                return rule
        return None


class DesignIssue(ApiModel):
    path: str      # JSON pointer into the design system, e.g. "/modes/dark/roles/ground"
    code: str
    severity: Literal["error", "warning"]
    message: str


class FontResolution(ApiModel):
    family: str
    status: Literal["bundled", "uploaded", "missing"]
