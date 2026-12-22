"""The brand import pipeline: gather, (digest), profile, tokens, rules, validate (agent.md › Brand import).

Nothing here is brand truth: the outcome is a ``brand_proposal`` row a person reviews, edits and saves.

LLM calls of one run: at most 8 digest calls (only for long material, each split once on failure), one
``profile`` call, one ``tokens`` call and one ``rules`` call (each with at most one repair turn), and at most
one ``repair`` call after validation.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import anyio
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from content0.agent import prompt_loader
from content0.brands import assets, provenance, sources
from content0.brands.assets import brand_row
from content0.brands.gaps import Gaps, fill_gaps
from content0.brands.provenance import Evidence, SourceTexts
from content0.brands.service import group_pointers, resolve_pointer
from content0.clock import utc_now
from content0.contracts.api import JobStarted, Proposal, ProposalChange, SkippedSource
from content0.contracts.brand import BrandProfile, FontRef, ProvenanceEntry
from content0.contracts.design_system import (
    COLOR_ROLES,
    TEXT_ROLES,
    AllowedVisual,
    CarouselAnatomy,
    ColorRule,
    CopyRules,
    DesignIssue,
    DesignSystem,
    Effects,
    FontResolution,
    Fonts,
    Margins,
    Mode,
    PaletteColor,
    PreflightRuleConfig,
    Process,
    Region,
    Shapes,
    Size,
    TextRole,
    VisualRules,
)
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.design.color import is_hex, normalize_hex
from content0.design.defaults import (
    TEXT_ROLE_FALLBACKS,
    VISUAL_OPTIONS,
    default_design_system,
    default_profile,
    visual_option_defaults,
)
from content0.design.validate import has_errors, validate_design_system
from content0.errors import AppError, Conflict, NotFound
from content0.fonts.catalog import bundled_families, find_bundled_family
from content0.jobs import runner
from content0.jobs.reporter import StepReporter
from content0.llm.client import (
    CallContext,
    LLMAuthError,
    LLMClient,
    LLMError,
    LLMInvalidOutput,
    LLMNotConfigured,
    LLMTruncated,
    Usage,
)
from content0.llm.json_tools import parse_json
from content0.logging import get_logger
from content0.providers.registry import Providers
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

SOURCE_CHAR_LIMIT = 200_000
DIGEST_THRESHOLD = 60_000
WINDOW_CHARS = 20_000
WINDOWS_PER_CALL = 3
MAX_WINDOWS = 24
TEMPERATURE = 0.1
# Models that reason before they answer spend output tokens on it: the structured steps get room for both.
OUTPUT_TOKENS = 24_000
MAX_UNMAPPED = 30
MAX_PALETTE = 24
MAX_SIZES = 12
MAX_PROBLEMS_IN_REPAIR = 12

TOKEN_GROUPS: tuple[str, ...] = ("palette", "modes", "default_mode", "color_rules", "effects", "shapes", "fonts",
                                 "text_roles", "sizes", "default_size", "margins")
RULE_GROUPS: tuple[str, ...] = ("anatomy", "visuals", "copy_rules", "preflight", "process")
GROUP_LABELS: dict[str, str] = {
    "palette": "palette", "modes": "colour modes", "default_mode": "default mode", "color_rules": "colour rules",
    "effects": "effects", "shapes": "shapes", "fonts": "fonts", "text_roles": "text styles", "sizes": "sizes",
    "default_size": "default size", "margins": "margins", "anatomy": "layout anatomy", "visuals": "visuals",
    "copy_rules": "copy rules", "preflight": "checks", "process": "process settings",
}
# Validation errors a model can resolve from the document alone (the rest needs a person, a font or a logo).
FIXABLE_CODES = frozenset({
    "unknown_token", "role_missing", "option_out_of_bounds", "unknown_mode", "unknown_size", "family_not_allowed",
    "size_range", "text_role_missing", "region_missing", "duplicate_token", "duplicate_size", "duplicate_region",
    "duplicate_visual", "highlight_range", "unknown_role", "family_missing",
})
COLOR_ROLE_NOTES: dict[str, str] = {
    "ground": "the background of the graphic",
    "text": "the main text colour",
    "highlight": "the accent used for emphasis",
    "muted_text": "secondary or muted text",
    "line": "rules, dividers and lines",
    "on_highlight": "text placed on top of the highlight colour",
    "card_ground": "the fill of cards or panels",
    "card_border": "the border of cards or panels",
    "neutral_mark": "bars or marks that are neutral or show no change",
    "empty_mark": "unfilled dots, tracks or empty marks",
    "positive_mark": "data marks for positive values or growth",
    "negative_mark": "data marks for negative values",
    "pending_mark": "data marks for pending or in-between values",
}
# The text role of a text part the model left without one.
PART_TEXT_ROLE: dict[str, str] = {"series_label": "label", "headline": "headline", "subhead": "body",
                                  "cta": "label", "footer": "footer", "page_indicator": "caption"}
_REGION_FILL = ("text_role", "height_ratio", "min_height_px", "clear_space_ratio")
_SLUG = re.compile(r"[^a-z0-9]+")
_INVALID = object()

STEPS: tuple[tuple[str, str, str], ...] = (
    ("gather", "Reading the sources", "Fetching and parsing every source"),
    ("profile", "Brand profile", "Voice, audience, offerings and channels"),
    ("tokens", "Design tokens", "Colours, fonts, sizes and margins"),
    ("rules", "Layout and rules", "Anatomy, visuals, copy rules and checks"),
    ("validate", "Checking the result", "Validation, evidence and fonts"),
)


# --- prompts ----------------------------------------------------------------------------------------------

def _prompt(name: str, **values: str) -> str:
    """``prompts/brand/<name>.md`` with its placeholders filled."""
    return prompt_loader.load(f"brand/{name}").format_map(values)


def _color_roles_text() -> str:
    return "\n".join(f"  - `{role}`: {COLOR_ROLE_NOTES.get(role, role)}" for role in COLOR_ROLES)


def _visual_options_text() -> str:
    lines = []
    for visual_type, options in VISUAL_OPTIONS.items():
        parts = []
        for name, spec in options.items():
            default = spec[0]
            if isinstance(default, bool):
                parts.append(f"`{name}` (true or false)")
            elif isinstance(default, list):
                parts.append(f"`{name}` (list of colour roles)")
            elif len(spec) == 3:
                parts.append(f"`{name}` (whole number {spec[1]}-{spec[2]})")
            elif len(spec) == 2:
                parts.append(f"`{name}` ({' or '.join(spec[1])})")
            else:
                parts.append(f"`{name}` (one colour role)")
        lines.append(f"  - `{visual_type}`: {', '.join(parts)}")
    return "\n".join(lines)


# --- gathered material ------------------------------------------------------------------------------------

@dataclass
class SourceText:
    id: str
    title: str
    kind: str
    text: str
    harvest: dict[str, Any] = field(default_factory=dict)


@dataclass
class Gathered:
    sources: list[SourceText]
    skipped: list[SkippedSource]
    material: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def texts(self) -> dict[str, str]:
        return {source.id: source.text for source in self.sources}


def _attr(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _fence(text: str, tag: str) -> str:
    """Source text cannot close the tag it is wrapped in."""
    return re.sub(rf"</\s*{tag}\s*>", f"</ {tag}>", text, flags=re.I)


def _material(items: list[SourceText]) -> str:
    return "\n\n".join(
        f'<source id="{_attr(item.id)}" kind="{_attr(item.kind)}" title="{_attr(item.title)}">\n'
        f"{_fence(item.text, 'source')}\n</source>" for item in items)


def _harvest_text(items: list[SourceText]) -> str:
    """Colours and font families measured on websites: candidates, labelled as observed. Values a Figma file
    states (its styles and variables) come first, labelled as the brand's own."""
    return _stated_text(items) + _observed_text(items)


