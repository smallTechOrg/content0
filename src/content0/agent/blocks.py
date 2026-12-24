"""The blocks every production prompt is assembled from, and the one way a step calls the model.

Everything here is built from the brand bundle and the request: no brand text lives in code or in the
prompt files.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from content0.agent import prompt_loader
from content0.agent.state import Fact, PostState, Run
from content0.channels import CHANNEL_ORDER, channel_info
from content0.contracts.brand import BrandBundle
from content0.contracts.design_system import DesignSystem
from content0.contracts.production import Direction
from content0.contracts.specs import AnySpec, CarouselSpec, VideoSpec
from content0.design.defaults import resolve_text_role, visual_options
from content0.llm.client import CallContext, LLMClient, LLMReply
from content0.llm.json_tools import chat_json

FACT_CHARS = 1800                 # of one fact in a prompt
EXAMPLE_CHARS = 900
MAX_EXAMPLES = 4
HEADLINE_CHARS_PER_LINE = 20      # a planning figure for the designer; the renderer measures the real fit
NO_FACTS = ("(none in the brand's knowledge or the attached references: state no specific facts, numbers, customers "
            "or features beyond those stated under GIVEN FACTS; keep every other claim general and put no number "
            "on any image that GIVEN FACTS does not state)")
GIVEN_HEADING = ("GIVEN FACTS (the team's own words for this post: every figure, name, date and claim stated here "
                 "is given, and is as valid a fact as anything under FACTS)")


OUTPUT_TOKENS = 24000             # the model may spend many output tokens before its JSON begins


class _Roomy:
    """The run's model client with the output budget of a production step: a reply that holds several
    captions or a whole storyboard must not be cut off at the general default."""

    def __init__(self, inner: LLMClient, max_tokens: int) -> None:
        self._inner, self._max_tokens = inner, max_tokens

    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply:
        return await self._inner.chat(messages, ctx=ctx, temperature=temperature,
                                      max_tokens=max_tokens or self._max_tokens, fast=fast)


class Reply(BaseModel):
    """Base of every reply shape: unknown keys are ignored, numbers given for strings are accepted."""

    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)


async def ask(run: Run, bundle: BrandBundle, prompt: str, values: dict[str, Any], *, schema: type[BaseModel],
              fast: bool = False, temperature: float = 0.7) -> Any:
    """One model call of a production step: the system prompt with the brand block, the step's prompt file
    with ``values``, the reply parsed and validated against ``schema`` (one repair inside ``chat_json``)."""
    name = f"production/{prompt}"
    messages = [
        {"role": "system", "content": prompt_loader.render("production/system", brand=brand_block(bundle))},
        {"role": "user", "content": prompt_loader.render(name, **values)},
    ]
    context = CallContext(tenant=run.ctx.tenant, job_id=run.report.job_id or None,
                          purpose=prompt_loader.step_of(name))
    budget = max(int(run.deps.settings.llm_max_tokens), OUTPUT_TOKENS)
    return await chat_json(_Roomy(run.deps.llm, budget), messages,  # type: ignore[arg-type]
                           ctx=context, usage=run.report.usage, temperature=temperature, fast=fast, schema=schema)


def clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _lines(label: str, items: list[str]) -> str:
    items = [item.strip() for item in items if item and item.strip()]
    return f"{label}:\n" + "\n".join(f"- {item}" for item in items) if items else ""


# --- brand ----------------------------------------------------------------------------------------------

def brand_block(bundle: BrandBundle) -> str:
    profile = bundle.profile
    parts = [f"BRAND: {profile.name or bundle.brand_name}"]
    if profile.tagline:
        parts.append(f"TAGLINE (never used as a series label): {profile.tagline}")
    if profile.summary.strip():
        parts.append(f"WHAT IT DOES: {profile.summary.strip()}")
    if profile.language and profile.language != "en":
        parts.append(f"LANGUAGE: write in the language with the code \"{profile.language}\".")
    voice = profile.voice
    if voice.description.strip() or voice.traits:
        described = voice.description.strip()
        traits = ", ".join(trait for trait in voice.traits if trait.strip())
        parts.append("VOICE: " + " ".join(piece for piece in (described, f"Traits: {traits}." if traits else "")
                                          if piece))
    else:
        parts.append("VOICE: (none given: write clearly, warmly and plainly)")
    parts.append(_lines("ALWAYS DO", list(voice.do)))
    parts.append(_lines("NEVER DO", list(voice.dont)))
    parts.append(_lines("AUDIENCE", [f"{item.name}: {item.description}".rstrip(": ") for item in profile.audience]))
    parts.append(_lines("OFFERINGS", [f"{item.name}: {item.description}".rstrip(": ")
                                      for item in sorted(profile.offerings, key=lambda item: item.priority)]))
    parts.append(_lines("CONTENT PILLARS", [f"{item.name}: {item.description}".rstrip(": ")
                                            for item in profile.pillars]))
    parts.append(_lines("SERIES", [f"{item.label}: {item.description}".rstrip(": ") for item in profile.series]))
    parts.append(_lines("GOALS", list(profile.goals)))
    examples = [f"({channel_info(example.channel).label}) {clip(example.text, EXAMPLE_CHARS)}"
                for example in profile.example_posts[:MAX_EXAMPLES] if example.text.strip()]
    parts.append(_lines("EXAMPLE POSTS IN THIS VOICE (match the taste, never copy)", examples))
    return "\n\n".join(part for part in parts if part)


def platform_rules(bundle: BrandBundle, channels: list[str]) -> str:
    """One line per channel: the platform's limits (``channels.py``) and the brand's own notes."""
    hashtags = bundle.profile.hashtags
    notes = {item.channel: item.notes.strip() for item in bundle.profile.channels if item.notes.strip()}
    lines = []
    for channel in [key for key in CHANNEL_ORDER if key in channels]:
        info = channel_info(channel)
        aim = int(info.caption_limit * 0.85) if info.caption_limit <= 500 else None
        rule = f"- {info.label}: at most {info.caption_limit} characters including spaces, links and hashtags"
        if aim:
            rule += f" (a hard limit: aim for {aim} or fewer)"
        limit = hashtags.max_per_post if info.hashtag_limit is None else min(hashtags.max_per_post,
                                                                              info.hashtag_limit)
        rule += f"; at most {limit} hashtags"
        if notes.get(channel):
            rule += f". Brand note: {notes[channel]}"
        lines.append(rule + ".")
    if hashtags.always:
        lines.append(f"- Hashtags the brand always uses (when hashtags fit): {' '.join(hashtags.always)}.")
    if hashtags.never:
        lines.append(f"- Hashtags the brand never uses: {' '.join(hashtags.never)}.")
    return "\n".join(lines)


# --- facts and direction --------------------------------------------------------------------------------

FACT_ORIGINS = (            # ref letter -> where the fact comes from, in the order the heading names them
    ("P", "the property item this post is made from [P] (its only source)"),
    ("K", "the brand's knowledge [K]"),
    ("R", "the attached references [R]"),
    ("S", "what the brand already published on this subject [S] (build on it, never repeat it)"),
)


def facts_heading(facts: list[Fact]) -> str:
    """Phase 1 facts (only [K] and [R]) keep their Phase 1 heading word for word."""
    letters = {fact.ref[:1] for fact in facts}
    if letters <= {"K", "R"}:
        return "FACTS (from the brand's knowledge [K] and the attached references [R])"
    named = [text for letter, text in FACT_ORIGINS if letter in letters]
    listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
    return f"FACTS (from {listed})"


def facts_block(facts: list[Fact]) -> str:
    if not facts:
        return f"FACTS\n{NO_FACTS}"
    return facts_heading(facts) + "\n" + "\n\n".join(
        f"[{fact.ref}] (from \"{clip(fact.title, 120)}\")\n{clip(fact.text, FACT_CHARS)}" for fact in facts)


def given_block(post: PostState) -> str:
    """What the person stated for this post (topic, angle, notes, source, basis): first-class facts, on a
    par with the brand's knowledge. The fact check measures a claim against this block and FACTS together."""
    direction, request = post.request.direction, post.request
    stated = [("Topic", request.topic), ("Angle", direction.angle), ("Notes", direction.notes),
              ("Source of the data", direction.source), ("Basis of the data", direction.basis)]
    lines = [f"{label}: \"{text.strip()}\"" for label, text in stated if text and text.strip()]
    return GIVEN_HEADING + "\n" + ("\n".join(lines) if lines else "(nothing stated)")


