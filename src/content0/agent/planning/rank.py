"""Steps ``rank`` and ``assign`` of ``weekly_batch``: code only, never the model (agent.md › Weekly planning).

Score of a candidate on a slot = pinned idea (always in) + gap weight + backlog priority + freshness of the
source - similarity to what was posted in the last 30 days (+ small bonuses for the slot's pillar and the
theme in effect). Assignment puts the best candidate on each slot, keeps the runner-up as the alternative,
never repeats a topic (and so never a pillar-and-topic pair) or an idea within the week, and places every
pinned idea (A74).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from content0.contracts.planning import CandidateOrigin, CoverageMatrix, TopicCandidate

PINNED_BONUS = 100.0
GAP_WEIGHT = 3.0
SIMILARITY_WEIGHT = 2.0
SLOT_PILLAR_BONUS = 0.5
THEME_BONUS = 0.3
PERFORMANCE_WEIGHT = 1.0           # Phase 4: lift of the pillar and format over the brand's mean engagement rate
SAME_TOPIC = 0.8                   # word overlap (Jaccard) from which two topics are "one topic"
PRIORITY = {"high": 1.0, "normal": 0.6, "low": 0.2}
ORIGIN_PRIORITY = {"property_item": 0.6, "activity": 0.6, "strategy": 0.3, "knowledge": 0.3}
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOP = frozenset("""a an and are as at be but by for from has have how in into is it its of on or our that the
their this to was we what when why will with you your about more most than then them they these those can not
just get gets new one two own out over via""".split())


# --- text -----------------------------------------------------------------------------------------------------

def topic_key(text: str) -> str:
    """The normalised topic: lower case, words only."""
    return " ".join(_WORD.findall(text.lower()))


def words(text: str) -> frozenset[str]:
    return frozenset(word for word in _WORD.findall(text.lower()) if len(word) > 2 and word not in _STOP)


def similarity(a: Iterable[str] | str, b: Iterable[str] | str) -> float:
    """Jaccard overlap of the content words (0..1)."""
    left = words(a) if isinstance(a, str) else frozenset(a)
    right = words(b) if isinstance(b, str) else frozenset(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def same_topic(a: str, b: str) -> bool:
    return topic_key(a) == topic_key(b) or similarity(a, b) >= SAME_TOPIC


# --- inputs ---------------------------------------------------------------------------------------------------

@dataclass
class SlotInfo:
    """An open slot as ranking sees it. ``key`` is the slot's id in the prompt (``S1``)."""

    key: str
    slot_id: str
    channel: str
    format: str                        # auto | image | carousel | video
    pillar: str | None = None
    theme_pillar: str | None = None
    asked: bool = True                 # the model was asked for this slot (not a slot with a hand-set topic)
    answered: bool = False             # the model gave at least one candidate for it
    order: int = 0                     # by time


@dataclass
class Candidate:
    """One topic candidate before it is placed. ``slot_key`` None: added by code (a pinned idea the model did
    not propose). ``flexible``: the format is only a suggestion and follows the slot's."""

    topic: str
    pillar: str | None
    why_now: str
    origin: CandidateOrigin
    format: str                        # image | carousel | video (suggested)
    slot_key: str | None = None
    pinned: bool = False
    priority: str | None = None        # backlog priority of an idea
    freshness: float = 0.2             # 0..1
    flexible: bool = True
    idea_id: str | None = None
    _words: frozenset[str] = field(default=frozenset(), repr=False)

    def __post_init__(self) -> None:
        self._words = words(self.topic)


@dataclass
class Placed:
    candidate: Candidate
    score: float

    def view(self, slot: SlotInfo) -> TopicCandidate:
        fmt = self.candidate.format
        if slot.format in ("image", "carousel", "video"):
            fmt = slot.format
        return TopicCandidate(topic=self.candidate.topic, pillar=self.candidate.pillar,
                              why_now=self.candidate.why_now, origin=self.candidate.origin,
                              format=fmt, score=round(self.score, 3))  # type: ignore[arg-type]


@dataclass
class Assignment:
    chosen: Placed | None = None
    alternative: Placed | None = None


# --- scoring --------------------------------------------------------------------------------------------------