def _stated_text(items: list[SourceText]) -> str:
    lines: list[str] = []
    for item in items:
        harvest = item.harvest or {}
        if harvest.get("origin") != "figma":
            continue
        quotes = [str(entry["quote"]) for key in ("colors", "text_styles")
                  for entry in harvest.get(key) or [] if isinstance(entry, dict) and entry.get("quote")]
        if quotes:
            lines.append(f'From source "{item.id}" (a Figma file):')
            lines.extend(f"- {quote}" for quote in quotes[:48])
    if not lines:
        return ""
    return ("\n\nStated in a Figma file's colour styles, text styles and variables (the brand's own values: use "
            "them for the palette, the fonts and the text roles, and quote the line as the evidence):\n"
            + "\n".join(lines))


def _observed_text(items: list[SourceText]) -> str:
    lines: list[str] = []
    for item in items:
        harvest = item.harvest or {}
        if harvest.get("origin") == "figma":
            continue
        colors = [entry for entry in harvest.get("colors") or [] if isinstance(entry, dict)][:16]
        families = [entry for entry in harvest.get("font_families") or [] if isinstance(entry, dict)][:8]
        if not colors and not families:
            continue
        lines.append(f'From source "{item.id}":')
        for entry in colors:
            lines.append(f"- colour {entry.get('hex')} seen {entry.get('count')} times ({entry.get('where') or 'css'})")
        for entry in families:
            lines.append(f"- font family {entry.get('family')} seen {entry.get('count')} times")
    if not lines:
        return ""
    return ("\n\nObserved on the website (measured in its style sheets, NOT stated as guidance):\n"
            + "\n".join(lines))


def _load_sources(ctx: TenantContext, brand_id: str, ids: list[str]) -> list[SourceText]:
    with tenant_session(ctx) as session:
        rows = session.scalars(
            select(models.BrandSource)
            .where(models.BrandSource.brand_id == brand_id, models.BrandSource.id.in_(ids),
                   models.BrandSource.status == "ready")
            .order_by(models.BrandSource.created_at, models.BrandSource.id)).all()
        return [SourceText(id=row.id, title=row.title, kind=row.kind, text=(row.text or "")[:SOURCE_CHAR_LIMIT],
                           harvest=dict(row.harvest or {})) for row in rows if (row.text or "").strip()]


async def gather(ctx: TenantContext, brand_id: str, providers: Providers,
                 source_ids: list[str] | None) -> Gathered:
    """Ingest what is pending and collect the usable texts; everything else is listed as skipped."""
    views = await sources.ingest_pending(ctx, brand_id, providers, source_ids)
    skipped: list[SkippedSource] = []
    ready: list[str] = []
    for view in views:
        if view.status == "ready":
            ready.append(view.id)
        elif view.status == "needs_connection":
            reason = "Needs a Zer0 connection."
            if view.connection is not None and view.connection.alternatives:
                reason = f"{reason} {view.connection.alternatives}"
            skipped.append(SkippedSource(source_id=view.id, reason=reason))
        else:
            skipped.append(SkippedSource(source_id=view.id, reason=view.error or "This source could not be read."))
    items = await anyio.to_thread.run_sync(_load_sources, ctx, brand_id, ready) if ready else []
    if not items:
        raise AppError("no_sources", "None of this brand's sources could be read.",
                       "Add a document, paste text or add a link, then run the import again.", 409)
    return Gathered(sources=items, skipped=skipped)


# --- LLM plumbing -----------------------------------------------------------------------------------------

@dataclass
class Asker:
    llm: LLMClient
    tenant: str
    job_id: str | None
    usage: Usage
    max_tokens: int | None = None

    async def ask(self, step: str, system: str, user: str, *, check: Callable[[Any], list[str]],
                  fast: bool = False) -> Any:
        """One call and at most one repair turn. ``check`` names what is wrong with a parsed reply.

        Returns the best parsed reply (the caller salvages what is valid in it). Raises ``LLMTruncated`` for a
        reply cut off at the output limit and ``LLMInvalidOutput`` when nothing parseable came back."""
        ctx = CallContext(tenant=self.tenant, job_id=self.job_id, purpose=step)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        reply = await self.llm.chat(messages, ctx=ctx, temperature=TEMPERATURE, max_tokens=self.max_tokens,
                                    fast=fast)
        self.usage.add(reply)
        first, problems = _parsed(reply.text, check)
        if first is not None and not problems:
            return first
        if first is None and reply.finish_reason == "length":
            raise LLMTruncated(f"The model's reply for {step} was cut off at its output limit.")
        log.warning("extract_reply_problems", step=step, problems=len(problems), parsed=first is not None)
        listing = "\n".join(f"- {problem}" for problem in problems[:MAX_PROBLEMS_IN_REPAIR])
        instruction = ("That reply cannot be used as it is:\n" + listing + "\nReply again with ONLY the complete "
                       "corrected JSON object: no prose, no code fences.")
        try:
            again = await self.llm.chat(
                [*messages, {"role": "assistant", "content": reply.text}, {"role": "user", "content": instruction}],
                ctx=ctx, temperature=TEMPERATURE, max_tokens=self.max_tokens, fast=fast)
        except (LLMAuthError, LLMNotConfigured):
            raise
        except LLMError:
            if first is not None:
                return first
            raise
        self.usage.add(again)
        second, _remaining = _parsed(again.text, check)
        if second is not None:
            return second
        if first is not None:
            return first
        raise LLMInvalidOutput(f"The model did not return a usable answer for {step} after a retry.")


def _parsed(text: str, check: Callable[[Any], list[str]]) -> tuple[Any, list[str]]:
    try:
        value = parse_json(text)
    except ValueError as exc:
        return None, [f"it is not valid JSON ({str(exc)[:160]})"]
    if not isinstance(value, dict):
        return None, ["the reply must be one JSON object"]
    return value, check(value)


# --- tolerant validation of model output ------------------------------------------------------------------

def _delete_at(value: Any, location: tuple[Any, ...], fallback: Any = None) -> bool:
    """Remove the member at a pydantic error location (union tags in the location are stepped over). When
    ``fallback`` holds a value at the same place, that value is put there instead."""
    path = list(location)
    current = value
    while path:
        part = path.pop(0)
        last = not path
        inside = (isinstance(current, dict) and part in current) or (
            isinstance(current, list) and isinstance(part, int) and part < len(current))
        if not inside:
            if last:
                return False
            continue
        if last:
            spare = fallback.get(part, _INVALID) if isinstance(fallback, dict) else _INVALID
            if spare is _INVALID or spare == current[part]:
                del current[part]
            else:
                current[part] = copy.deepcopy(spare)
            return True
        current = current[part]
        fallback = fallback.get(part) if isinstance(fallback, dict) else None
    return False


def _coerce(adapter: TypeAdapter[Any], value: Any, label: str, problems: list[str], fallback: Any = None) -> Any:
    """``value`` as the JSON form of the adapter's type, or ``_INVALID``.

    Members the contract does not know are dropped silently. A member with a bad value is replaced by the
    one in ``fallback`` (else dropped, so the contract's default applies) and named in ``problems``; when the
    value still does not fit, it is invalid."""
    value = copy.deepcopy(value)
    for _attempt in range(6):
        try:
            return adapter.dump_python(adapter.validate_python(value), mode="json")
        except ValidationError as exc:
            errors = exc.errors()
            extras = [error for error in errors if error["type"] == "extra_forbidden"]
            targets = extras or errors
            removed = False
            for error in sorted(targets, key=lambda item: len(item["loc"]), reverse=True):
                if not error["loc"]:
                    continue
                if not extras:
                    where = ".".join(str(part) for part in error["loc"])
                    problems.append(f"{label}: {where}: {error['msg']}")
                removed = _delete_at(value, tuple(error["loc"]), fallback) or removed
            if not removed:
                if extras or not any(error["loc"] for error in errors):
                    problems.append(f"{label}: {errors[0]['msg']}")
                return _INVALID
    return _INVALID


