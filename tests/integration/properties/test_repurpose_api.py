"""Repurposing by API: candidates with verbatim passages, the format heuristic, picking into an idea or a post,
and what happens when the model misbehaves (bad JSON once, a truncated batch, an outage)."""

from __future__ import annotations

import datetime as dt
import re

import pytest

from content0.db import models
from content0.db.session import tenant_session
from content0.errors import Conflict
from content0.llm.client import LLMUnavailable
from content0.properties import repurpose, service
from content0.properties.context import item_facts
from tests.fakes.replies_properties import FIVE_STEPS, article_text, atomise_reply, window_ids
from tests.integration.properties.conftest import Desk
from tests.unit.posts.helpers import record_jobs

NUMBER = re.compile(r"\d(?:[\d,.]*\d)?")


def _article_item(desk: Desk, text: str | None = None) -> tuple[str, str]:
    """A blog property with the fixture article as its one item (read from a page given by hand)."""
    body = text if text is not None else article_text()
    paragraphs = "".join(f"<p>{part}</p>" for part in body.split("\n\n"))
    desk.web.html("https://northwind.example/blog/release-cycle",
                  f"<html><head><title>Release cycle</title></head><body><article>{paragraphs}</article></body></html>")
    desk.web.html("https://northwind.example/blog", "<html><body>Blog</body></html>")
    with tenant_session(desk.ctx) as session:
        prop = models.Property(brand_id=desk.brand_id, kind="blog", url="https://northwind.example/blog",
                               name="Blog", status="ready")
        session.add(prop)
        session.flush()
        property_id = prop.id
    job = desk.call("POST", f"/api/properties/{property_id}/links",
                    json={"urls": ["https://northwind.example/blog/release-cycle"]}, expect=202)["data"]["job_id"]
    assert desk.job(job)["status"] == "succeeded"
    item_id = desk.items(property_id)["items"][0]["id"]
    return property_id, item_id


def _repurpose(desk: Desk, property_id: str, item_id: str, **body: object) -> dict:
    job_id = desk.call("POST", f"/api/properties/{property_id}/items/{item_id}/repurpose", json=body,
                       expect=202)["data"]["job_id"]
    return desk.job(job_id)


def _candidates(desk: Desk, property_id: str, item_id: str, **params: object) -> list[dict]:
    return desk.call("GET", f"/api/properties/{property_id}/items/{item_id}/candidates", params=params)["data"]["items"]


def test_a_2000_word_article_yields_at_least_three_candidates_each_quoting_the_article_verbatim(desk: Desk) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    detail = desk.call("GET", f"/api/properties/{property_id}/items/{item_id}")["data"]
    text = detail["text"]
    assert len(text.split()) >= 2000

    job = _repurpose(desk, property_id, item_id, notes="Keep it practical")
    assert job["status"] == "succeeded", job
    assert job["subject"] == {"type": "property_item", "id": item_id}
    assert [step["key"] for step in job["steps"]] == ["read", "atomise", "verify"]
    assert "1 without a verbatim passage, 1 with a number not in the item" in job["steps"][2]["detail"]
    candidates = _candidates(desk, property_id, item_id)
    assert job["result"] == {"item_id": item_id, "candidate_ids": [c["id"] for c in candidates]}
    assert len(candidates) >= 3
    for candidate in candidates:
        assert candidate["passage"] in text, candidate["passage"]
        assert candidate["status"] == "new" and candidate["idea_id"] is None and candidate["post_id"] is None
    assert all("ten times faster" not in c["point"] for c in candidates)       # its passage was invented
    assert all("99" not in " ".join([c["point"], *c["slide_points"]]) for c in candidates)

    calls = desk.llm.calls_for("atomise")
    assert len(calls) == 1 and window_ids(calls[0]) == ["w1"] and "Keep it practical" in calls[0].user

    carousel = next(c for c in candidates if c["format"] == "carousel")
    assert carousel["slide_points"] == FIVE_STEPS
    article_numbers = repurpose.numbers_in(text)
    for candidate in candidates:
        found = repurpose.numbers_in(" ".join([candidate["point"], *candidate["slide_points"]]))
        assert found <= article_numbers, (candidate["point"], found - article_numbers)
    assert {c["format"] for c in candidates} == {"image", "carousel"}                # video only on request
    listed = desk.items(property_id)["items"][0]
    assert listed["candidate_count"] == len(candidates)


