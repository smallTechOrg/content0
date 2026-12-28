"""Review fix 2: ``produce_batch`` claims its items before creating posts, so a second call made while the first
is creating them is refused (409) and nothing is produced twice; a failed creation releases the claim."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select

from content0.agent.planning import service as planning
from content0.contracts.planning import BatchProduce
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import AppError, Conflict
from content0.posts import service as post_service
from content0.tenancy.context import TenantContext
from tests.fixtures.planning.brand import PlanningFixture
from tests.integration.planning.conftest import ClientAs, Production, curate, data, error, propose


def _post_count(ctx: TenantContext) -> int:
    with tenant_session(ctx) as session:
        return session.scalar(select(func.count()).select_from(models.Post)) or 0


def test_a_second_produce_while_the_first_creates_posts_is_refused_and_nothing_is_made_twice(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production,
        monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)
    for item in batch["items"][:2]:
        curate(client, batch, item, action="accept")
    real_create = post_service.create_linked_posts
    seen: dict[str, Any] = {}

    def interleaved(ctx: TenantContext, items: list[Any], **kwargs: Any) -> Any:
        with pytest.raises(Conflict) as refused:                  # the concurrent call, after the claim
            planning.produce_batch(alpha, batch["id"], BatchProduce())
        seen["second"] = refused.value
        with tenant_session(alpha) as session:
            seen["states"] = sorted(session.scalars(select(models.WeeklyBatchItem.state).where(
                models.WeeklyBatchItem.batch_id == batch["id"])))
            seen["batch"] = session.get(models.WeeklyBatch, batch["id"]).status
        return real_create(ctx, items, **kwargs)

    monkeypatch.setattr(post_service, "create_linked_posts", interleaved)
    before = _post_count(alpha)

    produced = data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 202)

    assert seen["second"].status == 409 and seen["second"].code == "conflict"
    assert seen["states"].count("producing") == 2 and seen["batch"] == "producing"
    assert len(produced["post_ids"]) == 2 and _post_count(alpha) == before + 2
    assert len(production.jobs) == 1
    shown = data(client.get(f"/api/weekly-batches/{batch['id']}"))
    assert shown["counts"]["produced"] == 2


def test_a_failed_post_creation_releases_the_claim_so_producing_again_works(
        alpha: TenantContext, client_as: ClientAs, planner: PlanningFixture, production: Production,
        monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_as(alpha)
    batch = propose(client, planner.brand_id)
    item = batch["items"][0]
    curate(client, batch, item, action="accept")
    real_create = post_service.create_linked_posts

    def broken(ctx: TenantContext, items: list[Any], **kwargs: Any) -> Any:
        raise AppError("storage_failed", "The posts could not be saved.")

    monkeypatch.setattr(post_service, "create_linked_posts", broken)
    assert client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}).status_code >= 400

    shown = data(client.get(f"/api/weekly-batches/{batch['id']}"))
    again = next(row for row in shown["items"] if row["id"] == item["id"])
    assert again["state"] == "curating" and again["post_id"] is None
    assert shown["status"] == batch["status"]

    monkeypatch.setattr(post_service, "create_linked_posts", real_create)
    produced = data(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 202)
    assert len(produced["post_ids"]) == 1
    error(client.post(f"/api/weekly-batches/{batch['id']}/produce", json={}), 409, "conflict")
