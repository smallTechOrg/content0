"""Pipeline step ``plan``: angle, facts, attribution and format, fixed once per post."""

from __future__ import annotations

from pydantic import Field

from content0.agent import blocks
from content0.agent.state import PlanDraft, PostState, Run
from content0.agent.steps.context import resolve_mode, resolve_sizes
from content0.contracts.production import AlreadySaidRef, Attribution, Plan, PlanFact
from content0.contracts.properties import AlreadySaid
from content0.llm.client import LLMInvalidOutput

PLAN_BATCH = 4
STORED_FACT_CHARS = 4000


class _Attribution(blocks.Reply):
    source: str | None = None
    basis: str | None = None


class _PlanItem(blocks.Reply):
    id: str
    title: str = ""
    key_message: str
    angle: str = ""
    audience_insight: str = ""
    format: str = ""
    format_reason: str = ""
    facts_to_use: list[str] = Field(default_factory=list)
    attribution: _Attribution | None = None
    series_label: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    direction_conflicts: list[str] = Field(default_factory=list)


class _PlanReply(blocks.Reply):
    posts: list[_PlanItem]


def _post_entry(item_id: str, post: PostState) -> str:
    request = post.request
    fixed = f"fixed: {request.format}" if request.format != "auto" else "auto: you choose image or carousel"
    return "\n".join([
        f"### POST {item_id}",
        f"Channels: {', '.join(request.channels)}",
        f"Format: {fixed}",
        f"TOPIC\n{request.topic.strip()}",
        blocks.direction_block(post),
        blocks.known_facts(post),
    ])


async def plan_batch(run: Run, posts: list[PostState]) -> None:
    """One call for up to four posts of one brand. Raises ``LLMError`` when a post has no usable plan."""
    ids = {f"p{number}": post for number, post in enumerate(posts, start=1)}
    reply: _PlanReply = await blocks.ask(run, posts[0].bundle, "plan", {
        "direction_rules": blocks.DIRECTION_RULES,
        "posts": "\n\n".join(_post_entry(item_id, post) for item_id, post in ids.items()),
    }, schema=_PlanReply, fast=True, temperature=0.6)
    by_id = {item.id.strip().lower(): item for item in reply.posts}
    if len(ids) == 1 and len(reply.posts) == 1:
        by_id.setdefault("p1", reply.posts[0])
    missing = [item_id for item_id in ids if item_id not in by_id or not by_id[item_id].key_message.strip()]
    if missing:
        raise LLMInvalidOutput("The planner skipped some posts.")
    for item_id, post in ids.items():
        post.plan = _checked(post, by_id[item_id])


def _stated(value: str | None, haystack: str) -> str | None:
    """An attribution is kept only when it is copied from the facts, the topic or the direction."""
    clean = " ".join((value or "").split())
    if not clean or clean.casefold() in ("null", "none", "n/a"):
        return None
    return clean if clean.casefold() in haystack else None


def _checked(post: PostState, item: _PlanItem) -> PlanDraft:
    direction = post.request.direction
    known = {fact.ref.upper() for fact in post.facts}
    refs = [ref.strip().strip("[]").upper() for ref in item.facts_to_use]
    haystack = " ".join(" ".join(text.split()) for text in (
        post.request.topic, direction.angle or "", direction.notes or "",
        *(f"{fact.title} {fact.text}" for fact in post.facts))).casefold()
    attribution = item.attribution or _Attribution()
    source, basis = _stated(attribution.source, haystack), _stated(attribution.basis, haystack)
    gaps = [gap for gap in item.gaps if gap.strip()]
    if attribution.source and not source and not direction.source and (attribution.source or "").strip().lower() \
            not in ("null", "none", "n/a", ""):
        gaps.append("The source of the main claim is not stated in the brand's material or the direction.")
    return PlanDraft(
        title=" ".join(item.title.split())[:80], key_message=item.key_message.strip(), angle=item.angle.strip(),
        audience_insight=item.audience_insight.strip(),
        format=item.format.strip().lower(), format_reason=item.format_reason.strip(),
        facts_to_use=[ref for ref in dict.fromkeys(refs) if ref in known],
        source=direction.source or source, basis=direction.basis or (basis if (direction.source or source) else None),
        series_label=" ".join((item.series_label or "").split()),
        assumptions=[text for text in item.assumptions if text.strip()], gaps=gaps,
        direction_conflicts=[text for text in item.direction_conflicts if text.strip()],
    )


def resolve_format_mode_sizes(post: PostState) -> None:
    """Direction > plan > brand defaults. With ``auto`` the plan chooses between image and carousel (A04)."""
    request = post.request
    if request.format != "auto":
        post.format = request.format
    else:
        post.format = post.plan.format if post.plan and post.plan.format in ("image", "carousel") else "image"
    post.mode, note = resolve_mode(post.bundle, request.direction)
    if note:
        post.warnings.append(note)
    post.size_keys = resolve_sizes(post.bundle, list(request.channels), request.direction.sizes,
                                    request.direction.export_sizes)


def stored_plan(post: PostState) -> Plan | None:
    """The plan as the post keeps it (``post.plan``): what the person sees, and the facts numbers may come
    from on later edits."""
    plan = post.plan
    if plan is None:
        return None
    return Plan(
        key_message=plan.key_message, angle=plan.angle, audience_insight=plan.audience_insight,
        format_reason=plan.format_reason, assumptions=plan.assumptions, gaps=plan.gaps,
        facts=[PlanFact(ref=fact.ref, title=fact.title[:300], text=fact.text[:STORED_FACT_CHARS])
               for fact in post.facts],
        attribution=Attribution(source=plan.source, basis=plan.basis),
        direction_conflicts=plan.direction_conflicts, source_warnings=list(dict.fromkeys(post.warnings)),
        already_said=[AlreadySaidRef(item_id=passage.item_id, title=passage.title[:300], url=passage.url)
                      for passage in _distinct_items(post)] or None,
    )


def _distinct_items(post: PostState) -> list[AlreadySaid]:
    """The "already said" passages of a post, one per property item, best first."""
    seen: dict[str, AlreadySaid] = {}
    for passage in post.already_said:
        seen.setdefault(passage.item_id, passage)
    return list(seen.values())