def known_facts(post: PostState) -> str:
    """Everything a post may state: what the team gave, then the knowledge hits and references."""
    return f"{given_block(post)}\n\n{facts_block(post.facts)}"


def fixed_lines(post: PostState) -> list[str]:
    """Overrides applied by code: the model is told they are fixed."""
    direction, request = post.request.direction, post.request
    fixed = []
    if request.format != "auto":
        fixed.append(f"format: {request.format}")
    if direction.visual_type:
        fixed.append(f"visual type: {direction.visual_type}")
    if direction.slide_count:
        fixed.append(f"number of slides: {direction.slide_count}")
    if direction.duration_s:
        fixed.append(f"video length: {direction.duration_s} seconds")
    if direction.series_label:
        fixed.append(f"series label: \"{direction.series_label}\"")
    if direction.source:
        fixed.append(f"source of the data: \"{direction.source}\"")
    if direction.basis:
        fixed.append(f"basis of the data: \"{direction.basis}\"")
    return fixed


def direction_block(post: PostState) -> str:
    """Precedence: explicit overrides, then the person's angle and notes, then learned brand notes (Phase 2),
    then brand defaults. With no learned note the block is exactly the Phase 1 block."""
    block = _direction_block(post)
    if post.notes:
        block += "\n" + _lines(LEARNED_HEADING, post.notes)
    return block


