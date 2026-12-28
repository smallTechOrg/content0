"""The weekly proposal with the real LLM on the planning fixture brand (40 past posts, 12 ideas with 2 pinned,
3 property items, two LinkedIn and seven X slots a week): calendar-planning.md › Success criteria.

Run with ``uv run pytest -q -m live tests/live/test_planning_live.py``. Fails (does not skip) when
``CONTENT0_LLM_*`` are missing. Nothing is produced: the proposal and its curation are what is checked.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.agent.planning import rank
from content0.calendar.common import current_time
from content0.config import Settings
from content0.contracts.planning import CoverageMatrix
from content0.deps import get_deps
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_today
from tests.fixtures.planning.brand import build_planning_brand, expected_coverage

pytestmark = [pytest.mark.live, pytest.mark.timeout(900)]


def _data(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_the_real_model_proposes_a_full_week_with_both_pinned_ideas_and_no_repeated_topic(
        settings: Settings, alpha: TenantContext, client_as: Any) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    today = local_today(alpha, current_time())
    fixture = build_planning_brand(alpha, get_deps(), today)
    client: TestClient = client_as(alpha)

    started = _data(client.post("/api/weekly-batches", json={"brand_id": fixture.brand_id}), 202)
    job = _data(client.get(f"/api/jobs/{started['job_id']}"))
    assert job["status"] == "succeeded", job.get("error")
    assert 3 <= job["usage"]["llm_calls"] <= 12, job["usage"]          # 3 calls of 4, 4 and 1 slots (+ repairs)
    batch = _data(client.get(f"/api/weekly-batches/{started['batch_id']}"))

    # no slot left open
    items = batch["items"]
    assert len(items) == 9 and [item["channel"] for item in items].count("linkedin") == 2
    assert all(item["candidate"] is not None for item in items), [item.get("note") for item in items]
    assert batch["summary"]["unfilled"] == 0 and batch["summary"]["proposed"] == 9

    # both pinned ideas, and every topic names a real origin
    chosen = [item["candidate"] for item in items]
    assert set(fixture.pinned_ids) <= {candidate["origin"]["id"] for candidate in chosen}
    assert batch["summary"]["pinned_ideas"] == 2
    for candidate in chosen + [item["alternative"] for item in items if item["alternative"]]:
        origin = candidate["origin"]
        assert origin["title"].strip() and candidate["topic"].strip() and candidate["why_now"].strip(), candidate
        if origin["kind"] == "idea":
            assert origin["id"] in fixture.idea_ids, origin
        elif origin["kind"] == "property_item":
            assert origin["id"] in fixture.item_ids, origin
        assert candidate["pillar"] in (None, "Proof", "Product", "People"), candidate
    assert "Company activity was not connected." in batch["summary"]["not_connected"]

    # accept every slot: no two accepted topics share a pillar-and-topic pair (nor one topic in other words)
    for item in items:
        accepted = _data(client.post(f"/api/weekly-batches/{batch['id']}/items/{item['id']}/curate",
                                     json={"action": "accept"}))
        assert accepted["decision"] == "accepted" and accepted["topic"] == item["candidate"]["topic"]
    shown = _data(client.get(f"/api/weekly-batches/{batch['id']}"))["items"]
    pairs = [(item["pillar"], rank.topic_key(item["topic"])) for item in shown if item["decision"] == "accepted"]
    assert len(pairs) == 9 and len(set(pairs)) == 9, pairs
    topics = [item["topic"] for item in shown]
    assert not [(a, b) for index, a in enumerate(topics) for b in topics[index + 1:] if rank.same_topic(a, b)]

    # the coverage matrix equals the counts computed here from the fixture
    matrix = CoverageMatrix.model_validate(batch["coverage"])
    assert matrix.as_of == today and matrix.cells
    found = {(cell.pillar, cell.channel, cell.format): {"count_30": cell.count_30, "count_90": cell.count_90,
                                                        "target_30": cell.target_30, "target_90": cell.target_90}
             for cell in matrix.cells}
    assert found == expected_coverage(fixture, today)
