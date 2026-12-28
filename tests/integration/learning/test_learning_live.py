"""The real LLM learns a note from edit pairs through the normal path: approved posts with their revisions, the
"learn now" route, the ``learn_notes`` job, the notes list.

Run with ``uv run pytest -q -m live tests/integration/learning``. Fails (does not skip) when ``CONTENT0_LLM_*``
are missing. One model call.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from content0.clock import utc_now
from content0.config import Settings
from content0.tenancy.context import Actor, TenantContext
from tests.unit.learning import helpers

pytestmark = [pytest.mark.live, pytest.mark.timeout(600)]

DRAFTS = [
    ("Most teams think meetings are work. They are not, and here is the proof from our survey of 400 leads. 🚀🚀\n"
     "We asked them what slowed them down. The answer surprised us. Read the full story and book a demo today! "
     "#Focus #Meetings #Productivity #DeepWork",
     "42% of teams ship faster once the status call is gone.\nWhat would you cut first?"),
    ("Imagine a week with no status meetings. Our customers did it, and the results are incredible! 🎉🎉\n"
     "They shipped more, stressed less and loved it. Click the link to learn how and book a demo now! "
     "#Calm #Shipping #Teams #Growth",
     "One customer dropped the weekly status call.\nThey shipped 3 releases in a month. Would yours?"),
    ("Big news!!! Our new planning view is here and it will change everything about how you work. 🔥🔥\n"
     "Plan, ship, celebrate. Book a demo today and see why everyone is talking about it! "
     "#Launch #Planning #Productivity #Teams",
     "The planning view is live.\nOne screen for the week. What would you plan first?"),
    ("Are you tired of endless meetings? So were we! That is why we built something amazing for you. 💡💡\n"
     "Join thousands of happy teams and transform your week. Book a demo right now! "
     "#Meetings #Focus #Calm #Work",
     "We built content0 after a year of too many meetings.\nWhich meeting would you drop?"),
]


def test_the_real_model_learns_a_note_with_counted_evidence(client: TestClient, settings: Settings) -> None:
    assert settings.llm_configured, "CONTENT0_LLM_* are missing in .env"
    ctx = TenantContext(tenant="local", actor=Actor(sub="dev", email="dev@example.test", name="Dev"), role="admin",
                        source="web")
    brand_id = helpers.brand(ctx, "Calm Co")
    start = utc_now() - dt.timedelta(days=2)
    refine = ["Shorter, no emoji, end with a question instead of a demo pitch"]
    ids = [helpers.post(ctx, brand_id, agent={"linkedin": agent}, approved={"linkedin": approved},
                        approved_at=start + dt.timedelta(hours=index), title=f"Post {index}",
                        refines=refine if index == 0 else None)
           for index, (agent, approved) in enumerate(DRAFTS)]

    started = client.post(f"/api/brands/{brand_id}/memory/learn")
    assert started.status_code == 202, started.text
    job = client.get(f"/api/jobs/{started.json()['data']['job_id']}").json()["data"]
    assert job["status"] == "succeeded", job.get("error")
    assert job["result"]["pairs"] == 4 and job["result"]["note_ids"], job
    assert job["usage"]["llm_calls"] >= 1

    items = client.get(f"/api/brands/{brand_id}/memory").json()["data"]["items"]
    assert items and all(item["enabled"] and item["origin"] == "learned" for item in items)
    for item in items:
        evidence = item["evidence"]
        assert 2 <= evidence["count"] <= 4 and evidence["total"] == 4
        assert evidence["summary"] == f"{evidence['count']} of 4 posts"
        assert set(evidence["post_ids"]) <= set(ids)
        assert 3 <= len(item["text"]) <= 200 and " of 4 " not in item["text"]
