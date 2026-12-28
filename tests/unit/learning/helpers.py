"""Seeding for the learning tests: approved posts with the revisions and refine jobs production leaves behind."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext

AGENT = "Most teams think meetings are work. They are not.\nHere is what 42% of teams changed. #Focus #Meetings"
EDITED = "Fewer meetings, more shipping.\nCut the status call. #Focus"


def brand(ctx: TenantContext, name: str = "Example Co", *, archived: bool = False) -> str:
    with tenant_session(ctx) as session:
        row = models.Brand(name=name, status="active", archived_at=utc_now() if archived else None)
        session.add(row)
        session.flush()
        return row.id


def _snapshot(captions: dict[str, str], headlines: list[str] | None, status: str) -> dict[str, Any]:
    spec: dict[str, Any] = ({"slides": [{"headline": line} for line in headlines]} if headlines and len(headlines) > 1
                            else {"headline": (headlines or ["Ship faster with fewer meetings"])[0]})
    return {"captions": [{"channel": channel, "text": text} for channel, text in captions.items()],
            "assets": [{"id": "as_1", "kind": "image", "option_index": 0, "mode": "dark", "spec": spec,
                        "selected": True}],
            "selected_asset_id": "as_1", "status": status, "brand_version_id": None}


def post(ctx: TenantContext, brand_id: str, *, agent: dict[str, str] | None = None,
         approved: dict[str, str] | None = None, headlines: tuple[list[str], list[str]] | None = None,
         refines: list[str] | None = None, status: str = "approved", approved_at: dt.datetime | None = None,
         title: str = "Fewer meetings") -> str:
    """A post as production and review leave it: revision 1 ``generated`` (the agent's version), refine jobs,
    revision 2 ``status`` approving it (the approved version), and the current captions."""
    agent = agent if agent is not None else {"linkedin": AGENT}
    approved = approved if approved is not None else dict(agent)
    agent_lines, approved_lines = headlines or (None, None)
    when = approved_at or utc_now()
    with tenant_session(ctx) as session:
        row = models.Post(brand_id=brand_id, title=title, topic=title, format="image", requested_format="image",
                          channels=list(approved), status=status, created_by=ctx.actor.sub,
                          approved_by=ctx.actor.sub if status == "approved" else None,
                          approved_at=when if status == "approved" else None, revision=2)
        session.add(row)
        session.flush()
        post_id = row.id
        for channel, text in approved.items():
            session.add(models.PostCaption(post_id=post_id, channel=channel, text=text))
        session.add(models.PostRevision(post_id=post_id, number=1, kind="generated", summary="Generated the post",
                                        snapshot=_snapshot(agent, agent_lines, "draft"),
                                        created_at=when - dt.timedelta(hours=2)))
        for index, instruction in enumerate(refines or []):
            session.add(models.Job(kind="refine_post", status="succeeded", subject_type="post", subject_id=post_id,
                                   input={"post_id": post_id, "request": {
                                       "target": "caption", "channel": next(iter(approved)),
                                       "instruction": instruction, "quick": None}},
                                   steps=[], usage={}, created_at=when - dt.timedelta(minutes=60 - index)))
        if status == "approved":
            session.add(models.PostRevision(post_id=post_id, number=2, kind="status", summary="Approved",
                                            snapshot=_snapshot(approved, approved_lines, "approved"),
                                            created_at=when))
    return post_id


def edited_posts(ctx: TenantContext, brand_id: str, count: int, *, start: dt.datetime | None = None) -> list[str]:
    """``count`` approved posts whose LinkedIn caption the team cut, one hour apart (newest last)."""
    start = start or utc_now() - dt.timedelta(days=2)
    return [post(ctx, brand_id, agent={"linkedin": f"{AGENT} ({index})"}, approved={"linkedin": f"{EDITED} {index}"},
                 approved_at=start + dt.timedelta(hours=index), title=f"Post {index}")
            for index in range(count)]


def note(ctx: TenantContext, brand_id: str, text: str, *, enabled: bool = True, origin: str = "learned",
         count: int = 2, total: int = 3, post_ids: list[str] | None = None, kind: str = "preference") -> str:
    with tenant_session(ctx) as session:
        row = models.BrandMemory(brand_id=brand_id, kind=kind, text=text, enabled=enabled, origin=origin,
                                 evidence={"summary": f"{count} of {total} posts", "count": count, "total": total,
                                           "post_ids": post_ids or []})
        session.add(row)
        session.flush()
        return row.id


def notes(ctx: TenantContext, brand_id: str) -> list[models.BrandMemory]:
    with tenant_session(ctx) as session:
        return list(session.scalars(select(models.BrandMemory).where(models.BrandMemory.brand_id == brand_id)
                                    .order_by(models.BrandMemory.created_at, models.BrandMemory.id)))


def learn_job(ctx: TenantContext, brand_id: str, *, status: str = "succeeded",
              started_at: dt.datetime | None = None) -> str:
    """A finished (or running) ``learn_notes`` row: what an earlier run leaves behind."""
    with tenant_session(ctx) as session:
        row = models.Job(kind="learn_notes", status=status, subject_type="brand", subject_id=brand_id,
                         input={"brand_id": brand_id}, steps=[], usage={}, started_at=started_at or utc_now(),
                         finished_at=utc_now() if status == "succeeded" else None)
        session.add(row)
        session.flush()
        return row.id