LEARNED_HEADING = ("WHAT THIS TEAM PREFERS (learned from earlier approvals and edits; the creative direction above "
                   "comes first)")
APPROVED_HEADING = "POSTS THIS TEAM APPROVED (newest first: match the taste, never copy)"


def _direction_block(post: PostState) -> str:
    direction: Direction = post.request.direction
    parts = []
    fixed = fixed_lines(post)
    if fixed:
        parts.append("FIXED BY THE REQUEST (already decided, applied by code: do not change):\n"
                     + "\n".join(f"- {line}" for line in fixed))
    spoken = []
    if direction.angle and direction.angle.strip():
        spoken.append(f"Angle: \"{direction.angle.strip()}\"")
    if direction.notes and direction.notes.strip():
        spoken.append(f"Notes: \"{direction.notes.strip()}\"")
    if spoken:
        parts.append("CREATIVE DIRECTION (follow this first):\n" + "\n".join(spoken))
    return "\n".join(parts) if parts else "CREATIVE DIRECTION: (none given: use the brand defaults)"


DIRECTION_RULES = ("Creative direction never overrides a brand rule. When it asks for something a rule forbids, "
                   "follow the rule and report the conflict.")


def plan_lines(post: PostState) -> str:
    plan = post.plan
    if plan is None:
        return ""
    lines = [f"Key message: {plan.key_message}", f"Angle: {plan.angle}"]
    if plan.audience_insight:
        lines.append(f"Audience insight: {plan.audience_insight}")
    if plan.facts_to_use:
        lines.append("Facts to use: " + ", ".join(f"[{ref}]" for ref in plan.facts_to_use))
    return "\n".join(lines)


def writing_context(post: PostState) -> str:
    """The shared context of the caption prompts of one post: topic, plan, direction, given facts, facts."""
    parts = [f"TOPIC\n{post.request.topic.strip()}", f"PLAN\n{plan_lines(post)}" if post.plan else "",
             direction_block(post), known_facts(post)]
    if post.approved:
        parts.append(_lines(APPROVED_HEADING, [f"({channel_info(example.channel).label}) "
                                               f"{clip(example.text, EXAMPLE_CHARS)}"
                                               for example in post.approved if example.text.strip()]))
    if post.used_hooks:
        parts.append(_lines("OPENINGS ALREADY USED (do not repeat)", post.used_hooks))
    return "\n\n".join(part for part in parts if part)


def captions_copy(post: PostState) -> str:
    """The final captions, as the copy a design belongs to."""
    shown = [f"[{channel_info(channel).label}]\n{caption.text.strip()}"
             for channel, caption in post.captions.items() if caption.text.strip()]
    return "\n\n".join(shown) if shown else "(no caption was written)"


# --- design -----------------------------------------------------------------------------------------------