def test_picking_the_five_step_carousel_makes_a_post_from_the_item_and_the_item_shows_it(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    assert _repurpose(desk, property_id, item_id)["status"] == "succeeded"
    carousel = next(c for c in _candidates(desk, property_id, item_id) if c["format"] == "carousel")
    jobs = record_jobs(monkeypatch)                             # produce_post is submitted, not run

    base = f"/api/properties/{property_id}/items/{item_id}/candidates/{carousel['id']}"
    refused = desk.call("POST", f"{base}/pick", json={"to": "post"}, expect=422)
    assert refused["error"]["code"] == "validation_error"
    picked = desk.call("POST", f"{base}/pick", json={"to": "post", "channels": ["linkedin"]})["data"]
    assert picked["candidate"]["status"] == "picked" and picked["post_id"] and picked["job_id"]
    assert picked["candidate"]["post_id"] == picked["post_id"]
    assert jobs.of("produce_post") == [{"post_ids": [picked["post_id"]]}]
    with tenant_session(desk.ctx) as session:
        post = session.get(models.Post, picked["post_id"])
        assert post.property_item_id == item_id and post.format == "carousel" and post.status == "draft"
        assert post.direction["slide_count"] == 5
        assert all(step in post.direction["notes"] for step in FIVE_STEPS)
        on_the_post = " ".join([post.topic, post.direction["notes"]])
    article = desk.call("GET", f"/api/properties/{property_id}/items/{item_id}")["data"]
    assert set(NUMBER.findall(on_the_post)) <= set(NUMBER.findall(article["text"]))
    assert article["post_ids"] == [picked["post_id"]]                 # the item shows the post made from it
    facts = item_facts(desk.ctx, item_id)
    assert facts and all(fact.item_id == item_id for fact in facts) and facts[0].text in article["text"]

    again = desk.call("POST", f"{base}/pick", json={"to": "idea"}, expect=409)
    assert again["error"]["code"] == "conflict"
    desk.call("POST", f"{base}/dismiss", expect=409)


def test_picking_into_an_idea_and_dismissing(desk: Desk) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    first, second = _candidates(desk, property_id, item_id)[:2]
    base = f"/api/properties/{property_id}/items/{item_id}/candidates"
    picked = desk.call("POST", f"{base}/{first['id']}/pick", json={"to": "idea"})["data"]
    assert picked["idea_id"] and picked.get("post_id") is None and picked["candidate"]["idea_id"] == picked["idea_id"]
    with tenant_session(desk.ctx) as session:
        idea = session.get(models.Idea, picked["idea_id"])
        assert (idea.source, idea.source_ref, idea.status, idea.text) == ("property", item_id, "new", first["point"])
        assert idea.format == first["format"] and idea.link == "https://northwind.example/blog/release-cycle"
    dismissed = desk.call("POST", f"{base}/{second['id']}/dismiss")["data"]
    assert dismissed["status"] == "dismissed"
    assert [c["id"] for c in _candidates(desk, property_id, item_id, status="dismissed")] == [second["id"]]
    assert [c["id"] for c in _candidates(desk, property_id, item_id, status="picked")] == [first["id"]]


def test_bad_json_once_is_repaired_and_the_run_succeeds(desk: Desk) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    desk.llm.bad_json_once = True
    job = _repurpose(desk, property_id, item_id)
    assert job["status"] == "succeeded" and len(job["result"]["candidate_ids"]) >= 3
    calls = desk.llm.calls_for("atomise")
    assert len(calls) == 2 and calls[1].repair


def test_a_long_item_is_read_in_windows_three_per_call_and_a_truncated_batch_is_split(desk: Desk) -> None:
    article = article_text()
    long_text = "\n\n".join(f"Part {n}. {article}" for n in range(1, 9))     # about 100,000 characters
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk, long_text)
    text = desk.call("GET", f"/api/properties/{property_id}/items/{item_id}")["data"]["text"]
    windows = repurpose.windows_of(text)
    assert len(windows) >= 4 and all(len(window.text) <= repurpose.WINDOW_CHARS for window in windows)

    job = _repurpose(desk, property_id, item_id)
    calls = desk.llm.calls_for("atomise")
    assert job["status"] == "succeeded"
    assert [len(window_ids(call)) for call in calls] == [3] * (len(windows) // 3) + (
        [len(windows) % 3] if len(windows) % 3 else [])

    desk.llm.calls.clear()
    desk.llm.truncate_multi = True
    desk.llm.multi_steps = {"atomise"}
    desk.llm.count_items = lambda prompt: len(re.findall(r"^### WINDOW ", prompt, re.M))
    job = _repurpose(desk, property_id, item_id)
    assert job["status"] == "succeeded", job
    sizes = [len(window_ids(call)) for call in desk.llm.calls_for("atomise")]
    batches = [len(windows[start:start + 3]) for start in range(0, len(windows), 3)]
    assert sizes.count(1) == len(windows) + batches.count(1)                   # every window alone, once
    assert sorted(size for size in sizes if size > 1) == sorted(size for size in batches if size > 1)
    assert len(_candidates(desk, property_id, item_id, status="new")) >= 3


