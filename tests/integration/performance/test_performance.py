"""Phase 4 performance: typed numbers, CSV import with line errors, totals and insights computed independently
over 40+ publications, what-works notes with evidence, the planning weight, and the MetricsSource stand-in."""

from __future__ import annotations

import datetime as dt
import random

from sqlalchemy import select

from content0.agent.planning import rank
from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.jobs.schedule import tick_tenant
from content0.performance import service as performance
from tests.fakes.fake_publisher import FakePerformanceSource
from tests.unit.posts.helpers import make_brand, seed_post


def _publish(api, post_id: str, channel: str, url: str) -> None:
    response = api.post(f"/api/posts/{post_id}/publications/{channel}/published", json={"url": url})
    assert response.status_code == 200, response.text


def test_typed_numbers_appear_with_their_origin_and_need_a_published_channel(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)

    refused = api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "impressions": 10})
    assert refused.status_code == 409
    _publish(api, seeded.id, "x", "https://x.com/example/status/1")
    assert api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x"}).status_code == 422
    assert api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "reactions": -1}).status_code == 422
    first = api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "impressions": 500, "reactions": 20})
    assert first.status_code == 200, first.text
    second = api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "impressions": 800, "saves": 3})

    (channel,) = second.json()["data"]["channels"]
    assert channel["channel"] == "x" and channel["url"] == "https://x.com/example/status/1"
    assert len(channel["history"]) == 2 and channel["latest"]["origin"] == "typed"
    latest = channel["latest"]
    assert (latest["impressions"], latest["saves"], latest["reactions"]) == (800, 3, None)   # empty stays empty