def _visual_entry(design: DesignSystem, visual_type: str, when: str) -> str:
    options = visual_options(design, visual_type)
    if visual_type == "hero_number":
        limits = "One number and a short caption."
        shape = {"type": "hero_number", "value": "the number exactly as the copy writes it, e.g. 68%",
                 "caption": "what the number means, at most 10 words"}
    elif visual_type == "stat_rows":
        limits = (f"{options.get('min_rows')} to {options.get('max_rows')} rows. Only for shares: every value is "
                  "a percentage, and \"percent\" is that same number (0 to 100).")
        shape = {"type": "stat_rows", "rows": [{"value": "68%", "percent": 68, "caption": "at most 8 words"}]}
    elif visual_type == "compare_bars":
        roles = [str(role) for role in options.get("changed_roles") or ["highlight"]]
        limits = ("Exactly 2 bars. \"value\" is the number in \"value_text\". \"changed_index\" is the bar "
                  "(0 or 1) that changed; \"moved\" is false when both values are equal. \"changed_role\" is "
                  f"one of: {', '.join(roles)}.")
        shape = {"type": "compare_bars",
                 "bars": [{"label": "at most 3 words", "value_text": "41%", "value": 41},
                          {"label": "at most 3 words", "value_text": "68%", "value": 68}],
                 "changed_index": 1, "changed_role": roles[0], "moved": True, "axis_label": None}
    elif visual_type == "ranked_bars":
        order = "highest value first" if options.get("sort") == "desc" else "in the order of the copy"
        limits = (f"{options.get('min_bars')} to {options.get('max_bars')} bars, {order}. \"value\" is the "
                  "number in \"value_text\". \"key_index\" is the position (from 0) of the bar the post is about.")
        shape = {"type": "ranked_bars",
                 "bars": [{"label": "at most 3 words", "value_text": "12.5%", "value": 12.5}], "key_index": 0}
    elif visual_type == "steps":
        limits = (f"{options.get('min_steps')} to {options.get('max_steps')} steps. Do not write step numbers: "
                  "code draws them. No digits in titles unless the copy has that number.")
        shape = {"type": "steps", "steps": [{"title": "at most 5 words", "detail": "at most 9 words, or null"}]}
    else:
        attribution = ("who said it, exactly as the copy names them, or null"
                       if options.get("attribution", True) else None)
        limits = "One sentence of at most 22 words taken from the copy. No numbers unless the copy has them."
        if attribution is None:
            limits += " \"attribution\" is always null."
        shape = {"type": "quote", "text": "the sentence", "attribution": attribution}
    return (f"- {visual_type}: use when: {when.strip() or 'it fits the content.'}\n  Limits: {limits}\n"
            f"  Shape: {json.dumps(shape, ensure_ascii=False)}")


def visuals_block(bundle: BrandBundle) -> str:
    design = bundle.design
    head = "ALLOWED VISUALS (the \"visual\" of a design is exactly one of these shapes)"
    entries = "\n".join(_visual_entry(design, entry.type, entry.when) for entry in design.visuals.allowed)
    return f"{head}\n{entries}" if entries else f"{head}\n(the brand allows no visual)"


def headline_budget(design: DesignSystem) -> tuple[int, int]:
    """(lines, characters) a headline should stay within. A planning figure: the renderer measures."""
    region = design.region("headline")
    role = resolve_text_role(design, (region.text_role if region else None) or "headline")
    lines = (region.max_lines if region and region.max_lines else None) or (role.max_lines if role else 3) or 3
    return lines, min(140, max(HEADLINE_CHARS_PER_LINE, HEADLINE_CHARS_PER_LINE * lines))