_ADAPTERS: dict[str, TypeAdapter[Any]] = {
    "palette": TypeAdapter(PaletteColor), "mode": TypeAdapter(Mode), "color_rule": TypeAdapter(ColorRule),
    "effects": TypeAdapter(Effects), "shapes": TypeAdapter(Shapes), "fonts": TypeAdapter(Fonts),
    "text_role": TypeAdapter(TextRole), "size": TypeAdapter(Size), "margins": TypeAdapter(Margins),
    "region": TypeAdapter(Region), "carousel": TypeAdapter(CarouselAnatomy), "visual": TypeAdapter(AllowedVisual),
    "visual_rules": TypeAdapter(VisualRules), "copy_rules": TypeAdapter(CopyRules),
    "preflight": TypeAdapter(PreflightRuleConfig), "process": TypeAdapter(Process),
}


def _slug(value: Any, separator: str = "-") -> str:
    return _SLUG.sub(separator, str(value or "").strip().lower()).strip(separator)[:40].strip(separator)


def _pop_evidence(item: Any) -> Evidence | None:
    if not isinstance(item, dict):
        return None
    found = Evidence.parse(item.pop("evidence", None))
    if item.pop("inferred", None) is True and found is not None:
        found.inferred = True
    return found


def _sentences(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned = [" ".join(item.split())[:500] for item in value if isinstance(item, str) and item.strip()]
    return list(dict.fromkeys(cleaned))[:MAX_UNMAPPED]


@dataclass
class Reading:
    """What was usable in one reply: validated JSON per group, evidence by relative pointer, problems."""

    groups: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Evidence] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)

    def cite(self, pointer: str, found: Evidence | None) -> None:
        if found is not None:
            self.evidence[pointer] = found


def _top_evidence(raw: dict[str, Any]) -> dict[str, Any]:
    value = raw.get("evidence")
    return value if isinstance(value, dict) else {}


def _single(reading: Reading, raw: dict[str, Any], key: str, adapter: str, group: str, pointer: str,
            base: dict[str, Any]) -> None:
    """An object-valued group: merged over the neutral default, validated, with inline or top-level evidence."""
    value = raw.get(key)
    if not isinstance(value, dict):
        if value is not None:
            reading.problems.append(f"{key}: must be an object")
        return
    value = dict(value)
    found = _pop_evidence(value) or Evidence.parse(_top_evidence(raw).get(key))
    merged = _coerce(_ADAPTERS[adapter], _deep_merge(base, value), key, reading.problems, base)
    if merged is _INVALID:
        return
    reading.groups[group] = merged
    reading.cite(pointer, found)


def _deep_merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        merged = dict(base)
        for key, value in over.items():
            merged[key] = _deep_merge(base.get(key), value) if key in base else value
        return merged
    return over if over is not None else base


