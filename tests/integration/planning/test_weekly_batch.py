"""The weekly batch end to end over HTTP with the fake LLM: propose, read, curate, produce
(calendar-planning.md › Success criteria; agent.md › Weekly planning)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import select

from content0.agent.planning import rank
from content0.contracts.planning import CoverageCell, CoverageGap, CoverageMatrix
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.llm.client import LLMUnavailable
from content0.properties import coverage
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_planning import candidates_reply, ideas_shown, slot_keys
from tests.fixtures.planning.brand import PlanningFixture, build_planning_brand, expected_coverage
from tests.integration.planning.conftest import TODAY, WEEK, ClientAs, Production, curate, data, error, propose

ORIGIN_KINDS = {"idea", "property_item", "activity", "strategy", "knowledge"}


def _filled(batch: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in batch["items"] if item["candidate"] is not None]


def _slots(ctx: TenantContext, brand_id: str) -> dict[str, models.CalendarSlot]:
    with tenant_session(ctx) as session:
        return {row.id: row for row in session.scalars(select(models.CalendarSlot).where(
            models.CalendarSlot.brand_id == brand_id))}


def _accept_all(client: Any, batch: dict[str, Any]) -> None:
    for item in batch["items"]:
        if item["decision"] != "accepted" and item["candidate"] is not None:
            curate(client, batch, item, action="accept")


# --- the proposal ------------------------------------------------------------------------------------------------

def test_the_proposal_fills_every_open_slot_with_both_pinned_ideas_no_repeated_topic_and_named_origins(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    with tenant_session(alpha) as session:
        session.add(models.AppUser(sub="alpha-lead", role="admin", name="Lead"))
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)

    assert batch["week_start"] == WEEK.isoformat() and batch["week_end"] == "2027-03-28"
    assert batch["status"] == "proposed" and len(batch["items"]) == 9
    assert [item["channel"] for item in batch["items"]].count("linkedin") == 2
    assert all(item["candidate"] is not None and item["state"] == "curating" for item in batch["items"])
    assert all(item["decision"] == "pending" and item["topic"] == item["candidate"]["topic"] for item in batch["items"])
    origins = [item["candidate"]["origin"] for item in batch["items"]]
    assert set(planner.pinned_ids) <= {origin["id"] for origin in origins}
    for item in batch["items"]:
        for candidate in (item["candidate"], item["alternative"]):
            if candidate is None:
                continue
            origin = candidate["origin"]
            assert origin["kind"] in ORIGIN_KINDS and origin["title"].strip(), origin
            if origin["kind"] in ("idea", "property_item"):
                assert origin["id"] in (*planner.idea_ids, *planner.item_ids), origin
    pairs = [(item["candidate"]["pillar"], rank.topic_key(item["candidate"]["topic"])) for item in batch["items"]]
    assert len(set(pairs)) == len(pairs) == 9
    assert all(item["alternative"] is not None for item in batch["items"])
    assert all(item["alternative"]["topic"] != item["candidate"]["topic"] for item in batch["items"])

    summary = batch["summary"]
    assert (summary["open_slots"], summary["proposed"], summary["unfilled"], summary["pinned_ideas"]) == (9, 9, 0, 2)
    assert "Company activity was not connected." in summary["not_connected"]
    assert {"ideas", "property items", "strategy", "recent posts"} <= set(summary["sources_used"])
    assert batch["counts"]["curating"] == 9

    calls = fake.calls_for("candidates")
    assert [len(slot_keys(call)) for call in calls] == [4, 4, 1]           # 4 slots per call
    prompt = calls[0].user
    assert "Past post 1:" in prompt and "Field guide: planning a quarter" in prompt and "[pinned]" in prompt
    slots = _slots(alpha, planner.brand_id)
    assert {slots[item["slot_id"]].status for item in batch["items"]} == {"proposed"}
    assert {slots[item["slot_id"]].batch_id for item in batch["items"]} == {batch["id"]}
    with tenant_session(alpha) as session:
        note = session.scalar(select(models.Notification).where(models.Notification.kind == "batch_proposed"))
        assert note is not None and note.recipient_sub == "alpha-lead" and note.subject_id == batch["id"]

    listed = data(client.get("/api/weekly-batches", params={"brand_id": planner.brand_id}))
    assert listed["total"] == 1 and listed["items"][0]["id"] == batch["id"]


def test_the_matrix_the_proposal_was_ranked_with_is_the_coverage_and_its_gaps_reach_the_prompt(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM,
        monkeypatch: pytest.MonkeyPatch) -> None:
    matrix = CoverageMatrix(
        brand_id=planner.brand_id, as_of=TODAY, pillars=["Proof", "Product", "People"],
        cells=[CoverageCell(pillar="People", channel="x", format="image", count_30=1, count_90=2, target_30=6.0,
                            target_90=18.0)],
        gaps=[CoverageGap(pillar="People", channel="x", format="image", window=90, count=2, target=18.0, missing=16.0),
              CoverageGap(pillar="People", channel="x", format="image", window=30, count=1, target=6.0, missing=5.0)])
    asked: list[tuple[str, dt.date | None]] = []

    def fixed(ctx: TenantContext, brand_id: str, as_of: dt.date | None = None) -> CoverageMatrix:
        asked.append((brand_id, as_of))
        return matrix

    monkeypatch.setattr(coverage, "compute_coverage", fixed)
    batch = propose(client_as(alpha), planner.brand_id)
    assert asked == [(planner.brand_id, TODAY)]
    assert CoverageMatrix.model_validate(batch["coverage"]) == matrix
    assert "People on X as image: 2 of 18 planned in the last 90 days" in fake.calls_for("candidates")[0].user
    # the gap weighs in: on X slots, a People topic scores the gap weight above the same topic elsewhere
    people_on_x = [item["candidate"] for item in batch["items"]
                   if item["channel"] == "x" and item["candidate"]["pillar"] == "People"]
    floor = rank.GAP_WEIGHT * (16 / 18 + 5 / 6) / 2
    assert people_on_x and all(candidate["score"] >= floor for candidate in people_on_x)


def test_the_coverage_of_the_fixture_equals_the_counts_computed_independently(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture) -> None:
    batch = propose(client_as(alpha), planner.brand_id)
    matrix = CoverageMatrix.model_validate(batch["coverage"])
    assert matrix.as_of == TODAY and matrix.brand_id == planner.brand_id
    assert matrix.cells and matrix.pillars == ["Proof", "Product", "People"]
    found = {(cell.pillar, cell.channel, cell.format): {"count_30": cell.count_30, "count_90": cell.count_90,
                                                        "target_30": cell.target_30, "target_90": cell.target_90}
             for cell in matrix.cells}
    expected = expected_coverage(planner, TODAY)
    assert found == expected
    # gaps: every pillar cell below its target in a window, as computed from the fixture
    gaps = {(key, window): round(values[f"target_{window}"] - values[f"count_{window}"], 2)
            for key, values in expected.items() if key[0] is not None for window in (30, 90)
            if values[f"count_{window}"] < values[f"target_{window}"]}
    assert {((gap.pillar, gap.channel, gap.format), gap.window): gap.missing for gap in matrix.gaps} == gaps
    assert [gap.missing for gap in matrix.gaps] == sorted((gap.missing for gap in matrix.gaps), reverse=True)


# --- curation and production --------------------------------------------------------------------------------------

def test_swap_edit_and_direction_reach_the_produced_posts_and_skipped_slots_produce_nothing(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production) -> None:
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)
    first, second, third, fourth, *rest = batch["items"]

    swapped = curate(client, batch, first, action="alternative")
    assert swapped["choice"] == "alternative" and swapped["topic"] == first["alternative"]["topic"]
    edited = curate(client, batch, second, action="rewrite", topic="Our own words: why planning on Friday works")
    assert edited["choice"] == "custom" and edited["decision"] == "accepted"
    directed = curate(client, batch, third, action="direct",
                      direction={"angle": "Lead with the customer's number", "notes": "Keep it short"})
    assert directed["decision"] == "pending" and directed["direction"]["angle"] == "Lead with the customer's number"
    accepted = curate(client, batch, third, action="accept")
    assert accepted["choice"] == "candidate" and accepted["direction"]["notes"] == "Keep it short"
    skipped = curate(client, batch, fourth, action="skip")
    assert skipped["state"] == "skipped"
    for item in rest:
        curate(client, batch, item, action="accept")
    slots = _slots(alpha, planner.brand_id)
    assert slots[second["slot_id"]].status == "accepted"
    assert slots[second["slot_id"]].topic == "Our own words: why planning on Friday works"
    assert slots[fourth["slot_id"]].status == "skipped"

    produced = data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 202)
    assert len(produced["post_ids"]) == 8 and len(production.jobs) == 1          # one job for all accepted slots
    by_slot = {item["slot_id"]: item for item in data(client.get(f"/api/weekly-batches/{batch['id']}"))["items"]}
    assert production.request_for(by_slot[first["slot_id"]]["post_id"]).topic == first["alternative"]["topic"]
    assert production.request_for(by_slot[second["slot_id"]]["post_id"]).topic == edited["topic"]
    direction = production.request_for(by_slot[third["slot_id"]]["post_id"]).direction
    assert (direction.angle, direction.notes) == ("Lead with the customer's number", "Keep it short")
    assert by_slot[fourth["slot_id"]]["post_id"] is None and by_slot[fourth["slot_id"]]["state"] == "skipped"
    for request in production.requests:
        assert request.channels and len(request.channels) == 1

    shown = data(client.get(f"/api/weekly-batches/{batch['id']}"))
    assert shown["status"] == "produced" and shown["produce_job_id"] == produced["job_id"]
    assert shown["counts"]["produced"] == 8 and shown["counts"]["skipped"] == 1
    slots = _slots(alpha, planner.brand_id)
    with tenant_session(alpha) as session:
        for item in shown["items"]:
            if item["state"] != "produced":
                continue
            assert item["post_status"] == "draft"
            post = session.get(models.Post, item["post_id"])
            assert post.slot_id == item["slot_id"] and slots[item["slot_id"]].post_id == post.id
            assert slots[item["slot_id"]].status == "produced"
            if item["idea_id"]:
                assert post.idea_id == item["idea_id"]
                assert session.get(models.Idea, item["idea_id"]).status == "used"
    error(client.post(f"/api/weekly-batches/{batch['id']}/items/{first['id']}/curate", json={"action": "skip"}),
          409, "conflict")
    error(client.post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 409, "conflict")


def test_a_failed_post_shows_its_reason_on_the_slot_and_producing_again_retries_it(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production) -> None:
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)
    first, second = batch["items"][:2]
    curate(client, batch, first, action="rewrite", topic="FAIL this one: a topic the planner cannot plan")
    curate(client, batch, second, action="accept")
    production.fail = ["FAIL this one"]
    data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 202)

    shown = {item["id"]: item for item in data(client.get(f"/api/weekly-batches/{batch['id']}"))["items"]}
    failed = shown[first["id"]]
    assert failed["state"] == "failed" and failed["error"]["message"] == "The post could not be planned."
    assert failed["error"]["hint"] and shown[second["id"]]["state"] == "produced"
    slots = _slots(alpha, planner.brand_id)
    assert slots[first["slot_id"]].error["code"] == "plan_failed"
    calendar = data(client.get("/api/calendar/slots", params={"brand_id": planner.brand_id, "from": "2027-03-22",
                                                              "to": "2027-03-28"}))
    assert next(slot for slot in calendar["items"] if slot["id"] == first["slot_id"])["error"]["code"] == "plan_failed"

    old_post = failed["post_id"]
    curate(client, batch, first, action="rewrite", topic="A topic the planner can plan this time")
    production.fail = []
    again = data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={"item_ids": [first["id"]]}), 202)
    assert len(again["post_ids"]) == 1 and again["post_ids"][0] != old_post
    retried = next(item for item in data(client.get(f"/api/weekly-batches/{batch['id']}"))["items"]
                   if item["id"] == first["id"])
    assert retried["state"] == "produced" and retried.get("error") is None        # error is optional (api.md)
    assert retried["post_id"] == again["post_ids"][0]
    with tenant_session(alpha) as session:
        assert session.get(models.Post, old_post) is None
        slot = session.get(models.CalendarSlot, first["slot_id"])
        assert slot.post_id == again["post_ids"][0] and slot.error is None


def test_nothing_accepted_is_a_conflict_and_a_reset_returns_to_the_proposal(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production) -> None:
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)
    error(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 409, "conflict")
    item = batch["items"][0]
    curate(client, batch, item, action="rewrite", topic="Something else entirely", format="carousel")
    reset = curate(client, batch, item, action="reset")
    assert (reset["decision"], reset["choice"], reset["topic"]) == ("pending", None, item["candidate"]["topic"])
    assert _slots(alpha, planner.brand_id)[item["slot_id"]].status == "proposed"
    error(client.post(f"/api/weekly-batches/{batch['id']}/items/{item['id']}/curate",
                      json={"action": "rewrite"}), 422, "validation_error")
    blank = error(client.post(f"/api/weekly-batches/{batch['id']}/items/{item['id']}/curate",
                              json={"action": "rewrite", "topic": "   \n\t "}), 422, "validation_error")
    assert blank["message"] == "topic: the new topic is blank; write the topic in a few words."
    assert production.jobs == []


def test_a_used_idea_is_not_proposed_next_week_and_a_dismissed_idea_never(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production,
        fake: FakeLLM) -> None:
    client = client_as(alpha)
    with tenant_session(alpha) as session:
        dismissed = models.Idea(brand_id=planner.brand_id, text="A dismissed idea about pricing tiers", source="person",
                                reason="", priority="high", pinned=True, status="dismissed", created_by="x")
        session.add(dismissed)
        session.flush()
        dismissed_id = dismissed.id
    batch = propose(client, planner.brand_id)
    _accept_all(client, batch)
    data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 202)
    with tenant_session(alpha) as session:
        used = set(session.scalars(select(models.Idea.id).where(models.Idea.status == "used")))
    assert set(planner.pinned_ids) <= used and len(used) >= 2

    following = propose(client, planner.brand_id, WEEK + dt.timedelta(days=7))
    assert following["id"] != batch["id"] and len(following["items"]) == 9
    origins = {candidate["origin"]["id"] for item in following["items"]
               for candidate in (item["candidate"], item["alternative"]) if candidate}
    assert not origins & used and dismissed_id not in origins
    assert following["summary"]["pinned_ideas"] == 0
    shown = [line for call in fake.calls_for("candidates")[-3:] for _key, line in ideas_shown(call)]
    assert shown and not any("A dismissed idea about pricing tiers" in line for line in shown)
    for idea_id in used:
        assert not any(planner.idea_texts[idea_id] in line for line in shown), planner.idea_texts[idea_id]
    # a produced topic is listed as a recent post, so the model is told not to repeat it
    assert planner.idea_texts[planner.pinned_ids[0]] in fake.calls_for("candidates")[-1].user.split("POSTED IN")[1]


def test_proposing_again_reuses_the_week_and_slots_with_a_hand_set_topic_are_carried(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    client = client_as(alpha)
    first = propose(client, planner.brand_id)
    slot_id = first["items"][0]["slot_id"]
    curate(client, first, first["items"][1], action="accept")
    again = propose(client, planner.brand_id, WEEK)
    assert again["id"] == first["id"] and len(again["items"]) == 9
    assert all(item["decision"] == "pending" for item in again["items"])
    # a topic set by hand on the calendar is kept and not asked about
    data(client.patch(f"/api/calendar/slots/{slot_id}", json={"topic": "Our team offsite, told by the team"}))
    with tenant_session(alpha) as session:
        session.get(models.CalendarSlot, slot_id).batch_id = None
    calls = len(fake.calls_for("candidates"))
    third = propose(client, planner.brand_id, WEEK)
    hand = next(item for item in third["items"] if item["slot_id"] == slot_id)
    assert (hand["decision"], hand["choice"]) == ("accepted", "custom")
    assert hand["topic"] == "Our team offsite, told by the team"
    asked = [key for call in fake.calls_for("candidates")[calls:] for key in slot_keys(call)]
    assert len(asked) == 8
    assert third["summary"]["proposed"] == 9


# --- refusals --------------------------------------------------------------------------------------------------

def test_an_editor_cannot_propose_curate_or_produce_and_a_viewer_reads(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture,
        make_ctx: Any) -> None:
    batch = propose(client_as(alpha), planner.brand_id)
    item = batch["items"][0]
    editor = client_as(make_ctx("alpha", role="editor"))
    error(editor.post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 403, "forbidden")
    error(editor.post(f"/api/weekly-batches/{batch['id']}/items/{item['id']}/curate", json={"action": "accept"}),
          403, "forbidden")
    error(editor.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 403, "forbidden")
    viewer = client_as(make_ctx("alpha", role="viewer"))
    assert data(viewer.get(f"/api/weekly-batches/{batch['id']}"))["id"] == batch["id"]
    assert data(viewer.get(f"/api/weekly-batches/{batch['id']}"))["items"][0]["decision"] == "pending"


def test_a_week_that_does_not_start_on_monday_an_unready_brand_and_no_gateway_are_refused(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, wiring: Deps) -> None:
    client = client_as(alpha)
    error(client.post("/api/weekly-batches", json={"brand_id": planner.brand_id, "week_start": "2027-03-23"}),
          422, "validation_error")
    with tenant_session(alpha) as session:
        draft = models.Brand(name="Draft brand", status="draft")
        session.add(draft)
        session.flush()
        draft_id = draft.id
    error(client.post("/api/weekly-batches", json={"brand_id": draft_id}), 409, "brand_not_ready")
    error(client.post("/api/weekly-batches", json={"brand_id": "br_none"}), 404, "not_found")
    wiring.settings = wiring.settings.model_copy(update={"llm_base_url": None})
    error(client.post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 409, "llm_not_configured")


def test_batches_of_alpha_are_invisible_to_beta_and_beta_ideas_never_reach_alpha_prompts(
        alpha: TenantContext, beta: TenantContext, client_as: ClientAs, planner: PlanningFixture, wiring: Deps,
        fake: FakeLLM) -> None:
    theirs = build_planning_brand(beta, wiring, TODAY, name="Beta Planner")
    with tenant_session(beta) as session:
        session.add(models.Idea(brand_id=theirs.brand_id, text="BETA ONLY: our secret pricing launch", source="person",
                                reason="", priority="high", pinned=True, status="new", created_by="b"))
    batch = propose(client_as(alpha), planner.brand_id)
    other = client_as(beta)
    error(other.get(f"/api/weekly-batches/{batch['id']}"), 404, "not_found")
    error(other.get("/api/weekly-batches", params={"brand_id": planner.brand_id}), 404, "not_found")
    error(other.post(f"/api/weekly-batches/{batch['id']}/items/{batch['items'][0]['id']}/curate",
                     json={"action": "accept"}), 404, "not_found")
    error(other.post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 404, "not_found")
    assert "BETA ONLY" not in fake.all_text() and "Beta Planner" not in fake.all_text()
    mine = client_as(alpha)
    error(mine.post(f"/api/weekly-batches/{batch['id']}/items/{batch['items'][0]['id']}/curate",
                    json={"action": "idea", "idea_id": theirs.idea_ids[0]}), 404, "not_found")
    other = client_as(beta)                       # client_as switches the one app's context: beta again
    assert data(other.get("/api/weekly-batches", params={"brand_id": theirs.brand_id}))["total"] == 0
    error(other.get(f"/api/ideas/{planner.idea_ids[0]}"), 404, "not_found")


# --- the model misbehaving --------------------------------------------------------------------------------------

def test_one_bad_json_reply_is_repaired_and_the_week_is_still_filled(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    fake.bad_json_once = True
    batch = propose(client_as(alpha), planner.brand_id)
    assert len(_filled(batch)) == 9 and batch["summary"]["unfilled"] == 0
    assert sum(1 for call in fake.calls_for("candidates") if call.repair) == 1


def test_a_truncated_multi_slot_reply_is_split_and_every_slot_still_gets_a_candidate(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    fake.truncate_multi = True
    fake.multi_steps = {"candidates"}
    fake.count_items = lambda prompt: len(slot_keys(type("Call", (), {"user": prompt})()))  # type: ignore[arg-type]
    batch = propose(client_as(alpha), planner.brand_id)
    assert len(_filled(batch)) == 9
    sizes = [len(slot_keys(call)) for call in fake.calls_for("candidates")]
    assert sizes.count(1) == 9 and len(sizes) == 11                 # 2 cut-off calls of 4, then 9 alone


def test_a_call_that_fails_completely_leaves_its_slots_open_with_a_reason_and_the_rest_stands(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    working = candidates_reply()
    broken = {"S5", "S6", "S7", "S8"}

    def reply(call: Any) -> Any:
        if broken & set(slot_keys(call)):
            return LLMUnavailable("The language model is not reachable right now.")
        return working(call)

    fake.replies["candidates"] = reply
    started = data(client_as(alpha).post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 202)
    job = data(client_as(alpha).get(f"/api/jobs/{started['job_id']}"))
    assert job["status"] == "succeeded" and job["result"] == {"batch_id": started["batch_id"], "proposed": 5,
                                                               "unfilled": 4}
    batch = data(client_as(alpha).get(f"/api/weekly-batches/{started['batch_id']}"))
    open_items = [item for item in batch["items"] if item["candidate"] is None]
    assert len(open_items) == 4 and all(item["state"] == "open" for item in open_items)
    assert all(item["note"].startswith("No candidate: the model did not answer") for item in open_items)
    assert set(planner.pinned_ids) <= {item["candidate"]["origin"]["id"] for item in _filled(batch)}
    slots = _slots(alpha, planner.brand_id)
    assert {slots[item["slot_id"]].status for item in open_items} == {"open"}
    assert batch["summary"]["unfilled"] == 4
    assert "4 slots could not be filled and stay open." in batch["summary"]["notes"]
    error(client_as(alpha).post(f"/api/weekly-batches/{batch['id']}/items/{open_items[0]['id']}/curate",
                                json={"action": "accept"}), 409, "conflict")
    picked = curate(client_as(alpha), batch, open_items[0], action="idea", idea_id=planner.idea_ids[11])
    assert picked["choice"] == "idea" and picked["decision"] == "accepted" and picked["idea_id"] == planner.idea_ids[11]


def test_a_rejected_key_fails_the_run_and_the_batch(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, fake: FakeLLM) -> None:
    from content0.llm.client import LLMAuthError

    fake.replies["candidates"] = LLMAuthError()
    started = data(client_as(alpha).post("/api/weekly-batches", json={"brand_id": planner.brand_id}), 202)
    job = data(client_as(alpha).get(f"/api/jobs/{started['job_id']}"))
    assert job["status"] == "failed" and job["error"]["code"] == "llm_auth"
    # a rejected key is never asked again slot by slot: one call per group of 4 slots, no split
    assert [len(slot_keys(call)) for call in fake.calls_for("candidates")] == [4, 4, 1]
    assert data(client_as(alpha).get(f"/api/weekly-batches/{started['batch_id']}"))["status"] == "failed"
