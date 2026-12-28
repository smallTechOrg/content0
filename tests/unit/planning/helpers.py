"""Planning inputs built in memory (no database): slots, ideas, property items and a profile with three pillars."""

from __future__ import annotations

import datetime as dt

from content0.agent.planning.collect import IdeaInfo, ItemInfo, OpenSlot, PastPost, PlanningInputs
from content0.agent.planning.rank import Candidate, SlotInfo
from content0.contracts.brand import Pillar
from content0.contracts.planning import CandidateOrigin
from content0.design.defaults import default_profile

TODAY = dt.date(2027, 3, 17)
WEEK = dt.date(2027, 3, 22)
PILLARS = ("Proof", "Product", "People")


def slot(number: int, channel: str = "x", fmt: str = "image", pillar: str | None = None) -> OpenSlot:
    day = WEEK + dt.timedelta(days=(number - 1) % 7)
    return OpenSlot(key=f"S{number}", slot_id=f"sl_{number}", starts_at=dt.datetime.combine(day, dt.time(12, 30),
                                                                                           tzinfo=dt.UTC),
                    local_date=day, local_time="12:30", channel=channel, format=fmt, pillar=pillar, theme=None)


def idea(number: int, text: str, *, pinned: bool = False, priority: str = "normal",
         pillar: str | None = "Proof", fmt: str | None = None) -> IdeaInfo:
    return IdeaInfo(id=f"idea_{number}", key=f"I{number}", text=text, pillar=pillar, format=fmt, priority=priority,
                    pinned=pinned, source="person", reason="", link=None,
                    created_at=dt.datetime.combine(TODAY - dt.timedelta(days=number), dt.time(), tzinfo=dt.UTC))


def inputs(slots: list[OpenSlot], ideas: list[IdeaInfo] | None = None,
           posts: list[PastPost] | None = None) -> PlanningInputs:
    profile = default_profile("Planner Co").model_copy(update={
        "pillars": [Pillar(name=name, share=share, description="") for name, share in zip(PILLARS, (0.5, 0.3, 0.2),
                                                                                          strict=True)]})
    items = [ItemInfo(id="pi_1", key="P1", title="Field guide: planning a quarter", url=None,
                      property_name="Blog", published_at=dt.datetime(2027, 3, 14, tzinfo=dt.UTC), pillar=None,
                      excerpt="How six content leads plan a quarter in one afternoon.")]
    return PlanningInputs(batch_id="wb_1", brand_id="br_1", brand_name="Planner Co", week_start=WEEK,
                          week_end=WEEK + dt.timedelta(days=6), today=TODAY, profile=profile, slots=slots,
                          ideas=ideas or [], items=items, posts=posts or [], notes=[], already_said=[])


def info(number: int, *, fmt: str = "image", pillar: str | None = None, answered: bool = True,
         channel: str = "x") -> SlotInfo:
    return SlotInfo(key=f"S{number}", slot_id=f"sl_{number}", channel=channel, format=fmt, pillar=pillar,
                    answered=answered, order=number)


def cand(topic: str, slot_key: str | None, *, pillar: str | None = "Proof", kind: str = "strategy",
         idea_id: str | None = None, pinned: bool = False, priority: str | None = None, fmt: str = "image",
         flexible: bool = True, freshness: float = 0.2) -> Candidate:
    origin = CandidateOrigin(kind=kind, id=idea_id, title=topic[:40])  # type: ignore[arg-type]
    return Candidate(topic=topic, pillar=pillar, why_now="Because.", origin=origin, format=fmt, slot_key=slot_key,
                     pinned=pinned, priority=priority, freshness=freshness, flexible=flexible, idea_id=idea_id)