def _items(reading: Reading, raw: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = raw.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        reading.problems.append(f"{key}: must be a list")
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def read_profile(raw: dict[str, Any], brand_name: str) -> Reading:
    reading = Reading()
    body = raw.get("profile")
    if not isinstance(body, dict):
        reading.problems.append("profile: the member `profile` (an object) is missing")
        return reading
    cited = _top_evidence(raw)
    defaults = default_profile(brand_name).model_dump(mode="json")
    for name, info in BrandProfile.model_fields.items():
        value = body.get(name)
        if value is None or value == "" or value == [] or value == {}:
            continue
        adapter: TypeAdapter[Any] = TypeAdapter(info.annotation)
        if isinstance(value, list) and isinstance(defaults.get(name), list):
            kept = []
            for index, item in enumerate(value):
                one = _coerce(adapter, [item], f"profile.{name}[{index}]", reading.problems)
                if one is not _INVALID and one:
                    kept.append(one[0])
            fitted: Any = kept
        else:
            if isinstance(value, dict) and isinstance(defaults.get(name), dict):
                value = _deep_merge(defaults[name], value)
            fitted = _coerce(adapter, value, f"profile.{name}", reading.problems)
        if fitted is _INVALID or fitted in ("", [], None):
            continue
        reading.groups[name] = fitted
        reading.cite(name, Evidence.parse(cited.get(name)))
    if not str(reading.groups.get("name") or "").strip():
        reading.groups["name"] = brand_name
        reading.evidence.pop("name", None)
    return reading


def read_tokens(raw: dict[str, Any]) -> Reading:
    reading = Reading(unmapped=_sentences(raw.get("unmapped")))
    defaults = default_design_system().model_dump(mode="json")
    cited = _top_evidence(raw)

    palette: list[Any] = []
    seen: set[str] = set()
    for item in _items(reading, raw, "palette"):
        found = _pop_evidence(item)
        item["token"] = _slug(item.get("token") or item.get("name"))
        if not item.get("name"):
            item["name"] = item["token"]
        if isinstance(item.get("hex"), str) and is_hex(item["hex"].strip()):
            item["hex"] = normalize_hex(item["hex"].strip())
        if isinstance(item.get("usage"), list):
            item["usage"] = "; ".join(str(part) for part in item["usage"])
        fitted = _coerce(_ADAPTERS["palette"], item, f"palette[{len(palette)}]", reading.problems)
        if fitted is _INVALID:
            continue
        if fitted["token"] in seen:
            continue
        seen.add(fitted["token"])
        reading.cite(f"palette/{len(palette)}", found)
        palette.append(fitted)
    if palette:
        reading.groups["palette"] = palette[:MAX_PALETTE]

    raw_modes = raw.get("modes")
    if isinstance(raw_modes, dict):
        modes: dict[str, Any] = {}
        for raw_key, value in raw_modes.items():
            if not isinstance(value, dict):
                continue
            value = dict(value)
            key = _slug(raw_key, "_") or f"mode{len(modes) + 1}"
            found = _pop_evidence(value)
            if isinstance(value.get("roles"), dict):
                value["roles"] = {role: _slug(token) if isinstance(token, str) and not is_hex(token) else token
                                  for role, token in value["roles"].items() if token}
            value.setdefault("label", str(raw_key).strip().capitalize())
            fitted = _coerce(_ADAPTERS["mode"], value, f"modes.{key}", reading.problems)
            if fitted is _INVALID:
                continue
            modes[key] = fitted
            reading.cite(f"modes/{key}", found)
        if modes:
            reading.groups["modes"] = modes
    elif raw_modes is not None:
        reading.problems.append("modes: must be an object keyed by mode")

    if "default_mode" in raw and (raw["default_mode"] is None or isinstance(raw["default_mode"], str)):
        chosen = _slug(raw["default_mode"], "_") if raw["default_mode"] else None
        reading.groups["default_mode"] = chosen
        reading.cite("default_mode", Evidence.parse(cited.get("default_mode")))

    rules: list[Any] = []
    for item in _items(reading, raw, "color_rules"):
        found = _pop_evidence(item)
        if isinstance(item.get("modes"), list):
            item["modes"] = [_slug(mode, "_") for mode in item["modes"]]
        fitted = _coerce(_ADAPTERS["color_rule"], item, f"color_rules[{len(rules)}]", reading.problems)
        if fitted is _INVALID:
            continue
        reading.cite(f"color_rules/{len(rules)}", found)
        rules.append(fitted)
    if rules:
        reading.groups["color_rules"] = rules

    for key in ("effects", "shapes", "fonts", "margins"):
        _single(reading, raw, key, key, key, key, defaults[key])
    fonts = reading.groups.get("fonts")
    if fonts is not None:
        fonts["families"] = list(dict.fromkeys(name.strip() for name in fonts["families"] if name.strip()))

    raw_roles = raw.get("text_roles")
    if isinstance(raw_roles, dict):
        roles: dict[str, Any] = {}
        for role, value in raw_roles.items():
            if role not in TEXT_ROLES:
                reading.problems.append(f"text_roles.{role}: not one of the text roles")
                continue
            if not isinstance(value, dict):
                continue
            value = dict(value)
            found = _pop_evidence(value)
            base = _role_default(defaults["text_roles"], str(role))
            fitted = _coerce(_ADAPTERS["text_role"], _deep_merge(base, value), f"text_roles.{role}",
                             reading.problems, base)
            if fitted is _INVALID:
                continue
            roles[str(role)] = fitted
            reading.cite(f"text_roles/{role}", found)
        if roles:
            reading.groups["text_roles"] = roles
    elif raw_roles is not None:
        reading.problems.append("text_roles: must be an object keyed by text role")

    sizes: list[Any] = []
    keys: set[str] = set()
    for item in _items(reading, raw, "sizes"):
        found = _pop_evidence(item)
        item["key"] = _slug(item.get("key") or item.get("label"), "_")
        if not item.get("label"):
            item["label"] = item["key"].replace("_", " ").capitalize()
        fitted = _coerce(_ADAPTERS["size"], item, f"sizes[{len(sizes)}]", reading.problems)
        if fitted is _INVALID or fitted["key"] in keys:
            continue
        keys.add(fitted["key"])
        reading.cite(f"sizes/{len(sizes)}", found)
        sizes.append(fitted)
    if sizes:
        reading.groups["sizes"] = sizes[:MAX_SIZES]

    if isinstance(raw.get("default_size"), str) and raw["default_size"].strip():
        reading.groups["default_size"] = _slug(raw["default_size"], "_")
        reading.cite("default_size", Evidence.parse(cited.get("default_size")))
    return reading


def _role_default(defaults: dict[str, Any], role: str) -> dict[str, Any]:
    """The neutral default of a text role, following the fallbacks for roles the defaults do not define."""
    seen: set[str] = set()
    current: str | None = role
    while current and current not in seen:
        seen.add(current)
        if current in defaults:
            return copy.deepcopy(defaults[current])
        current = TEXT_ROLE_FALLBACKS.get(current)
    return copy.deepcopy(defaults["body"])


def read_rules(raw: dict[str, Any]) -> Reading:
    reading = Reading(unmapped=_sentences(raw.get("unmapped")))
    defaults = default_design_system().model_dump(mode="json")
    default_regions = {region["part"]: region for region in defaults["anatomy"]["regions"]}
    anatomy = raw.get("anatomy") if isinstance(raw.get("anatomy"), dict) else {}
    nested_visuals = raw.get("visuals") if isinstance(raw.get("visuals"), dict) else {}

    regions: list[Any] = []
    parts: set[str] = set()
    source = raw if "regions" in raw else anatomy
    for item in _items(reading, source, "regions"):
        found = _pop_evidence(item)
        part = item.get("part")
        base = default_regions.get(part, {})
        for name in _REGION_FILL:
            if item.get(name) is None and base.get(name) is not None:
                item[name] = base[name]
        if item.get("text_role") is None and part in PART_TEXT_ROLE:
            item["text_role"] = PART_TEXT_ROLE[part]
        if item.get("align") is None:
            item.pop("align", None)
        fitted = _coerce(_ADAPTERS["region"], item, f"regions[{len(regions)}]", reading.problems)
        if fitted is _INVALID or fitted["part"] in parts:
            continue
        parts.add(fitted["part"])
        reading.cite(f"anatomy/regions/{len(regions)}", found)
        regions.append(fitted)
    if regions:
        reading.groups["regions"] = regions

    carousel_raw = raw if "carousel" in raw else anatomy
    _single(reading, carousel_raw, "carousel", "carousel", "carousel", "anatomy/carousel",
            defaults["anatomy"]["carousel"])

    visuals: list[Any] = []
    types: set[str] = set()
    visual_source = {"visuals": nested_visuals.get("allowed")} if nested_visuals else raw
    for item in _items(reading, visual_source, "visuals"):
        found = _pop_evidence(item)
        known = VISUAL_OPTIONS.get(str(item.get("type")), {})
        options = item.get("options") if isinstance(item.get("options"), dict) else {}
        item["options"] = {**visual_option_defaults(str(item.get("type"))),
                           **{name: value for name, value in options.items() if name in known and value is not None}}
        fitted = _coerce(_ADAPTERS["visual"], item, f"visuals[{len(visuals)}]", reading.problems)
        if fitted is _INVALID or fitted["type"] in types:
            continue
        types.add(fitted["type"])
        reading.cite(f"visuals/allowed/{len(visuals)}", found)
        visuals.append(fitted)
    if visuals:
        reading.groups["visuals_allowed"] = visuals

    rules_raw = raw if "visual_rules" in raw else {"visual_rules": nested_visuals.get("rules")}
    _single(reading, rules_raw, "visual_rules", "visual_rules", "visual_rules", "visuals/rules",
            defaults["visuals"]["rules"])
    _single(reading, raw, "copy_rules", "copy_rules", "copy_rules", "copy_rules", defaults["copy_rules"])
    _single(reading, raw, "process", "process", "process", "process", defaults["process"])

    checks: list[Any] = []
    names: set[str] = set()
    for item in _items(reading, raw, "preflight"):
        found = _pop_evidence(item)
        fitted = _coerce(_ADAPTERS["preflight"], item, f"preflight[{len(checks)}]", reading.problems)
        if fitted is _INVALID or fitted["rule"] in names:
            continue
        names.add(fitted["rule"])
        reading.cite(f"preflight/{len(checks)}", found)
        checks.append(fitted)
    if checks:
        reading.groups["preflight"] = checks
    return reading


# --- digest (only for long material) ----------------------------------------------------------------------

@dataclass
class Window:
    number: int
    source_id: str
    text: str


def cut_windows(items: list[SourceText]) -> tuple[list[Window], int]:
    """Windows of ``WINDOW_CHARS`` per source, at most ``MAX_WINDOWS``; also the characters left out."""
    windows: list[Window] = []
    left_out = 0
    for item in items:
        for start in range(0, len(item.text), WINDOW_CHARS):
            chunk = item.text[start:start + WINDOW_CHARS]
            if len(windows) < MAX_WINDOWS:
                windows.append(Window(number=len(windows) + 1, source_id=item.id, text=chunk))
            else:
                left_out += len(chunk)
    return windows, left_out


async def _digest_call(asker: Asker, windows: list[Window]) -> list[tuple[str, str]]:
    user = "\n\n".join(
        f'<window number="{window.number}" source_id="{_attr(window.source_id)}">\n'
        f"{_fence(window.text, 'window')}\n</window>" for window in windows)
    allowed = {window.source_id for window in windows}

    def check(value: Any) -> list[str]:
        return [] if isinstance(value.get("statements"), list) else ["the member `statements` (a list) is missing"]

    raw = await asker.ask("brand_digest", _prompt("digest"), user, check=check, fast=True)
    statements: list[tuple[str, str]] = []
    fallback = windows[0].source_id
    for item in raw.get("statements") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            source_id = item.get("source_id") if item.get("source_id") in allowed else fallback
            statements.append((source_id, " ".join(item["text"].split())))
    return statements


async def digest(asker: Asker, gathered: Gathered, parallel: int) -> None:
    """Replace long material by the statements copied out of it. Evidence is still checked against the full
    source texts."""
    windows, left_out = cut_windows(gathered.sources)
    if left_out:
        gathered.notes.append(f"The sources are very long: the last {left_out:,} characters were not read.")
    batches = [windows[index:index + WINDOWS_PER_CALL] for index in range(0, len(windows), WINDOWS_PER_CALL)]
    limit = asyncio.Semaphore(max(1, parallel))
    found: dict[int, list[tuple[str, str]]] = {}
    dropped: list[int] = []

    async def run(batch: list[Window]) -> None:
        async with limit:
            try:
                found[batch[0].number] = await _digest_call(asker, batch)
                return
            except (LLMAuthError, LLMNotConfigured):
                raise
            except LLMError:
                pass
            for window in batch:                       # split and retry: each window alone
                try:
                    found[window.number] = await _digest_call(asker, [window])
                except (LLMAuthError, LLMNotConfigured):
                    raise
                except LLMError:
                    dropped.append(window.number)

    await asyncio.gather(*(run(batch) for batch in batches))
    if dropped:
        gathered.notes.append(f"{len(dropped)} of {len(windows)} parts of the sources could not be read and were "
                              "left out.")
    by_source: dict[str, list[str]] = {}
    for number in sorted(found):
        for source_id, text in found[number]:
            by_source.setdefault(source_id, []).append(text)
    condensed = [SourceText(id=item.id, title=item.title, kind=item.kind,
                            text="\n".join(f"- {text}" for text in dict.fromkeys(by_source.get(item.id, []))))
                 for item in gathered.sources]
    condensed = [item for item in condensed if item.text]
    if not condensed:
        raise AppError("digest_failed", "The sources are too long to read and could not be condensed.",
                       "Run the import again, or select fewer sources.", 502)
    gathered.material = _material(condensed)[:DIGEST_THRESHOLD * 2]


# --- assembly ---------------------------------------------------------------------------------------------

@dataclass
class Assembly:
    document: dict[str, Any]                      # {"profile": …, "design_system": …}
    evidence: dict[str, Evidence] = field(default_factory=dict)      # by absolute group pointer
    filled: set[str] = field(default_factory=set)                   # groups the model supplied
    issues: list[DesignIssue] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)


