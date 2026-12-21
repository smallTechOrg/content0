"""Where proposed topics come from beyond the backlog (company activity, a provider that fails) and the weekly run
of the tick (agent.md › Weekly planning; architecture.md › The weekly run, A66)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select

from content0.contracts.api import ConnState
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.jobs import schedule
from content0.providers.base import ActivityItem
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_planning import candidates_reply
from tests.fixtures.planning.brand import PlanningFixture
from tests.integration.planning.conftest import NOW, WEEK, ClientAs, propose


class Activity:
    """A connected ``ActivityProvider`` with two recent items."""

    def __init__(self, *, broken: bool = False) -> None:
        self.broken = broken
        self.asked: list[tuple[dt.datetime, int]] = []

    def state(self, ctx: TenantContext) -> ConnState:
        return ConnState(state="connected", reason="")

    async def recent(self, ctx: TenantContext, since: dt.datetime, limit: int) -> list[ActivityItem]:
        self.asked.append((since, limit))
        if self.broken:
            raise RuntimeError("the activity service is down")
        return [ActivityItem(id="act-sales-1", agent="sales", title="Sales closed the Contoso pilot",
                             text="Contoso signed a 3-month pilot for 40 seats.", occurred_at=NOW),
                ActivityItem(id="act-hr-2", agent="people", title="Two designers joined the studio",
                             text="The studio team grew to six designers.", occurred_at=NOW)]


def test_connected_company_activity_reaches_the_prompt_and_a_topic_names_it_as_its_origin(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, wiring: Deps, fake: FakeLLM) -> None:
    provider = Activity()
    wiring.providers.activity = provider  # type: ignore[assignment]
    working = candidates_reply()

    def reply(call: Any) -> Any:
        answer = working(call)
        for entry in answer["slots"]:
            if entry["slot"] == "S3":       # S3 proposes the company news instead of its second candidate
                entry["candidates"][1] = {"topic": "What the Contoso pilot tells us about teams of forty",
                                          "pillar": "Proof", "why_now": "The pilot was signed this week.",
                                          "source": {"kind": "activity", "ref": "A1", "title": "Contoso pilot"},
                                          "format": "image"}
            if entry["slot"] == "S4":       # an activity id the model was never shown is dropped
                entry["candidates"].append({"topic": "An invented company event that never happened",
                                            "pillar": "Proof", "why_now": "-",
                                            "source": {"kind": "activity", "ref": "A9", "title": "?"},
                                            "format": "image"})
        return answer

    fake.replies["candidates"] = reply
    batch = propose(client_as(alpha), planner.brand_id)

    prompt = fake.calls_for("candidates")[0].user
    assert "- A1 Sales closed the Contoso pilot: Contoso signed a 3-month pilot for 40 seats." in prompt
    assert provider.asked and provider.asked[0][0] < NOW
    summary = batch["summary"]
    assert summary["not_connected"] == [] and "company activity" in summary["sources_used"]
    shown = [candidate for item in batch["items"] for candidate in (item["candidate"], item["alternative"])
             if candidate]
    activity = [candidate["origin"] for candidate in shown if candidate["origin"]["kind"] == "activity"]
    assert activity == [{"kind": "activity", "id": "act-sales-1", "title": "Sales closed the Contoso pilot"}]
    assert not any("invented company event" in candidate["topic"] for candidate in shown)
    assert summary["unfilled"] == 0


def test_an_activity_provider_that_fails_is_named_and_the_proposal_still_stands(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, wiring: Deps, fake: FakeLLM) -> None:
    wiring.providers.activity = Activity(broken=True)  # type: ignore[assignment]
    batch = propose(client_as(alpha), planner.brand_id)
    assert batch["status"] == "proposed" and batch["summary"]["unfilled"] == 0
    assert batch["summary"]["not_connected"] == ["Company activity could not be read."]
    assert "the activity service is down" not in fake.all_text()


def test_the_weekly_tick_proposes_the_coming_week_once_after_the_weekly_time(
        alpha: TenantContext, planner: PlanningFixture, fake: FakeLLM) -> None:
    wednesday = NOW                                         # before Friday 09:00 (A49): nothing is due
    assert schedule.tick_tenant("alpha", wednesday).weekly_batches == []
    friday = NOW + dt.timedelta(days=2)                      # Friday 12:00 UTC
    first = schedule.tick_tenant("alpha", friday)
    assert len(first.weekly_batches) == 1 and first.errors == 0
    with tenant_session(alpha) as session:
        batch = session.scalar(select(models.WeeklyBatch).where(models.WeeklyBatch.brand_id == planner.brand_id))
        assert batch is not None and batch.week_start == WEEK and batch.status == "proposed"
        assert batch.created_by == "system" and batch.job_id == first.weekly_batches[0]
        assert len(batch.items) == 9
    assert schedule.tick_tenant("alpha", friday + dt.timedelta(minutes=5)).weekly_batches == []   # once a week