def test_a_csv_import_reports_bad_lines_by_number_and_imports_the_rest(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    one = seed_post(alpha, wiring, brand_id, status="approved", channels=("linkedin",))
    two = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    _publish(api, one.id, "linkedin", "https://www.linkedin.com/feed/update/1")
    _publish(api, two.id, "x", "https://x.com/e/status/2")
    text = ("Link,Impressions,Likes,Comments,Date\n"
            "https://www.linkedin.com/feed/update/1/,1200,30,4,2026-12-20\n"
            "https://unknown.example/post,10,1,0,\n"
            "https://x.com/e/status/2,lots,1,0,\n"
            ",,,,\n"
            f"{two.id},,,,\n")
    result = api.post("/api/performance/import", json={"text": text}).json()["data"]
    assert result["imported"] == 1
    errors = {error["line"]: error["message"] for error in result["errors"]}
    assert sorted(errors) == [3, 4, 6]
    assert errors[3].startswith("No published post has this link")
    assert errors[4] == "impressions must be a whole number, not 'lots'."
    with_ids = api.post("/api/performance/import", json={
        "text": f"post_id,channel,impressions,shares\n{two.id},x,900,7\n"}).json()["data"]
    assert with_ids == {"imported": 1, "errors": []}
    metrics = api.get(f"/api/posts/{one.id}/metrics").json()["data"]["channels"][0]["latest"]
    assert (metrics["origin"], metrics["impressions"], metrics["reactions"]) == ("csv", 1200, 30)
    assert api.post("/api/performance/import", json={"text": "a,b\n1,2\n"}).status_code == 422


def _world(alpha, wiring, api) -> list[dict]:
    """44 published channel posts across three pillars, three formats and two channels, numbers typed or CSV."""
    rng = random.Random(7)
    brand_id = make_brand(alpha, wiring)
    rows: list[dict] = []
    csv_lines = ["url,impressions,reactions,comments,shares,saves,clicks"]
    for index in range(22):
        kind = ("image", "carousel", "video")[index % 3]
        pillar = ("Proof", "Product", "People")[index % 3 if index % 2 else (index + 1) % 3]
        seeded = seed_post(alpha, wiring, brand_id, kind=kind, status="approved", channels=("linkedin", "x"),
                           title=f"Post {index}")
        with tenant_session(alpha) as session:
            session.get(models.Post, seeded.id).pillar = pillar
        for channel in ("linkedin", "x"):
            url = f"https://{channel}.example/p/{index}"
            _publish(api, seeded.id, channel, url)
            numbers = {"impressions": rng.randint(200, 5000), "reactions": rng.randint(0, 200),
                       "comments": rng.randint(0, 40), "shares": rng.randint(0, 30), "saves": rng.randint(0, 20),
                       "clicks": rng.randint(0, 60)}
            if kind == "carousel":
                numbers["reactions"] += 400                     # carousels clearly do better
            if index % 2:
                response = api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": channel, **numbers})
                assert response.status_code == 200
            else:
                csv_lines.append(",".join([url] + [str(numbers[name]) for name in
                                                   ("impressions", "reactions", "comments", "shares", "saves",
                                                    "clicks")]))
            rows.append({"post_id": seeded.id, "channel": channel, "format": kind, "pillar": pillar, **numbers})
    result = api.post("/api/performance/import", json={"text": "\n".join(csv_lines)}).json()["data"]
    assert result == {"imported": 22, "errors": []}
    return rows


def test_totals_per_channel_and_pillar_equal_the_sums_computed_here(alpha, wiring, jobs, client_as):
    api = client_as(alpha)
    rows = _world(alpha, wiring, api)
    assert len(rows) >= 40

    summary = api.get("/api/performance").json()["data"]

    assert (summary["published"], summary["with_numbers"]) == (44, 44)
    for total in summary["totals"]:
        mine = [row for row in rows if row["channel"] == total["channel"]]
        engagements = sum(row["reactions"] + row["comments"] + row["shares"] + row["saves"] for row in mine)
        impressions = sum(row["impressions"] for row in mine)
        assert (total["posts"], total["impressions"], total["engagements"]) == (len(mine), impressions, engagements)
        assert total["clicks"] == sum(row["clicks"] for row in mine)
        assert abs(total["engagement_rate"] - engagements / impressions) < 1e-9
    found, _ = performance.points(alpha, None, None)
    for pillar in ("Proof", "Product", "People"):
        expected = sum(row["impressions"] for row in rows if row["pillar"] == pillar)
        assert sum(point.impressions for point in found if point.pillar == pillar) == expected
    assert sum(week["posts"] for week in summary["weeks"]) == 44
    formats = [item for item in summary["insights"] if item["dimension"] == "format"]
    assert formats and formats[0]["text"].startswith("Carousels get ")
    assert "carousels vs" in formats[0]["evidence"]
    best = summary["top_posts"][0]
    assert best["format"] == "carousel" or best["engagement_rate"] >= summary["top_posts"][1]["engagement_rate"]


def test_what_works_becomes_learned_notes_with_evidence_and_a_planning_weight(alpha, wiring, jobs, client_as):
    api = client_as(alpha)
    rows = _world(alpha, wiring, api)
    brand_id = None
    with tenant_session(alpha) as session:
        brand_id = session.get(models.Post, rows[0]["post_id"]).brand_id
        notes = session.scalars(select(models.BrandMemory).where(models.BrandMemory.kind == "what_works")).all()
        texts = [note.text for note in notes]
        evidence = [note.evidence for note in notes]
    assert any(text.startswith("Carousels get ") for text in texts)
    assert all(item["post_ids"] and "vs" in item["summary"] for item in evidence)
    listed = api.get(f"/api/brands/{brand_id}/memory").json()["data"]
    assert any(note["kind"] == "what_works" for note in (listed["items"] if isinstance(listed, dict) else listed))

    weights = performance.planning_weights(alpha, brand_id)
    assert weights["format"]["carousel"] > 0 > weights["format"]["image"]
    slot = rank.SlotInfo(key="S1", slot_id="sl_1", channel="linkedin", format="auto")

    def candidate(fmt: str) -> rank.Candidate:
        return rank.Candidate(topic=f"A {fmt} topic", pillar=None, why_now="", format=fmt, slot_key="S1",
                              origin=rank.CandidateOrigin(kind="strategy", id=None, title="Strategy"))
    plain = rank.score(candidate("carousel"), slot, gaps={}, recent=[])
    assert rank.score(candidate("carousel"), slot, gaps={}, recent=[], performed=weights) > plain
    assert rank.score(candidate("image"), slot, gaps={}, recent=[], performed=weights) < \
        rank.score(candidate("image"), slot, gaps={}, recent=[])


def test_with_no_numbers_the_summary_is_empty_not_made_up(alpha, wiring, jobs, client_as):
    summary = client_as(alpha).get("/api/performance").json()["data"]
    assert summary["totals"] == [] and summary["insights"] == [] and summary["top_posts"] == []
    assert summary["source"]["state"] == "not_connected"
    assert client_as(alpha).post("/api/performance/refresh").status_code == 409


def test_a_connected_metrics_source_is_read_daily_with_origin_source(alpha, wiring, jobs, client_as):
    source = FakePerformanceSource(numbers={"impressions": 1000, "reactions": 40})
    wiring.providers.performance = source
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    _publish(api, seeded.id, "x", "https://x.com/e/status/9")

    now = utc_now()
    assert tick_tenant(alpha.tenant, now).metrics == 1
    assert tick_tenant(alpha.tenant, now + dt.timedelta(hours=1)).metrics == 0     # once a day
    assert len(source.asked) == 1 and source.asked[0][0].url == "https://x.com/e/status/9"
    latest = api.get(f"/api/posts/{seeded.id}/metrics").json()["data"]["channels"][0]["latest"]
    assert (latest["origin"], latest["impressions"], latest["reactions"]) == ("source", 1000, 40)
    source.connected = False
    assert tick_tenant(alpha.tenant, now + dt.timedelta(days=2)).metrics == 0
    assert len(source.asked) == 1


def test_numbers_of_another_tenant_are_invisible(alpha, beta, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x",))
    api = client_as(alpha)
    _publish(api, seeded.id, "x", "https://x.com/e/status/5")
    api.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "impressions": 5})

    other = client_as(beta)
    assert other.get(f"/api/posts/{seeded.id}/metrics").status_code == 404
    assert other.post(f"/api/posts/{seeded.id}/metrics", json={"channel": "x", "impressions": 1}).status_code == 404
    assert other.get("/api/performance").json()["data"]["published"] == 0
    assert other.get(f"/api/performance?brand_id={brand_id}").status_code == 404
    imported = other.post("/api/performance/import", json={"text": "url,impressions\nhttps://x.com/e/status/5,9\n"})
    assert imported.json()["data"]["imported"] == 0
