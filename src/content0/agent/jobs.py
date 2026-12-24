"""Job handlers of ``produce_post``, ``refine_post`` and ``render_post``.

A handler sets ``post.job_id`` to null when it ends, whatever the outcome.
"""

from __future__ import annotations

import anyio
from pydantic import ValidationError

from content0.agent.pipeline import run_production
from content0.agent.refine import rerender, run_refine
from content0.agent.steps.persist import release_job
from content0.channels import CHANNELS
from content0.contracts.production import Direction, PostRequest, RefineRequest
from content0.db.models import Post
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import AppError, NotFound, ValidationFailed
from content0.jobs.reporter import StepReporter
from content0.tenancy.context import TenantContext

_FORMATS = ("auto", "image", "carousel", "video")


def _requests(ctx: TenantContext, post_ids: list[str]) -> list[PostRequest]:
    """One request per post row that still exists: the row holds topic, channels, format and direction."""
    requests: list[PostRequest] = []
    with tenant_session(ctx) as session:
        for post_id in dict.fromkeys(post_ids):
            post = session.get(Post, post_id)
            if post is None:
                continue
            try:
                direction = Direction.model_validate(post.direction or {})
            except ValidationError:
                direction = Direction()
            requested = post.requested_format if post.requested_format in _FORMATS else "auto"
            channels = [channel for channel in (post.channels or []) if channel in CHANNELS]
            requests.append(PostRequest(post_id=post.id, brand_id=post.brand_id, topic=post.topic,
                                        channels=channels, format=requested, direction=direction,  # type: ignore[arg-type]
                                        property_item_id=post.property_item_id))
    return requests


def _ids(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


async def handle_produce_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_ids": [str]}`` -> ``{"post_ids": [str], "failed": [{"post_id", "code", "message"}]}``.

    When every post of the job failed, the job itself fails with the first post's error, so that the person
    who is waiting sees the reason instead of a finished job with nothing in it."""
    post_ids = _ids(input.get("post_ids"))
    try:
        requests = await anyio.to_thread.run_sync(_requests, ctx, post_ids)
        if not requests:
            raise NotFound("This post does not exist.")
        result = await run_production(ctx, requests, deps=get_deps(), report=report)
    finally:
        await anyio.to_thread.run_sync(release_job, ctx, post_ids, report.job_id)
    if result.failed and len(result.failed) >= len(result.post_ids):
        first = result.failed[0].error
        raise AppError(first.code, first.message, first.hint)
    return {"post_ids": result.post_ids,
            "failed": [{"post_id": item.post_id, "code": item.error.code, "message": item.error.message}
                       for item in result.failed]}


async def handle_refine_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_id": str, "request": RefineRequest}`` -> ``{"post_id": str, "revision": int}``."""
    post_id = str(input.get("post_id") or "")
    try:
        try:
            request = RefineRequest.model_validate(input.get("request") or {})
        except ValidationError as exc:
            raise ValidationFailed("The refine request is not valid.") from exc
        result = await run_refine(ctx, post_id, request, deps=get_deps(), report=report)
    finally:
        await anyio.to_thread.run_sync(release_job, ctx, [post_id], report.job_id)
    return result.model_dump(mode="json")


async def handle_render_post(ctx: TenantContext, input: dict, report: StepReporter) -> dict:
    """Input ``{"post_id": str, "asset_id": str | null}`` (null = every asset, used by restore) ->
    ``{"post_id": str, "revision": int}``."""
    post_id = str(input.get("post_id") or "")
    asset_id = input.get("asset_id")
    try:
        result = await rerender(ctx, post_id, str(asset_id) if asset_id else None, deps=get_deps(), report=report)
    finally:
        await anyio.to_thread.run_sync(release_job, ctx, [post_id], report.job_id)
    return result.model_dump(mode="json")