def _not_read(group: str) -> DesignIssue:
    return DesignIssue(path=f"/{group}", code="not_read", severity="warning",
                       message=f"The {GROUP_LABELS[group]} could not be read from the sources.")


def assemble(brand_name: str, profile: Reading, tokens: Reading | None, rules: Reading | None,
             base_design: dict[str, Any] | None = None) -> Assembly:
    """Merge the readings over the neutral defaults. A step that failed (``None``) leaves its groups at the
    defaults (on a refresh: at the current version's values), each with an issue."""
    design = default_design_system().model_dump(mode="json")
    result = Assembly(document={"profile": default_profile(brand_name).model_dump(mode="json"),
                                "design_system": design})

    for name, value in profile.groups.items():
        result.document["profile"][name] = value
        result.filled.add(f"/profile/{name}")
    for name, found in profile.evidence.items():
        result.evidence[f"/profile/{name}"] = found

    def adopt(reading: Reading) -> None:
        for pointer, found in reading.evidence.items():
            result.evidence[f"/design_system/{pointer}"] = found
        result.unmapped.extend(reading.unmapped)
        for problem in reading.problems[:MAX_PROBLEMS_IN_REPAIR]:
            group = re.split(r"[.\[]", problem, maxsplit=1)[0]
            result.issues.append(DesignIssue(path=f"/{group}", code="left_out", severity="warning",
                                             message=f"Part of the model's answer was not usable and was left out "
                                                     f"({problem[:200]})."))

    def keep_base(groups: tuple[str, ...]) -> None:
        for group in groups:
            result.issues.append(_not_read(group))
            if base_design is not None and group in base_design:
                design[group] = copy.deepcopy(base_design[group])

    if tokens is None:
        keep_base(TOKEN_GROUPS)
    else:
        adopt(tokens)
        for group in ("palette", "modes", "color_rules", "sizes"):
            if group in tokens.groups:
                design[group] = tokens.groups[group]
                names = tokens.groups[group] if isinstance(tokens.groups[group], dict) else range(
                    len(tokens.groups[group]))
                result.filled.update(f"/design_system/{group}/{name}" for name in names)
        for group in ("default_mode", "effects", "shapes", "fonts", "margins", "default_size"):
            if group in tokens.groups:
                design[group] = tokens.groups[group]
                result.filled.add(f"/design_system/{group}")
        for role, value in (tokens.groups.get("text_roles") or {}).items():
            design["text_roles"][role] = value
            result.filled.add(f"/design_system/text_roles/{role}")

    if rules is None:
        keep_base(RULE_GROUPS)
    else:
        adopt(rules)
        if "regions" in rules.groups:
            design["anatomy"]["regions"] = rules.groups["regions"]
            result.filled.update(f"/design_system/anatomy/regions/{index}"
                                 for index in range(len(rules.groups["regions"])))
        if "visuals_allowed" in rules.groups:
            design["visuals"]["allowed"] = rules.groups["visuals_allowed"]
            result.filled.update(f"/design_system/visuals/allowed/{index}"
                                 for index in range(len(rules.groups["visuals_allowed"])))
        for group, target, pointer in (("carousel", ("anatomy", "carousel"), "anatomy/carousel"),
                                       ("visual_rules", ("visuals", "rules"), "visuals/rules")):
            if group in rules.groups:
                design[target[0]][target[1]] = rules.groups[group]
                result.filled.add(f"/design_system/{pointer}")
        for group in ("copy_rules", "process"):
            if group in rules.groups:
                design[group] = rules.groups[group]
                result.filled.add(f"/design_system/{group}")
        if "preflight" in rules.groups:
            named = {item["rule"] for item in rules.groups["preflight"]}
            design["preflight"] = [*rules.groups["preflight"],
                                   *(item for item in design["preflight"] if item["rule"] not in named)]
            result.filled.update(f"/design_system/preflight/{index}"
                                 for index in range(len(rules.groups["preflight"])))

    result.unmapped = list(dict.fromkeys(result.unmapped))[:MAX_UNMAPPED]
    # A group the model returned exactly as the neutral default says nothing new: it stays "default".
    neutral = {"profile": default_profile(brand_name).model_dump(mode="json"),
               "design_system": default_design_system().model_dump(mode="json")}
    result.filled = {pointer for pointer in result.filled
                     if resolve_pointer(result.document, pointer) != resolve_pointer(neutral, pointer)}
    return result


def tidy(design: dict[str, Any]) -> None:
    """Deterministic repairs that need no judgement: references that can only mean one thing."""
    palette = design.get("palette") or []
    tokens = {entry["token"] for entry in palette}
    by_name = {_slug(entry["name"]): entry["token"] for entry in palette}
    by_hex = {entry["hex"].upper(): entry["token"] for entry in palette}
    for mode in (design.get("modes") or {}).values():
        roles = mode.get("roles") or {}
        for role, token in list(roles.items()):
            if token in tokens:
                continue
            if isinstance(token, str) and is_hex(token) and normalize_hex(token).upper() in by_hex:
                roles[role] = by_hex[normalize_hex(token).upper()]
            elif token in by_name:
                roles[role] = by_name[token]
    modes = design.get("modes") or {}
    if design.get("default_mode") is not None and design["default_mode"] not in modes:
        design["default_mode"] = None
    for rule in design.get("color_rules") or []:
        if rule.get("kind") == "text_color_min_role":
            rule["modes"] = [mode for mode in rule.get("modes") or [] if mode in modes]

    fonts = design.get("fonts") or {}
    families = fonts.get("families") or []
    roles = design.get("text_roles") or {}
    if not families:
        named = list(dict.fromkeys(role["family"] for role in roles.values() if role.get("family")))
        fonts["families"] = families = named
    if families:
        for role in roles.values():
            if not role.get("family"):
                role["family"] = families[0]

    sizes = design.get("sizes") or []
    for channel in dict.fromkeys(size["channel"] for size in sizes):
        of_channel = [size for size in sizes if size["channel"] == channel]
        marked = [size for size in of_channel if size.get("default_for_channel")]
        for size in marked[1:]:
            size["default_for_channel"] = False
        if not marked:
            of_channel[0]["default_for_channel"] = True
    if sizes and design.get("default_size") not in {size["key"] for size in sizes}:
        design["default_size"] = sizes[0]["key"]


