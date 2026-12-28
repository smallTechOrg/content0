"""The planning fixture brand: 40 past posts, 12 open ideas (2 pinned), 3 property items not yet repurposed, and a
cadence of two LinkedIn slots and seven X slots a week (calendar-planning.md › Success criteria).

Shared by the fake-LLM tests (``tests/integration/planning``) and the live test
(``tests/live/test_planning_live.py``). Everything is relative to ``today`` (a date in the tenant's zone; the
fixture leaves the zone unset, so UTC). ``expected_coverage`` computes the coverage counts and targets from the
fixture's own definition, independently of ``properties/coverage.py``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field

from content0.contracts.brand import Offering, Pillar
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.design.defaults import default_profile
from content0.tenancy.context import TenantContext
from tests.unit.posts.helpers import make_brand

PILLARS = (("Proof", 0.5, "Customer results and numbers that show the product works"),
           ("Product", 0.3, "How the product works and what is new in it"),
           ("People", 0.2, "The team, the culture and how work gets done"))
# (channel, weekday, time, format): two LinkedIn posts (Tue, Thu) and an X post every day
CADENCE = [("linkedin", 1, "09:00", "auto"), ("linkedin", 3, "09:00", "auto"),
           *[("x", day, "12:30", "image") for day in range(7)]]
IDEAS = [  # (text, priority, pinned, pillar, format)
    ("How Northwind cut onboarding from three weeks to four days with the planner", "high", True, "Proof", None),
    ("Launch note: the new approval queue that lets leads sign off posts in one click", "high", True, "Product",
     None),
    ("Five mistakes teams make when they plan social posts a week at a time", "normal", False, "Product",
     "carousel"),
    ("A day with our support lead: what customers ask in their first month", "normal", False, "People", None),
    ("Why we publish our roadmap in public and what it changed for sales calls", "normal", False, "People", None),
    ("The checklist we use before any customer story goes live", "low", False, "Proof", "carousel"),
    ("What changed after we moved design reviews to asynchronous comments", "normal", False, "People", None),
    ("Three numbers from our customer survey that surprised the product team", "high", False, "Proof", None),
    ("How the brand kit keeps twelve freelancers on one visual style", "normal", False, "Product", None),
    ("Our hiring loop for designers, step by step", "low", False, "People", "carousel"),
    ("Retail chain case: one calendar for forty stores instead of forty spreadsheets", "normal", False, "Proof",
     None),
    ("The keyboard shortcuts power users ask for most", "low", False, "Product", None),
]
ITEMS = [  # (title, text)
    ("Field guide: planning a quarter of content in one afternoon",
     "Most teams plan content a week at a time and lose the thread. We sat down with six content leads and "
     "wrote down how they plan a full quarter in one afternoon: pick three pillars, fix a cadence per channel, "
     "and keep a backlog that anyone can add to. The calendar then fills itself from the backlog."),
    ("Release notes: approval queue and comments on slides",
     "This release adds an approval queue for content leads. Editors submit a post, leads comment on a single "
     "slide or caption, and a post that passes every check can be approved together with others in one go."),
    ("Customer story: how a retail chain replaced its content spreadsheet",
     "A retail chain with forty stores ran its social calendar in a shared spreadsheet. After moving to one "
     "calendar with a cadence per store, the team spent two hours a week on planning instead of ten."),
]


@dataclass
class PastPostSpec:
    day: dt.date
    pillar: str | None
    channels: list[str]
    format: str
    topic: str


@dataclass
class PlanningFixture:
    brand_id: str
    today: dt.date
    idea_ids: list[str]
    pinned_ids: list[str]
    item_ids: list[str]
    post_ids: list[str]
    posts: list[PastPostSpec] = field(default_factory=list)

    @property
    def idea_texts(self) -> dict[str, str]:
        return {idea_id: IDEAS[index][0] for index, idea_id in enumerate(self.idea_ids)}


def past_posts(today: dt.date) -> list[PastPostSpec]:
    """40 posts over the last 79 days: every fifth has no pillar; LinkedIn, X or both; images and carousels."""
    specs = []
    channel_sets = (["linkedin"], ["x"], ["linkedin", "x"], ["x"])
    for index in range(40):
        pillar = None if index % 5 == 4 else PILLARS[index % 3][0]
        specs.append(PastPostSpec(day=today - dt.timedelta(days=2 * index + 1), pillar=pillar,
                                  channels=list(channel_sets[index % 4]),
                                  format="carousel" if index % 6 == 0 else "image",
                                  topic=f"Past post {index + 1}: lesson number {index + 1} from the field team"))
    return specs


def build_planning_brand(ctx: TenantContext, deps: Deps, today: dt.date, name: str = "Planner Co") -> PlanningFixture:
    """The fixture brand in the context's tenant: a ready brand version with the pillars, the cadence, the posts,
    the ideas and a blog property with three items."""
    brand_id = make_brand(ctx, deps, name)
    profile = default_profile(name).model_copy(update={
        "summary": f"{name} makes a planning and approval tool for marketing teams.",
        "pillars": [Pillar(name=pillar, share=share, description=text) for pillar, share, text in PILLARS],
        "offerings": [Offering(name="Planner", description="Calendar, backlog and approvals for social posts",
                               priority=1)],
        "goals": ["Win mid-size marketing teams that plan in spreadsheets"],
    })
    with tenant_session(ctx) as session:
        brand = session.get(models.Brand, brand_id)
        version = session.get(models.BrandVersion, brand.current_version_id)
        version.profile = profile.model_dump(mode="json")
        for channel, weekday, time, fmt in CADENCE:
            session.add(models.CadenceRule(brand_id=brand_id, channel=channel, weekday=weekday, time=time, format=fmt,
                                           active=True))
        specs = past_posts(today)
        post_rows = []
        for spec in specs:
            created = dt.datetime.combine(spec.day, dt.time(10, 0), tzinfo=dt.UTC)
            row = models.Post(brand_id=brand_id, title=spec.topic[:80], topic=spec.topic, format=spec.format,
                              requested_format=spec.format, channels=spec.channels, direction={},
                              status="approved", pillar=spec.pillar, revision=1, created_by=ctx.actor.sub,
                              created_at=created, updated_at=created)
            session.add(row)
            post_rows.append(row)
        idea_rows = []
        for text, priority, pinned, pillar, fmt in IDEAS:
            row = models.Idea(brand_id=brand_id, text=text, source="person", reason="", priority=priority,
                              pinned=pinned, status="new", pillar=pillar, format=fmt, created_by=ctx.actor.sub)
            session.add(row)
            idea_rows.append(row)
        prop = models.Property(brand_id=brand_id, kind="blog", name="Planner blog", url=f"https://{brand_id}.example/blog",
                               status="ready")
        session.add(prop)
        session.flush()
        item_rows = []
        for number, (title, text) in enumerate(ITEMS, start=1):
            url = f"https://{brand_id}.example/blog/{number}"
            row = models.PropertyItem(property_id=prop.id, brand_id=brand_id, url=url, title=title,
                                      published_at=dt.datetime.combine(today - dt.timedelta(days=3 * number),
                                                                       dt.time(8, 0), tzinfo=dt.UTC),
                                      origin="feed", text=text,
                                      content_hash=hashlib.sha256(f"{url}{text}".encode()).hexdigest())
            session.add(row)
            item_rows.append(row)
        session.flush()
        return PlanningFixture(brand_id=brand_id, today=today, idea_ids=[row.id for row in idea_rows],
                               pinned_ids=[row.id for row, spec in zip(idea_rows, IDEAS, strict=True) if spec[2]],
                               item_ids=[row.id for row in item_rows], post_ids=[row.id for row in post_rows],
                               posts=specs)


# --- the coverage the fixture implies, computed here without properties/coverage.py ------------------------------

def expected_coverage(fixture: PlanningFixture, as_of: dt.date) -> dict[tuple[str | None, str, str], dict[str, float]]:
    """(pillar, channel, format) -> {"count_30", "count_90", "target_30", "target_90"} by counting day by day."""
    cells: dict[tuple[str | None, str, str], dict[str, float]] = {}

    def cell(key: tuple[str | None, str, str]) -> dict[str, float]:
        return cells.setdefault(key, {"count_30": 0, "count_90": 0, "target_30": 0.0, "target_90": 0.0})

    for spec in fixture.posts:
        age = (as_of - spec.day).days
        for channel in spec.channels:
            for window in (30, 90):
                if 0 <= age < window:
                    cell((spec.pillar, channel, spec.format))[f"count_{window}"] += 1
    for channel, weekday, _time, fmt in CADENCE:
        rule_format = "image" if fmt == "auto" else fmt
        for window in (30, 90):
            days = sum(1 for back in range(window) if (as_of - dt.timedelta(days=back)).weekday() == weekday)
            for pillar, share, _ in PILLARS:
                cell((pillar, channel, rule_format))[f"target_{window}"] += days * share
    for values in cells.values():
        values["target_30"] = round(values["target_30"], 2)
        values["target_90"] = round(values["target_90"], 2)
    return {key: values for key, values in cells.items() if any(values.values())}