def test_when_the_model_fails_the_item_stays_available_and_earlier_candidates_stay(desk: Desk) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    before = _candidates(desk, property_id, item_id)

    desk.llm.replies["atomise"] = LLMUnavailable("The model is not answering.")
    job = _repurpose(desk, property_id, item_id)
    assert job["status"] == "failed" and job["error"]["code"] == "llm_unavailable"
    assert _candidates(desk, property_id, item_id) == before

    desk.llm.replies["atomise"] = "I could not find anything."      # prose twice: invalid after the repair
    job = _repurpose(desk, property_id, item_id)
    assert job["status"] == "failed" and job["error"]["code"] == "llm_invalid_output"
    assert _candidates(desk, property_id, item_id) == before

    desk.llm.replies["atomise"] = atomise_reply()
    assert _repurpose(desk, property_id, item_id)["status"] == "succeeded"          # a retry works


def test_video_is_suggested_only_on_request_and_an_empty_item_or_missing_gateway_is_refused(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    video = {"point": "Watch a release go from merge to customer in 3 days.",
             "passage": "Two years ago a release at Northwind took 14 days from the last merged change to the "
                        "moment a customer could use it.", "format": "video", "slide_points": []}
    desk.llm.replies["atomise"] = atomise_reply([video])
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    assert [c["format"] for c in _candidates(desk, property_id, item_id)] == ["image"]
    _repurpose(desk, property_id, item_id, allow_video=True)
    assert [c["format"] for c in _candidates(desk, property_id, item_id)] == ["video"]
    assert "never \"video\"" not in desk.llm.calls_for("atomise")[-1].user

    with tenant_session(desk.ctx) as session:
        empty = models.PropertyItem(property_id=property_id, brand_id=desk.brand_id, title="Empty", origin="link",
                                    text="", content_hash="e")
        session.add(empty)
        session.flush()
        empty_id = empty.id
    refused = desk.call("POST", f"/api/properties/{property_id}/items/{empty_id}/repurpose", json={}, expect=409)
    assert refused["error"]["code"] == "conflict"

    from content0.deps import get_deps

    wiring = get_deps()
    monkeypatch.setattr(wiring, "settings", wiring.settings.model_copy(update={"llm_base_url": None}))
    refused = desk.call("POST", f"/api/properties/{property_id}/items/{item_id}/repurpose", json={}, expect=409)
    assert refused["error"]["code"] == "llm_not_configured"


def test_deleting_an_item_or_its_property_takes_chunks_and_candidates_and_posts_keep_their_link(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    first = _candidates(desk, property_id, item_id)[0]
    record_jobs(monkeypatch)
    picked = desk.call("POST", f"/api/properties/{property_id}/items/{item_id}/candidates/{first['id']}/pick",
                       json={"to": "post", "channels": ["x"]})["data"]

    def counts() -> tuple[int, int, int]:
        with tenant_session(desk.ctx) as session:
            return (session.query(models.PropertyItem).count(), session.query(models.PropertyItemChunk).count(),
                    session.query(models.RepurposeCandidate).count())

    assert all(count > 0 for count in counts())
    assert desk.call("DELETE", f"/api/properties/{property_id}/items/{item_id}")["data"] == {"deleted": True}
    assert counts() == (0, 0, 0)
    desk.call("GET", f"/api/properties/{property_id}/items/{item_id}", expect=404)
    with tenant_session(desk.ctx) as session:
        assert session.get(models.Post, picked["post_id"]).property_item_id == item_id
    assert item_facts(desk.ctx, item_id) == []

    job_id = desk.call("POST", f"/api/properties/{property_id}/links",
                       json={"urls": ["https://northwind.example/blog/release-cycle"]}, expect=202)["data"]["job_id"]
    assert desk.job(job_id)["result"]["added"] == 1 and counts()[:2] != (0, 0)
    desk.call("DELETE", f"/api/properties/{property_id}")
    assert counts() == (0, 0, 0)

    with tenant_session(desk.ctx) as session:
        prop = models.Property(brand_id=desk.brand_id, kind="blog", url="https://northwind.example/b2")
        session.add(prop)
        session.flush()
        kept_id = prop.id
        session.get(models.Brand, desk.brand_id).archived_at = dt.datetime.now(dt.UTC)
    assert desk.call("GET", f"/api/properties/{kept_id}")["data"]["id"] == kept_id       # still readable
    for method, path, body in (("POST", f"/api/properties/{kept_id}/read", None),
                               ("PATCH", f"/api/properties/{kept_id}", {"name": "x"}),
                               ("POST", "/api/properties", {"brand_id": desk.brand_id, "kind": "blog",
                                                            "url": "https://northwind.example/b3"})):
        assert desk.call(method, path, json=body, expect=404)["error"]["code"] == "not_found"


def test_two_picks_of_one_candidate_at_the_same_moment_make_one_result(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second pick arrives while the first is still making its idea: it gets 409 and makes nothing."""
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    first = _candidates(desk, property_id, item_id)[0]
    base = f"/api/properties/{property_id}/items/{item_id}/candidates/{first['id']}/pick"
    real_create_ideas = service.create_ideas
    second_pick: list[int] = []

    def create_ideas_while_another_pick_arrives(*args: object, **kwargs: object) -> list[str]:
        if not second_pick:
            second_pick.append(desk.client.post(base, json={"to": "idea"}).status_code)
        return real_create_ideas(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(service, "create_ideas", create_ideas_while_another_pick_arrives)
    picked = desk.call("POST", base, json={"to": "idea"})["data"]
    assert second_pick == [409]
    with tenant_session(desk.ctx) as session:
        ideas = session.query(models.Idea).filter(models.Idea.source_ref == item_id).all()
    assert [idea.id for idea in ideas] == [picked["idea_id"]]


def test_a_pick_that_fails_leaves_the_candidate_free_to_pick_again(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.llm.replies["atomise"] = atomise_reply()
    property_id, item_id = _article_item(desk)
    _repurpose(desk, property_id, item_id)
    first = _candidates(desk, property_id, item_id)[0]

    def refuse(*_args: object, **_kwargs: object) -> list[str]:
        raise Conflict("conflict", "The backlog is full.")

    real_create_ideas = service.create_ideas
    monkeypatch.setattr(service, "create_ideas", refuse)
    base = f"/api/properties/{property_id}/items/{item_id}/candidates/{first['id']}/pick"
    desk.call("POST", base, json={"to": "idea"}, expect=409)
    assert [c["id"] for c in _candidates(desk, property_id, item_id, status="new")][0] == first["id"]
    monkeypatch.setattr(service, "create_ideas", real_create_ideas)
    assert desk.call("POST", base, json={"to": "idea"})["data"]["idea_id"]