def resolve_fonts(design: dict[str, Any], fonts: list[FontRef]) -> list[FontResolution]:
    """Match every named family against the brand's uploaded files, then the bundled families; spell the
    names in the design system the way the font files do."""
    uploaded = {font.family.casefold(): font.family for font in fonts if font.source == "upload"}
    attached = {font.family.casefold(): font.family for font in fonts if font.source == "bundled"}
    spelling: dict[str, str] = {}
    resolution: list[FontResolution] = []
    block = design.get("fonts") or {}
    named = [*(block.get("families") or []),
             *(role.get("family") for role in (design.get("text_roles") or {}).values())]
    if block.get("on_missing") == "fallback" and block.get("fallback_family"):
        named.append(block["fallback_family"])
    for name in dict.fromkeys(name for name in named if name):
        folded = name.strip().casefold()
        bundled = find_bundled_family(name)
        if folded in uploaded:
            spelling[name], status = uploaded[folded], "uploaded"
        elif bundled is not None:
            spelling[name], status = bundled.family, "bundled"
        elif folded in attached:
            spelling[name], status = attached[folded], "bundled"
        else:
            spelling[name], status = name.strip(), "missing"
        if not any(entry.family == spelling[name] for entry in resolution):
            resolution.append(FontResolution(family=spelling[name], status=status))  # type: ignore[arg-type]
    block["families"] = list(dict.fromkeys(spelling.get(name, name) for name in block.get("families") or []))
    if block.get("fallback_family"):
        block["fallback_family"] = spelling.get(block["fallback_family"], block["fallback_family"])
    for role in (design.get("text_roles") or {}).values():
        if role.get("family"):
            role["family"] = spelling.get(role["family"], role["family"])
    return resolution


# --- validation and the one repair call --------------------------------------------------------------------

def _validated(design: dict[str, Any], fonts: list[FontRef]) -> tuple[DesignSystem, list[DesignIssue]]:
    model = DesignSystem.model_validate(design)
    return model, validate_design_system(model, fonts=fonts, bundled_families=bundled_families())


def _error_count(issues: list[DesignIssue]) -> int:
    return sum(1 for issue in issues if issue.severity == "error")


def _pointer_tokens(pointer: str) -> list[str]:
    return [raw.replace("~1", "/").replace("~0", "~") for raw in pointer.split("/")[1:]]


def apply_patches(design: dict[str, Any], patches: Any) -> dict[str, Any]:
    """A copy of ``design`` with the usable patches applied (``value: null`` removes)."""
    patched = copy.deepcopy(design)
    for patch in patches if isinstance(patches, list) else []:
        if not isinstance(patch, dict) or not isinstance(patch.get("path"), str) or "value" not in patch:
            continue
        tokens = _pointer_tokens(patch["path"])
        if not tokens or tokens[0] == "schema_version":
            continue
        current: Any = patched
        try:
            for token in tokens[:-1]:
                current = current[int(token)] if isinstance(current, list) else current[token]
            last, value = tokens[-1], patch["value"]
            if isinstance(current, list):
                index = len(current) if last == "-" else int(last)
                if value is None:
                    del current[index]
                elif index == len(current):
                    current.append(value)
                else:
                    current[index] = value
            elif isinstance(current, dict):
                if value is None:
                    current.pop(last, None)
                else:
                    current[last] = value
        except (KeyError, IndexError, ValueError, TypeError):
            continue
    return patched


async def repair(asker: Asker, design: dict[str, Any], issues: list[DesignIssue],
                 fonts: list[FontRef]) -> tuple[dict[str, Any], list[DesignIssue]] | None:
    """One call that gets the document and the fixable errors. The answer is used only when it validates and
    leaves fewer errors than before."""
    fixable = [issue for issue in issues if issue.severity == "error" and issue.code in FIXABLE_CODES]
    if not fixable:
        return None
    listing = "\n".join(f"- {issue.path}: {issue.message}" for issue in fixable[:20])
    user = ("Problems:\n" + listing + "\n\nDesign system:\n" + json.dumps(design, ensure_ascii=False))

    def check(value: Any) -> list[str]:
        return [] if isinstance(value.get("patches"), list) else ["the member `patches` (a list) is missing"]

    try:
        raw = await asker.ask("brand_repair", _prompt("repair"), user, check=check)
    except (LLMAuthError, LLMNotConfigured):
        raise
    except LLMError as exc:
        log.warning("extract_repair_failed", error=exc.code)
        return None
    patched = apply_patches(design, raw.get("patches"))
    tidy(patched)
    try:
        _model, after = _validated(patched, fonts)
    except ValidationError:
        return None
    if _error_count(after) >= _error_count(issues):
        return None
    return patched, after


# --- the pipeline -----------------------------------------------------------------------------------------

@dataclass
class _BrandState:
    name: str
    fonts: list[FontRef]
    base_version_id: str | None
    base: dict[str, Any] | None
    base_provenance: dict[str, Any]


def _brand_state(ctx: TenantContext, brand_id: str) -> _BrandState:
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        fonts = assets.font_refs_of(list(brand.fonts))
        version = session.get(models.BrandVersion, brand.current_version_id) if brand.current_version_id else None
        base: dict[str, Any] | None = None
        base_provenance: dict[str, Any] = {}
        if version is not None:
            try:
                base = {"profile": BrandProfile.model_validate(version.profile).model_dump(mode="json"),
                        "design_system": DesignSystem.model_validate(version.design_system).model_dump(mode="json")}
                base_provenance = dict(version.provenance or {})
            except ValidationError:
                base = None
        return _BrandState(name=brand.name, fonts=fonts, base_version_id=version.id if base else None,
                           base=base, base_provenance=base_provenance)


def _store(ctx: TenantContext, brand_id: str, job_id: str | None, *, document: dict[str, Any],
           entries: dict[str, Any], issues: list[DesignIssue], resolution: list[FontResolution],
           unmapped: list[str], changes: list[ProposalChange], skipped: list[SkippedSource],
           base_version_id: str | None) -> str:
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        older = session.scalars(select(models.BrandProposal).where(
            models.BrandProposal.brand_id == brand_id, models.BrandProposal.status == "ready")).all()
        for row in older:
            row.status = "discarded"
        proposal = models.BrandProposal(
            brand_id=brand_id, job_id=job_id, status="ready", base_version_id=base_version_id,
            profile=document["profile"], design_system=document["design_system"], provenance=entries,
            issues=[issue.model_dump(mode="json") for issue in issues],
            font_resolution=[entry.model_dump(mode="json") for entry in resolution], unmapped=unmapped,
            changes=[change.model_dump(mode="json") for change in changes],
            skipped_sources=[entry.model_dump(mode="json") for entry in skipped])
        session.add(proposal)
        session.flush()
        return proposal.id