def rules_block(bundle: BrandBundle) -> str:
    """The anatomy's text regions with their limits and the brand's copy rules, as the designer must obey
    them. Each line states a rule that ``check_spec`` or preflight measures."""
    design, rules = bundle.design, bundle.design.copy_rules
    lines_limit, chars = headline_budget(design)
    out = ["RULES FOR THE WORDS ON THE IMAGE (code checks each one)"]
    out.append(f"- Headline: required; at most {chars} characters including spaces (it must fit in {lines_limit} "
               f"lines of large type; {max(3, chars // 7)} words or fewer is a good length). Count before you "
               "answer.")
    region = design.region("headline")
    bounds = region.highlight if region else None
    if bounds is None or bounds.max == 0:
        out.append("- \"highlight\": always [].")
    else:
        count = str(bounds.min) if bounds.min == bounds.max else f"{bounds.min} to {bounds.max}"
        out.append(f"- \"highlight\": {count} phrase(s) of 1 to 3 words, each copied character for character "
                   "from the headline: the words that carry the point.")
    role = resolve_text_role(design, (region.text_role if region else None) or "headline")
    case = role.case if role and role.case in ("sentence", "title", "upper") else None
    if case is None and rules.case == "sentence":
        case = "sentence"
    if case == "sentence":
        out.append("- Sentence case: capitalise only the first word and proper nouns. No Title Case, no ALL "
                   "CAPS.")
    elif case == "title":
        out.append("- Title case for the headline: capitalise every main word.")
    if rules.max_words is not None:
        counted = " plus ".join({"headline": "the headline", "hero_visual": "every text of the visual",
                                 "series_label": "the series label", "footer": "the footer"}.get(part, part)
                                for part in rules.max_words_parts)
        out.append(f"- Word limit: {counted} together have at most {rules.max_words} words per image. Aim for "
                   f"{max(6, int(rules.max_words * 0.75))} or fewer.")
    else:
        out.append("- Keep it short: an image is read in two seconds. About 25 words in all is plenty.")
    if rules.forbid_question_marks or design.rule("question_marks") is not None:
        out.append("- No question mark anywhere on the image: write statements, not questions.")
    if rules.numbers_verbatim or design.visuals.rules.only_numbers_from_copy:
        out.append("- Numbers: every number on the image must appear in the captions, GIVEN FACTS or FACTS, "
                   "written the same way with the same unit (\"68%\" stays \"68%\", never \"68 percent\", "
                   "\"two thirds\" or a rounded value). Never calculate, combine, convert or estimate a number. "
                   "This includes numbers in headlines, captions, labels and step titles.")
    if design.visuals.rules.chart_when_numbers:
        out.append("- When the copy gives numbers that carry the point, show them in a number or chart visual.")
    if rules.forbidden_words:
        out.append("- Never use these words on the image: " + ", ".join(f"\"{word}\"" for word in
                                                                         rules.forbidden_words) + ".")
    if rules.one_idea:
        out.append("- One idea per image.")
    if rules.never_add_claims:
        out.append("- Add no claim that the copy does not make.")
    return "\n".join(out)


def post_rules(post: PostState) -> str:
    """What code fixes for this post's designs: the series label, the footer, a forced visual type."""
    design, direction, plan = post.bundle.design, post.request.direction, post.plan
    out = []
    if direction.visual_type:
        out.append(f"- The visual type is fixed by the request: use \"{direction.visual_type}\" for every "
                   "design.")
    label = series_label_for(post)
    if design.region("series_label") is None:
        out.append("- \"series_label\": always \"\".")
    elif label:
        out.append(f"- \"series_label\": code sets it to \"{label}\"; write \"\".")
    else:
        out.append("- \"series_label\": a label of at most 3 words naming the theme, or \"\". Never the "
                   "brand's tagline.")
    if design.region("footer") is not None:
        source = direction.source or (plan.source if plan else None)
        basis = direction.basis or (plan.basis if plan else None)
        shown = f"source \"{source}\"" + (f", basis \"{basis}\"" if basis else "") if source else "no source"
        out.append(f"- \"footer\": code fills it from the plan's attribution ({shown}); write "
                   "{\"source\": null, \"basis\": null}. Never write a source into another field.")
    return "\n".join(out)


def design_rules(post: PostState) -> str:
    return f"{rules_block(post.bundle)}\n{post_rules(post)}"


def series_label_for(post: PostState) -> str:
    """Direction, else the plan's label, else the brand's first series: never the tagline, at most 40
    characters."""
    profile = post.bundle.profile
    candidates = [post.request.direction.series_label, post.plan.series_label if post.plan else None,
                  profile.series[0].label if profile.series else None]
    tagline = "".join(ch for ch in (profile.tagline or "").casefold() if ch.isalnum())
    for candidate in candidates:
        label = " ".join((candidate or "").split())
        if not label:
            continue
        if tagline and "".join(ch for ch in label.casefold() if ch.isalnum()) == tagline:
            continue
        return label[:40].rstrip()
    return ""


def spec_json(spec: AnySpec) -> str:
    """A spec as the designer sees it: the motion of a video is not the designer's to write."""
    data = spec.model_dump(mode="json")
    if isinstance(spec, VideoSpec):
        data.pop("motion", None)
    return json.dumps(data, ensure_ascii=False, indent=1)


def spec_shape(spec_kind: str) -> str:
    slide = ('{"series_label": "", "headline": "...", "highlight": ["..."], "visual": {"type": "..."}, '
             '"footer": {"source": null, "basis": null}}')
    if spec_kind == "carousel":
        return f'{{"slides": [{slide}]}}'
    if spec_kind == "video":
        return f'{{"scenes": [{{"slide": {slide}, "hold_ms": 2500}}]}}'
    return slide


def kind_of(spec: AnySpec) -> str:
    if isinstance(spec, CarouselSpec):
        return "carousel"
    if isinstance(spec, VideoSpec):
        return "video"
    return "image"
