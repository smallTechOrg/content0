"""Brand memory over HTTP and the ``learn_notes`` job end to end (fake LLM; api.md › Brand memory)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.agent.learning import notes as learning
from content0.clock import utc_now
from content0.jobs import schedule
from content0.llm.client import LLMUnavailable
from content0.tenancy.context import TenantContext
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.replies_learning import learn_reply, note
from tests.unit.learning import helpers
from tests.unit.posts.helpers import install_deps

Client = Callable[[TenantContext], TestClient]


@pytest.fixture
def llm() -> FakeLLM:
    return install_deps().llm  # type: ignore[return-value]


def _job(client: TestClient, job_id: str) -> dict[str, Any]:
    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _learn(client: TestClient, brand_id: str) -> dict[str, Any]:
    response = client.post(f"/api/brands/{brand_id}/memory/learn")
    assert response.status_code == 202, response.text
    return _job(client, response.json()["data"]["job_id"])


def test_learn_now_writes_notes_with_evidence_that_reach_the_list_and_the_prompts(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    edited = helpers.edited_posts(alpha, brand_id, 7)
    helpers.post(alpha, brand_id)                                         # approved as the agent wrote it
    helpers.post(alpha, brand_id)
    llm.replies["learn"] = learn_reply([
        note("Captions are cut to two short lines before approval: 9 of 9 posts"),
        note("One-off taste", posts=1)])

    job = _learn(client_as(alpha), brand_id)
    assert job["status"] == "succeeded", job
    assert job["result"]["pairs"] == 7 and len(job["result"]["note_ids"]) == 1
    assert [step["key"] for step in job["steps"]] == ["collect", "learn", "save"]
    assert len(llm.calls_for("learn")) == 1

    listed = client_as(alpha).get(f"/api/brands/{brand_id}/memory").json()["data"]
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["text"] == "Captions are cut to two short lines before approval"
    assert item["evidence"] == {"summary": "7 of 9 posts", "count": 7, "total": 9, "post_ids": list(reversed(edited))}
    assert item["enabled"] is True and item["origin"] == "learned" and item["kind"] == "preference"
    assert learning.enabled_notes(alpha, brand_id) == ["Captions are cut to two short lines before approval"]


def test_45_edited_posts_take_two_calls_and_a_second_run_only_reads_new_approvals(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    helpers.edited_posts(alpha, brand_id, 45, start=utc_now() - dt.timedelta(days=3))
    llm.replies["learn"] = learn_reply(["Captions are cut to two lines"])
    job = _learn(client_as(alpha), brand_id)
    assert job["result"]["pairs"] == 45 and len(llm.calls_for("learn")) == 2
    first = client_as(alpha).get(f"/api/brands/{brand_id}/memory").json()["data"]["items"][0]
    assert first["evidence"]["summary"] == "45 of 45 posts"

    helpers.edited_posts(alpha, brand_id, 3, start=utc_now() + dt.timedelta(seconds=1))
    job = _learn(client_as(alpha), brand_id)
    assert job["result"]["pairs"] == 3 and len(llm.calls_for("learn")) == 3
    again = client_as(alpha).get(f"/api/brands/{brand_id}/memory").json()["data"]
    assert again["total"] == 1 and again["items"][0]["evidence"]["summary"] == "48 of 48 posts"
    assert 'N1: "Captions are cut to two lines"' in llm.calls_for("learn")[-1].user


def test_bad_json_once_still_learns(llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    helpers.edited_posts(alpha, brand_id, 3)
    llm.bad_json_once = True
    llm.replies["learn"] = learn_reply(["Hashtags are trimmed to one"])
    job = _learn(client_as(alpha), brand_id)
    assert job["status"] == "succeeded" and len(job["result"]["note_ids"]) == 1
    assert len(llm.calls_for("learn")) == 2


def test_a_failed_run_keeps_the_notes_untouched_and_says_why(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    kept = helpers.note(alpha, brand_id, "Headlines are cut to one clause", count=3, total=5)
    helpers.edited_posts(alpha, brand_id, 4)
    before = [(row.id, row.text, row.evidence, row.updated_at) for row in helpers.notes(alpha, brand_id)]
    llm.replies["learn"] = LLMUnavailable("The language model is not reachable.")
    job = _learn(client_as(alpha), brand_id)
    assert job["status"] == "failed"
    assert job["error"]["message"] == "The language model is not reachable. The existing notes were not changed."
    assert [(row.id, row.text, row.evidence, row.updated_at) for row in helpers.notes(alpha, brand_id)] == before
    assert learning.enabled_notes(alpha, brand_id) == ["Headlines are cut to one clause"] and kept

    llm.replies["learn"] = "{\"notes\": [{\"text\": \"cut off"                   # unusable even after the repair
    job = _learn(client_as(alpha), brand_id)
    assert job["status"] == "failed" and "not changed" in job["error"]["message"]
    assert [(row.id, row.text, row.evidence, row.updated_at) for row in helpers.notes(alpha, brand_id)] == before


def test_a_run_with_no_edited_post_succeeds_without_calling_the_model(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    helpers.post(alpha, brand_id)
    job = _learn(client_as(alpha), brand_id)
    assert job["status"] == "succeeded" and job["result"] == {"note_ids": [], "pairs": 0}
    assert llm.calls == [] and [step["status"] for step in job["steps"]] == ["done", "skipped", "skipped"]


def test_edit_switch_and_delete_and_learning_respects_them(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    first = helpers.note(alpha, brand_id, "Captions are cut to two lines")
    second = helpers.note(alpha, brand_id, "Emoji are removed")
    client = client_as(alpha)
    edited = client.patch(f"/api/brands/{brand_id}/memory/{first}", json={"text": "  Captions stay under 40 words "})
    assert edited.status_code == 200 and edited.json()["data"]["origin"] == "edited"
    assert edited.json()["data"]["text"] == "Captions stay under 40 words"
    off = client.patch(f"/api/brands/{brand_id}/memory/{second}", json={"enabled": False}).json()["data"]
    assert off["enabled"] is False and off["origin"] == "learned"
    listed = client.get(f"/api/brands/{brand_id}/memory").json()["data"]["items"]
    assert [item["id"] for item in listed] == [first, second]               # enabled first
    assert [i["id"] for i in client.get(f"/api/brands/{brand_id}/memory", params={"enabled": False})
            .json()["data"]["items"]] == [second]
    assert client.get(f"/api/brands/{brand_id}/memory", params={"kind": "what_works"}).json()["data"]["total"] == 0
    assert learning.enabled_notes(alpha, brand_id) == ["Captions stay under 40 words"]

    helpers.edited_posts(alpha, brand_id, 3)
    llm.replies["learn"] = learn_reply([note("Emoji are removed", same_as="N1"), note("emoji are removed."),
                                        note("Captions stay under 40 words")])
    job = _learn(client, brand_id)
    assert job["status"] == "succeeded" and job["result"]["note_ids"] == []
    rows = {row.id: row for row in helpers.notes(alpha, brand_id)}
    assert set(rows) == {first, second} and rows[second].enabled is False
    assert rows[first].text == "Captions stay under 40 words" and rows[first].origin == "edited"

    assert client.delete(f"/api/brands/{brand_id}/memory/{second}").json() == {"data": {"deleted": True}}
    assert client.delete(f"/api/brands/{brand_id}/memory/{second}").status_code == 404
    assert client.patch(f"/api/brands/{brand_id}/memory/{first}", json={"text": "no"}).status_code == 422


def test_learn_now_refuses_with_nothing_approved_while_running_and_without_a_model(
        alpha: TenantContext, client_as: Client) -> None:
    install_deps(llm_configured=False)
    brand_id = helpers.brand(alpha)
    client = client_as(alpha)
    nothing = client.post(f"/api/brands/{brand_id}/memory/learn")
    assert nothing.status_code == 409 and nothing.json()["error"]["code"] == "conflict"
    helpers.post(alpha, brand_id)
    unconfigured = client.post(f"/api/brands/{brand_id}/memory/learn")
    assert unconfigured.status_code == 409 and unconfigured.json()["error"]["code"] == "llm_not_configured"
    install_deps()
    helpers.learn_job(alpha, brand_id, status="running")
    running = client.post(f"/api/brands/{brand_id}/memory/learn")
    assert running.status_code == 409 and running.json()["error"]["code"] == "conflict"
    archived = helpers.brand(alpha, "Old Co", archived=True)
    assert client.post(f"/api/brands/{archived}/memory/learn").status_code == 404
    assert client.get(f"/api/brands/{archived}/memory").status_code == 200


def test_roles(llm: FakeLLM, make_ctx: Callable[..., TenantContext], client_as: Client) -> None:
    admin = make_ctx("alpha")
    brand_id = helpers.brand(admin)
    note_id = helpers.note(admin, brand_id, "Captions are cut to two lines")
    helpers.edited_posts(admin, brand_id, 2)
    llm.replies["learn"] = learn_reply([])
    for role in ("viewer", "editor"):
        client = client_as(make_ctx("alpha", role=role))
        assert client.get(f"/api/brands/{brand_id}/memory").status_code == 200
        for method, path, body in (("PATCH", f"/api/brands/{brand_id}/memory/{note_id}", {"enabled": False}),
                                   ("DELETE", f"/api/brands/{brand_id}/memory/{note_id}", None),
                                   ("POST", f"/api/brands/{brand_id}/memory/learn", None)):
            response = client.request(method, path, json=body)
            assert response.status_code == 403, (role, method, path)
            assert response.json()["error"]["code"] == "forbidden"
    assert helpers.notes(admin, brand_id)[0].enabled is True
    client = client_as(admin)
    assert client.patch(f"/api/brands/{brand_id}/memory/{note_id}", json={"enabled": False}).status_code == 200
    assert _learn(client, brand_id)["status"] == "succeeded"


def test_tenants_never_see_or_change_each_others_notes(
        llm: FakeLLM, alpha: TenantContext, beta: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    note_id = helpers.note(alpha, brand_id, "Alpha secret preference")
    helpers.edited_posts(alpha, brand_id, 2)
    their_brand = helpers.brand(beta)
    helpers.note(beta, their_brand, "Beta preference")
    client = client_as(beta)
    assert client.get(f"/api/brands/{brand_id}/memory").status_code == 404
    assert client.patch(f"/api/brands/{brand_id}/memory/{note_id}", json={"enabled": False}).status_code == 404
    assert client.patch(f"/api/brands/{their_brand}/memory/{note_id}", json={"enabled": False}).status_code == 404
    assert client.delete(f"/api/brands/{their_brand}/memory/{note_id}").status_code == 404
    assert client.post(f"/api/brands/{brand_id}/memory/learn").status_code == 404
    listed = client.get(f"/api/brands/{their_brand}/memory").json()["data"]
    assert [item["text"] for item in listed["items"]] == ["Beta preference"]
    assert helpers.notes(alpha, brand_id)[0].enabled is True

    llm.replies["learn"] = learn_reply(["Beta learns nothing of alpha"])
    helpers.post(beta, their_brand, agent={"linkedin": "Beta draft"}, approved={"linkedin": "Beta final"})
    helpers.post(beta, their_brand, agent={"linkedin": "Beta draft 2"}, approved={"linkedin": "Beta final 2"})
    assert _learn(client_as(beta), their_brand)["status"] == "succeeded"
    assert "Alpha" not in llm.all_text() and helpers.AGENT not in llm.all_text()


def test_note_text_with_markup_is_stored_and_returned_as_plain_text(
        llm: FakeLLM, alpha: TenantContext, client_as: Client) -> None:
    brand_id = helpers.brand(alpha)
    helpers.edited_posts(alpha, brand_id, 2)
    attack = '<img src=x onerror="alert(1)"> Headlines <b>shrink</b>'
    llm.replies["learn"] = learn_reply([attack])
    assert _learn(client_as(alpha), brand_id)["status"] == "succeeded"
    response = client_as(alpha).get(f"/api/brands/{brand_id}/memory")
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["data"]["items"][0]["text"] == attack
    note_id = response.json()["data"]["items"][0]["id"]
    script = "<script>alert('x')</script> keep it short"
    patched = client_as(alpha).patch(f"/api/brands/{brand_id}/memory/{note_id}", json={"text": script})
    assert patched.json()["data"]["text"] == script


def test_the_weekly_tick_starts_learning_once(llm: FakeLLM, alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    helpers.edited_posts(alpha, brand_id, 2)
    llm.replies["learn"] = learn_reply(["Captions are cut to two lines"])
    now = utc_now()
    first = schedule.tick_tenant("alpha", now)
    assert len(first.learning) == 1 and "learn_notes" not in first.not_built and first.errors == 0
    assert [row.text for row in helpers.notes(alpha, brand_id)] == ["Captions are cut to two lines"]
    assert schedule.tick_tenant("alpha", now).learning == []