async def extract_brand(ctx: TenantContext, brand_id: str, *, llm: LLMClient, providers: Providers,
                        report: StepReporter, source_ids: list[str] | None = None) -> str:
    """Run the extraction and store a ``ready`` proposal. Returns the proposal id."""
    settings = get_deps().settings
    asker = Asker(llm=llm, tenant=ctx.tenant, job_id=report.job_id, usage=report.usage,
                  max_tokens=max(settings.llm_max_tokens, OUTPUT_TOKENS))

    report.start("gather")
    state = await anyio.to_thread.run_sync(_brand_state, ctx, brand_id)
    gathered = await gather(ctx, brand_id, providers, source_ids)
    total = sum(len(item.text) for item in gathered.sources)
    if total > DIGEST_THRESHOLD:
        report.note("gather", "The sources are long: condensing them first")
        await digest(asker, gathered, settings.llm_parallel)
    else:
        gathered.material = _material(gathered.sources)
    count = len(gathered.sources)
    detail = f"{count} source{'' if count == 1 else 's'} read"
    if gathered.skipped:
        detail += f", {len(gathered.skipped)} skipped"
    report.done("gather", ". ".join([detail, *gathered.notes]))

    report.start("profile")
    profile = await _profile_step(asker, gathered, state.name)
    report.done("profile")

    report.start("tokens")
    report.start("rules")
    tokens, rules = await asyncio.gather(_tokens_step(asker, gathered, state.fonts, report),
                                         _rules_step(asker, gathered, report))
    for outcome in (tokens, rules):
        if isinstance(outcome, LLMAuthError | LLMNotConfigured):
            raise outcome
    tokens = prefer_stated(tokens, gathered.sources)

    report.start("validate")
    assembly = assemble(state.name, profile,
                        tokens if isinstance(tokens, Reading) else None,
                        rules if isinstance(rules, Reading) else None,
                        state.base["design_system"] if state.base else None)
    design = assembly.document["design_system"]
    tidy(design)
    resolution = resolve_fonts(design, state.fonts)
    _model, issues = _validated(design, state.fonts)
    before_repair = copy.deepcopy(design)
    repaired = await repair(asker, design, issues, state.fonts) if has_errors(issues) else None
    if repaired is not None:
        design, issues = repaired
        assembly.document["design_system"] = design
        resolution = resolve_fonts(design, state.fonts)
        _forget_changed_evidence(assembly, before_repair)

    # whatever the sources left out comes from the starter, so the proposal can be saved as it is (A133)
    gaps = fill_gaps(design, state.fonts, bundled_families())
    if gaps.changed:
        resolution = resolve_fonts(design, state.fonts)
        _model, issues = _validated(design, state.fonts)
        assembly.issues.append(DesignIssue(path="", code="filled_default", severity="warning",
                                           message=gaps.summary()))

    now = utc_now()
    defaults = {"profile": default_profile(state.name).model_dump(mode="json"),
                "design_system": default_design_system().model_dump(mode="json")}
    entries = {pointer: entry.model_dump(mode="json") for pointer, entry in provenance.build_provenance(
        assembly.document, defaults, assembly.evidence, assembly.filled, SourceTexts(gathered.texts), now).items()}
    _mark_gaps(entries, gaps, now)

    document, changes = assembly.document, []
    if state.base is not None:
        merged = provenance.merge_with_base(assembly.document, entries, state.base, state.base_provenance)
        try:
            _model, issues = _validated(merged.document["design_system"], state.fonts)
            BrandProfile.model_validate(merged.document["profile"])
            document, entries, changes = merged.document, provenance.stored_entries(merged), merged.changes
            resolution = resolve_fonts(copy.deepcopy(document["design_system"]), state.fonts)
        except ValidationError:
            assembly.issues.append(DesignIssue(
                path="", code="manual_not_kept", severity="warning",
                message="Values edited by hand could not be combined with the new reading; review every group."))
    issues = [*issues, *assembly.issues,
              *(DesignIssue(path="", code="sources_cut", severity="warning", message=note)
                for note in gathered.notes)]

    proposal_id = await anyio.to_thread.run_sync(lambda: _store(
        ctx, brand_id, report.job_id, document=document, entries=entries, issues=issues, resolution=resolution,
        unmapped=assembly.unmapped, changes=changes, skipped=gathered.skipped,
        base_version_id=state.base_version_id))
    errors = _error_count(issues)
    report.done("validate", f"{errors} problem{'' if errors == 1 else 's'} to fix before saving" if errors
                else "Ready to review")
    return proposal_id


STARTER_NOTE = "Not in the sources: the starter default."


def _mark_gaps(entries: dict[str, Any], gaps: Gaps, now: Any) -> None:
    """Groups taken whole from the starter are ``default``; groups the sources described and the starter
    completed are ``inferred``, with what was added (their quote, if any, is kept)."""
    for pointer in gaps.replaced:
        key = f"/design_system{pointer}"
        if key in entries:
            entries[key] = ProvenanceEntry(status="default", note=STARTER_NOTE, updated_at=now).model_dump(mode="json")
    for pointer, added in gaps.completed.items():
        key = f"/design_system{pointer}"
        if key not in entries or pointer in gaps.replaced:
            continue
        before = entries[key]
        if before.get("status") == "default":
            entries[key] = {**before, "note": STARTER_NOTE}
            continue
        entries[key] = ProvenanceEntry(
            status="inferred", source_id=before.get("source_id"), quote=before.get("quote"),
            note=f"Completed with the starter defaults: {', '.join(added)}.", updated_at=now).model_dump(mode="json")


def _forget_changed_evidence(assembly: Assembly, before: dict[str, Any]) -> None:
    """Groups the repair changed are no longer what the sources were quoted for."""
    old = {"design_system": before}
    for pointer in group_pointers({"design_system": assembly.document["design_system"]}):
        if resolve_pointer(old, pointer) != resolve_pointer(assembly.document, pointer):
            assembly.evidence.pop(pointer, None)
            assembly.filled.add(pointer)
    for pointer in [pointer for pointer in assembly.evidence if pointer.startswith("/design_system/")]:
        if provenance.get_value(assembly.document, pointer) is provenance.ABSENT:
            del assembly.evidence[pointer]


_STYLE_ROLE_WORDS: dict[str, frozenset[str]] = {
    "headline": frozenset({"headline", "heading", "display", "title", "h1", "h2"}),
    "body": frozenset({"body", "paragraph", "copy", "p"}),
    "label": frozenset({"label", "overline", "eyebrow", "button", "tag"}),
    "caption": frozenset({"caption", "small", "note"}),
    "footer": frozenset({"footer", "footnote", "legal"}),
    "quote": frozenset({"quote", "pullquote"}),
}


def stated_tokens(items: list[SourceText]) -> dict[str, Any]:
    """A tokens reply built, without the model, from what Figma sources state: colour styles and variables as
    the palette, the text styles' families as the fonts, text styles named like a role as that role. Every value
    cites the line of the source that states it."""
    palette: list[dict[str, Any]] = []
    families: list[str] = []
    raw: dict[str, Any] = {}
    roles: dict[str, Any] = {}
    for item in items:
        harvest = item.harvest or {}
        if harvest.get("origin") != "figma":
            continue
        for entry in harvest.get("colors") or []:
            if isinstance(entry, dict) and entry.get("quote") and entry.get("hex") and entry.get("name"):
                palette.append({"token": _slug(entry["name"]) or "colour", "name": str(entry["name"])[:80],
                                "hex": entry["hex"], "usage": str(entry.get("where") or ""),
                                "evidence": {"quote": entry["quote"], "source_id": item.id}})
        styles = [entry for entry in harvest.get("text_styles") or []
                  if isinstance(entry, dict) and entry.get("family") and entry.get("quote")]
        for style in styles:
            if style["family"] not in families:
                families.append(style["family"])
                if "fonts" not in raw:
                    raw["fonts"] = {"evidence": {"quote": style["quote"], "source_id": item.id}}
        for role, words in _STYLE_ROLE_WORDS.items():
            matches = [style for style in styles
                       if words & set(re.split(r"[^a-z0-9]+", str(style.get("name") or "").lower()))]
            if role in roles or not matches:
                continue
            best = max(matches, key=lambda style: float(style.get("size_px") or 0)) if role == "headline" \
                else matches[0]
            value: dict[str, Any] = {"family": best["family"], "weight": int(best.get("weight") or 400),
                                     "style": best.get("style") or "normal", "case": best.get("case") or "as_given",
                                     "tracking_em": max(-0.2, min(0.5, float(best.get("tracking_em") or 0))),
                                     "evidence": {"quote": best["quote"], "source_id": item.id}}
            if best.get("line_height"):
                value["line_height"] = max(0.9, min(2.0, float(best["line_height"])))
            roles[role] = value
    if palette:
        raw["palette"] = palette
    if families:
        raw["fonts"] = {**raw.get("fonts", {}), "families": families}
    if roles:
        raw["text_roles"] = roles
    return raw if palette or families or roles else {}