def gap_weights(matrix: CoverageMatrix | None) -> dict[tuple[str, str, str], float]:
    """(pillar, channel, format) -> 0..1: the share of the target that is missing, averaged over 30 and 90
    days."""
    if matrix is None:
        return {}
    ratios: dict[tuple[str, str, str], dict[int, float]] = {}
    for gap in matrix.gaps:
        if gap.target <= 0:
            continue
        key = (gap.pillar.strip().lower(), gap.channel, gap.format)
        ratios.setdefault(key, {})[gap.window] = min(1.0, max(0.0, gap.missing / gap.target))
    return {key: sum(found.get(window, 0.0) for window in (30, 90)) / 2 for key, found in ratios.items()}


def gap_format(slot: SlotInfo, candidate: Candidate) -> str:
    """The format a post on this slot counts as in coverage (``auto`` counts as image, A04)."""
    if slot.format in ("image", "carousel", "video"):
        return slot.format
    return candidate.format if candidate.format in ("image", "carousel") else "image"


def score(candidate: Candidate, slot: SlotInfo, *, gaps: dict[tuple[str, str, str], float],
          recent: list[frozenset[str]], performed: dict[str, dict[str, float]] | None = None) -> float:
    value = PINNED_BONUS if candidate.pinned else 0.0
    pillar = (candidate.pillar or "").strip().lower()
    if performed:                      # A198: the weekly batch prefers what performed
        value += PERFORMANCE_WEIGHT * performed.get("pillar", {}).get(pillar, 0.0)
        value += PERFORMANCE_WEIGHT * performed.get("format", {}).get(gap_format(slot, candidate), 0.0)
    if pillar:
        value += GAP_WEIGHT * gaps.get((pillar, slot.channel, gap_format(slot, candidate)), 0.0)
    if candidate.origin.kind == "idea":
        value += PRIORITY.get(candidate.priority or "normal", PRIORITY["normal"])
    else:
        value += ORIGIN_PRIORITY.get(candidate.origin.kind, 0.3)
    value += max(0.0, min(1.0, candidate.freshness))
    if recent and candidate._words:
        value -= SIMILARITY_WEIGHT * max(similarity(candidate._words, seen) for seen in recent)
    if pillar and slot.pillar and pillar == slot.pillar.strip().lower():
        value += SLOT_PILLAR_BONUS
    if pillar and slot.theme_pillar and pillar == slot.theme_pillar.strip().lower():
        value += THEME_BONUS
    return value


def fits(candidate: Candidate, slot: SlotInfo) -> bool:
    """A candidate respects the slot's format: the slot leaves the format open, the formats agree, or the
    candidate's format is only a suggestion."""
    return slot.format == "auto" or candidate.flexible or candidate.format == slot.format


# --- assignment -----------------------------------------------------------------------------------------------

class _Taken:
    """Topics and ideas already in the week."""

    def __init__(self, topics: Iterable[str] = (), ideas: Iterable[str] = ()) -> None:
        self.topics: list[str] = [topic for topic in topics if topic]
        self.ideas: set[str] = {idea for idea in ideas if idea}

    def clashes(self, candidate: Candidate) -> bool:
        if candidate.idea_id and candidate.idea_id in self.ideas:
            return True
        return any(same_topic(candidate.topic, topic) for topic in self.topics)

    def add(self, candidate: Candidate) -> None:
        self.topics.append(candidate.topic)
        if candidate.idea_id:
            self.ideas.add(candidate.idea_id)