def prefer_stated(tokens: Reading | LLMError, items: list[SourceText]) -> Reading | LLMError:
    """Values a Figma file states are never lost: colours the model left out are added to its palette, and the
    palette, fonts or text roles it did not give (or a failed tokens step) come from the Figma styles."""
    raw = stated_tokens(items)
    if not raw:
        return tokens
    stated = read_tokens(raw)
    if not isinstance(tokens, Reading):
        return stated
    palette = list(tokens.groups.get("palette") or [])
    known = {color["hex"].upper() for color in palette} | {color["token"] for color in palette}
    for index, color in enumerate(stated.groups.get("palette") or []):
        if color["hex"].upper() in known or color["token"] in known or len(palette) >= MAX_PALETTE:
            continue
        tokens.cite(f"palette/{len(palette)}", stated.evidence.get(f"palette/{index}"))
        known |= {color["hex"].upper(), color["token"]}
        palette.append(color)
    if palette:
        tokens.groups["palette"] = palette
    if "fonts" not in tokens.groups and "fonts" in stated.groups:
        tokens.groups["fonts"] = stated.groups["fonts"]
        tokens.cite("fonts", stated.evidence.get("fonts"))
    roles = dict(tokens.groups.get("text_roles") or {})
    for role, value in (stated.groups.get("text_roles") or {}).items():
        if role not in roles:
            roles[role] = value
            tokens.cite(f"text_roles/{role}", stated.evidence.get(f"text_roles/{role}"))
    if roles:
        tokens.groups["text_roles"] = roles
    return tokens


async def _profile_step(asker: Asker, gathered: Gathered, brand_name: str) -> Reading:
    user = f'The brand was registered under the name "{brand_name}".\n\nMaterial:\n\n{gathered.material}'
    try:
        raw = await asker.ask("brand_profile", _prompt("profile"), user,
                              check=lambda value: read_profile(value, brand_name).problems)
    except (LLMAuthError, LLMNotConfigured):
        raise
    except LLMError as exc:
        raise AppError("profile_failed", "The brand profile could not be read from the sources.",
                       "Run the import again. Nothing was saved.", 502) from exc
    reading = read_profile(raw, brand_name)
    if "profile" not in raw or not isinstance(raw.get("profile"), dict):
        raise AppError("profile_failed", "The brand profile could not be read from the sources.",
                       "Run the import again. Nothing was saved.", 502)
    return reading


async def _tokens_step(asker: Asker, gathered: Gathered, fonts: list[FontRef],
                       report: StepReporter) -> Reading | LLMError:
    available = sorted({font.family for font in fonts} | bundled_families())
    system = _prompt("tokens", color_roles=_color_roles_text(),
                     text_roles=", ".join(f"`{role}`" for role in TEXT_ROLES),
                     fonts_available=", ".join(available) or "none")
    user = f"Material:\n\n{gathered.material}{_harvest_text(gathered.sources)}"
    return await _design_step(asker, report, "tokens", "brand_tokens", system, user, read_tokens)


async def _rules_step(asker: Asker, gathered: Gathered, report: StepReporter) -> Reading | LLMError:
    system = _prompt("rules", visual_options=_visual_options_text(),
                     color_roles=", ".join(f"`{role}`" for role in COLOR_ROLES))
    user = f"Material:\n\n{gathered.material}"
    return await _design_step(asker, report, "rules", "brand_rules", system, user, read_rules)


async def _design_step(asker: Asker, report: StepReporter, key: str, step: str, system: str, user: str,
                       read: Callable[[dict[str, Any]], Reading]) -> Reading | LLMError:
    """``tokens`` or ``rules``: a failure degrades to the defaults instead of failing the job."""
    try:
        raw = await asker.ask(step, system, user, check=lambda value: read(value).problems)
    except LLMError as exc:
        log.warning("extract_step_failed", step=key, error=exc.code)
        report.skip(key, "Could not be read from the sources: neutral defaults are proposed")
        return exc
    reading = read(raw)
    if not reading.groups:
        report.skip(key, "Nothing was found in the sources: neutral defaults are proposed")
        return reading
    report.done(key)
    return reading


# --- proposals and the start of a run (used by the routes) ------------------------------------------------

def _proposal_view(row: models.BrandProposal) -> Proposal:
    entries: dict[str, ProvenanceEntry] = {}
    for pointer, value in provenance.split_stored(row.provenance)[0].items():
        try:
            entries[pointer] = ProvenanceEntry.model_validate(value)
        except ValidationError:
            continue
    return Proposal(
        id=row.id, brand_id=row.brand_id, status=row.status,  # type: ignore[arg-type]
        profile=BrandProfile.model_validate(row.profile), design_system=DesignSystem.model_validate(row.design_system),
        provenance=entries, issues=[DesignIssue.model_validate(item) for item in row.issues or []],
        font_resolution=[FontResolution.model_validate(item) for item in row.font_resolution or []],
        unmapped=[str(item) for item in row.unmapped or []],
        changes=[ProposalChange.model_validate(item) for item in row.changes or []],
        skipped_sources=[SkippedSource.model_validate(item) for item in row.skipped_sources or []],
        base_version_id=row.base_version_id, created_at=row.created_at)


def _proposal_row(session: Any, brand_id: str, proposal_id: str) -> models.BrandProposal:
    brand_row(session, brand_id)
    row = session.get(models.BrandProposal, proposal_id)
    if row is None or row.brand_id != brand_id:
        raise NotFound("This proposal does not exist.")
    return row


def get_proposal(ctx: TenantContext, brand_id: str, proposal_id: str) -> Proposal:
    with tenant_session(ctx) as session:
        return _proposal_view(_proposal_row(session, brand_id, proposal_id))


def latest_proposal(ctx: TenantContext, brand_id: str) -> Proposal:
    """The newest proposal of the brand, whatever its status."""
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        row = session.scalars(
            select(models.BrandProposal).where(models.BrandProposal.brand_id == brand_id)
            .order_by(models.BrandProposal.created_at.desc(), models.BrandProposal.id.desc()).limit(1)).first()
        if row is None:
            raise NotFound("This brand has no proposal yet.")
        return _proposal_view(row)


def discard_proposal(ctx: TenantContext, brand_id: str, proposal_id: str) -> Proposal:
    with tenant_session(ctx) as session:
        row = _proposal_row(session, brand_id, proposal_id)
        if row.status == "applied":
            raise Conflict(message="This proposal was already saved as a version.")
        row.status = "discarded"
        session.flush()
        return _proposal_view(row)


def start_extraction(ctx: TenantContext, brand_id: str, source_ids: list[str] | None = None) -> JobStarted:
    """Check that a run can do something, then submit the ``brand_extract`` job."""
    listed = sources.list_sources(ctx, brand_id)                      # NotFound for an unknown brand
    if source_ids is not None:
        known = {source.id for source in listed}
        unknown = [source_id for source_id in source_ids if source_id not in known]
        if unknown:
            raise NotFound("One of the selected sources does not exist.")
        usable = sum(1 for source in listed if source.id in set(source_ids) and source.status in ("ready", "pending"))
    else:
        usable = sources.usable_source_count(ctx, brand_id)
    if usable == 0:
        raise Conflict(message="This brand has no usable source yet.",
                       hint="Add a document, paste text or add a link first.")
    if not get_deps().settings.llm_configured:
        raise LLMNotConfigured()
    running = runner.active_job_id(ctx, "brand", brand_id)
    if running:
        return JobStarted(job_id=running)
    job_id = runner.submit(ctx, "brand_extract", {"brand_id": brand_id, "source_ids": source_ids},
                           subject=("brand", brand_id))
    return JobStarted(job_id=job_id)