def assign(slots: list[SlotInfo], candidates: list[Candidate], *, matrix: CoverageMatrix | None,
           recent_topics: list[str], taken_topics: Iterable[str] = (),
           taken_ideas: Iterable[str] = (),
           performed: dict[str, dict[str, float]] | None = None) -> dict[str, Assignment]:
    """Best candidate per slot and its runner-up. ``taken_*``: topics and ideas already on the week (slots
    with a hand-set topic). Slots the model did not answer stay without a candidate, except that a pinned
    idea may be placed on one when no answered slot is free."""
    gaps = gap_weights(matrix)
    recent = [found for found in (words(text) for text in recent_topics) if found]
    by_key = {slot.key: slot for slot in slots}
    asked = [slot for slot in slots if slot.asked]
    result: dict[str, Assignment] = {slot.key: Assignment() for slot in asked}
    taken = _Taken(taken_topics, taken_ideas)
    used: set[int] = set()

    def value(candidate: Candidate, slot: SlotInfo) -> float:
        return score(candidate, slot, gaps=gaps, recent=recent, performed=performed)

    # 1. each slot's own candidates, best first over the whole week
    pairs = [(value(candidate, by_key[candidate.slot_key]), -by_key[candidate.slot_key].order, index)
             for index, candidate in enumerate(candidates)
             if candidate.slot_key in result and fits(candidate, by_key[candidate.slot_key])]
    for points, _order, index in sorted(pairs, key=lambda pair: (-pair[0], -pair[1], pair[2])):
        candidate = candidates[index]
        slot_key = candidate.slot_key or ""
        if result[slot_key].chosen is not None or index in used or taken.clashes(candidate):
            continue
        result[slot_key].chosen = Placed(candidate, points)
        taken.add(candidate)
        used.add(index)

    # 2. every pinned idea is in the week (A74)
    pinned_ideas = list(dict.fromkeys(candidate.idea_id for candidate in candidates
                                      if candidate.pinned and candidate.idea_id))
    for idea_id in pinned_ideas:
        if idea_id in taken.ideas:
            continue
        options = [(index, candidate) for index, candidate in enumerate(candidates)
                   if candidate.idea_id == idea_id and index not in used and not taken.clashes(candidate)]
        free = [slot for slot in asked if result[slot.key].chosen is None]
        choices = [(value(candidate, slot) + (1.0 if slot.answered else 0.0), -slot.order, -index, slot)
                   for index, candidate in options for slot in free if fits(candidate, slot)]
        if not choices:                        # every fitting slot is taken: the weakest non-pinned choice gives way
            choices = [(-(assignment.chosen.score), -slot.order, -index, slot)
                       for index, candidate in options for slot in asked
                       if (assignment := result[slot.key]).chosen is not None
                       and not assignment.chosen.candidate.pinned and fits(candidate, slot)]
        if not choices:
            continue
        _points, _order, negative_index, slot = max(choices, key=lambda choice: choice[:3])
        displaced = result[slot.key].chosen
        if displaced is not None:
            taken.topics.remove(displaced.candidate.topic)
            taken.ideas.discard(displaced.candidate.idea_id or "")
            used.discard(next(index for index, item in enumerate(candidates) if item is displaced.candidate))
        candidate = candidates[-negative_index]
        result[slot.key].chosen = Placed(candidate, value(candidate, slot))
        taken.add(candidate)
        used.add(-negative_index)

    # 3. an answered slot whose own candidates all repeated another topic takes the best unused one
    for slot in sorted(asked, key=lambda item: item.order):
        if result[slot.key].chosen is not None or not slot.answered:
            continue
        pool = [(value(candidate, slot), index) for index, candidate in enumerate(candidates)
                if index not in used and fits(candidate, slot) and not taken.clashes(candidate)]
        if pool:
            points, index = max(pool, key=lambda pair: (pair[0], -pair[1]))
            result[slot.key].chosen = Placed(candidates[index], points)
            taken.add(candidates[index])
            used.add(index)

    # 4. the runner-up of each slot: its own candidates first (every slot before any borrows), then for a slot
    #    still without one, the best unused candidate of another slot
    alternatives = _Taken()
    ordered = sorted(asked, key=lambda item: item.order)
    for borrow in (False, True):
        for slot in ordered:
            chosen = result[slot.key].chosen
            if chosen is None or result[slot.key].alternative is not None or (borrow and not slot.answered):
                continue

            def usable(index: int, candidate: Candidate, chosen: Placed = chosen, slot: SlotInfo = slot) -> bool:
                return (index not in used and fits(candidate, slot) and not taken.clashes(candidate)
                        and not alternatives.clashes(candidate)
                        and not same_topic(candidate.topic, chosen.candidate.topic))

            pool = [(value(candidate, slot), index) for index, candidate in enumerate(candidates)
                    if (candidate.slot_key is not None and candidate.slot_key != slot.key if borrow
                        else candidate.slot_key == slot.key) and usable(index, candidate)]
            if pool:
                points, index = max(pool, key=lambda pair: (pair[0], -pair[1]))
                result[slot.key].alternative = Placed(candidates[index], points)
                alternatives.add(candidates[index])
                used.add(index)
    return result
