"""The MCP tools Zer0 offers to Slack and Claude (P3-C). Each one wraps the SAME service function the web route calls,
with a ``TenantContext`` built from the verified Zer0 identity, and returns a small plain dict.

Conventions (``zer0/spec/agent-standard.md`` § 3): snake_case names; JSON Schemas with ``additionalProperties: false``
(an undeclared argument is refused by name in ``server.py``); dates are ISO 8601; date filters are ``from`` and ``to``
(``to`` exclusive); list tools take ``limit`` (default 20, at most 50) and answer ``total`` and ``truncated``; every
item that has a page in the web app carries ``url`` = ``CONTENT0_PUBLIC_URL`` + its path.

A tool raises ``ToolError`` for bad arguments, or lets a service's ``AppError`` through; both become ``isError``
results with the plain sentence (``server.py``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, get_args

from content0.agent.planning import service as planning
from content0.brands import service as brand_service
from content0.calendar import slots as calendar_slots
from content0.config import get_settings
from content0.contracts.api import PostCreate, PostSummary, StatusChange
from content0.contracts.base import Channel
from content0.contracts.production import CreateFormat, Direction
from content0.contracts.review import RequestChanges
from content0.db.models import Job, Post
from content0.db.session import tenant_session
from content0.errors import AppError
from content0.posts import pack as post_pack
from content0.posts import service as post_service
from content0.posts import status as post_status
from content0.review import queue as review_queue
from content0.review import workflow
from content0.tenancy.context import Role, TenantContext
from content0.tenancy.settings import local_today, week_start_of

DEFAULT_LIMIT = 20
MAX_LIMIT = 50
CHANNELS: tuple[str, ...] = get_args(Channel)
FORMATS: tuple[str, ...] = get_args(CreateFormat)
DECISIONS = ("approve", "request_changes")
MAX_CALENDAR_DAYS = calendar_slots.MAX_RANGE_DAYS


class ToolError(Exception):
    """Bad arguments or a plain refusal: becomes an ``isError: true`` tool result."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    role: Role                      # the minimum content0 role of the caller
    write: bool
    run: Callable[[TenantContext, dict[str, Any]], dict[str, Any]]


# ---------------------------------------------------------------------- helpers
def url(path: str) -> str:
    """An absolute link into the web app."""
    return get_settings().public_url.rstrip("/") + path


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


LIMIT_PROP = {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT, "default": DEFAULT_LIMIT,
              "description": f"How many items to return (default {DEFAULT_LIMIT}, at most {MAX_LIMIT})."}
BRAND_PROP = {"type": "string", "description": "The brand's id or name. Optional when the organisation has one brand."}


def _limit(args: dict[str, Any]) -> int:
    raw = args.get("limit", DEFAULT_LIMIT)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ToolError(f"limit must be a whole number from 1 to {MAX_LIMIT}.")
    return min(raw, MAX_LIMIT)


def _text(args: dict[str, Any], key: str, *, max_len: int = 2000) -> str | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolError(f"{key} must be text.")
    value = value.strip()
    if len(value) > max_len:
        raise ToolError(f"{key} is too long (at most {max_len} characters).")
    return value or None


def _required_text(args: dict[str, Any], key: str, *, min_len: int = 1, max_len: int = 2000) -> str:
    value = _text(args, key, max_len=max_len)
    if value is None or len(value) < min_len:
        raise ToolError(f"{key} is required (at least {min_len} characters).")
    return value


def _choice(args: dict[str, Any], key: str, valid: tuple[str, ...], default: str | None = None) -> str | None:
    value = _text(args, key, max_len=100)
    if value is None:
        return default
    if value not in valid:
        raise ToolError(f"{key} must be one of: {', '.join(valid)}.")
    return value


def _flag(args: dict[str, Any], key: str) -> bool:
    value = args.get(key, False)
    if not isinstance(value, bool):
        raise ToolError(f"{key} must be true or false.")
    return value


def _day(args: dict[str, Any], key: str) -> dt.date | None:
    value = _text(args, key, max_len=40)
    if value is None:
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        raise ToolError(f"{key} must be a date like 2027-01-31.") from None


def _channels(args: dict[str, Any]) -> list[str]:
    raw = args.get("channels")
    if raw is None:
        return ["linkedin"]
    if not isinstance(raw, list) or not raw or not all(isinstance(item, str) for item in raw):
        raise ToolError(f"channels must be a list of: {', '.join(CHANNELS)}.")
    chosen = list(dict.fromkeys(item.strip().lower() for item in raw))
    unknown = [item for item in chosen if item not in CHANNELS]
    if unknown:
        raise ToolError(f"Unknown channel {unknown[0]!r}: pick from {', '.join(CHANNELS)}.")
    return chosen


def _brands(ctx: TenantContext) -> list[Any]:
    items, _ = brand_service.list_brands(ctx, limit=MAX_LIMIT)
    return items


def _brand(ctx: TenantContext, args: dict[str, Any]) -> Any:
    """The brand named by id or name, or the organisation's only brand."""
    wanted = _text(args, "brand", max_len=200)
    brands = _brands(ctx)
    if not brands:
        raise ToolError(f"There is no brand in content0 yet. Set one up first: {url('/setup')}")
    if wanted is None:
        if len(brands) == 1:
            return brands[0]
        raise ToolError("Which brand? This organisation has several: " + ", ".join(b.name for b in brands) + ".")
    for brand in brands:
        if brand.id == wanted or brand.name.casefold() == wanted.casefold():
            return brand
    raise ToolError(f"No brand called {wanted!r}. The brands are: " + ", ".join(b.name for b in brands) + ".")


def _checks(summary: PostSummary) -> str:
    report = summary.preflight
    if report is None:
        return "not checked yet"
    if report.failed == 0 and report.warned == 0:
        return "all brand checks pass"
    parts = []
    if report.failed:
        parts.append(f"{report.failed} failed")
    if report.warned:
        parts.append(f"{report.warned} warning{'s' if report.warned != 1 else ''}")
    return "brand checks: " + ", ".join(parts)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
    return value.isoformat()


def _post_url(post_id: str) -> str:
    return url(f"/posts/{post_id}")


# ---------------------------------------------------------------------- list_brands
def list_brands(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    limit = _limit(args)
    items, total = brand_service.list_brands(ctx, limit=limit)
    return {
        "brands": [{"id": b.id, "name": b.name, "version": b.version, "ready": b.readiness.ready,
                    "url": url(f"/brands/{b.id}")} for b in items],
        "total": total, "truncated": total > len(items),
    }


# ---------------------------------------------------------------------- create_post
def create_post(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    topic = _required_text(args, "topic", min_len=3)
    channels = _channels(args)
    fmt = _choice(args, "format", FORMATS, "auto")
    notes = _text(args, "creative_direction")
    brand = _brand(ctx, args)
    body = PostCreate(brand_id=brand.id, topic=topic, channels=channels, format=fmt,  # type: ignore[arg-type]
                      direction=Direction(notes=notes) if notes else None)
    post_id, job_id = post_service.create_post(ctx, body)
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        job = session.get(Job, job_id)
        status = post.status if post else "draft"
        job_status = job.status if job else "queued"
    return {
        "post_id": post_id, "job_id": job_id, "brand": brand.name, "status": status, "job_status": job_status,
        "message": "The post is being made; open it in content0 to follow it, then submit it for review.",
        "url": _post_url(post_id),
    }


# ---------------------------------------------------------------------- submit_post, attach_asset (P4-U)
MAX_ASSETS = 10


def _assets(args: dict[str, Any], *, required: bool = True) -> list[Any]:
    from content0.posts import upload
    from content0.publishing.service import _run

    raw = args.get("assets")
    if raw is None and not required:
        return []
    if not isinstance(raw, list) or not raw or len(raw) > MAX_ASSETS or not all(isinstance(i, dict) for i in raw):
        raise ToolError(f"assets must be a list of 1 to {MAX_ASSETS} objects, each with url or base64.")
    try:
        return _run(upload.incoming_from(raw))
    except AppError as exc:
        raise ToolError(exc.message) from exc


def _publish_at(args: dict[str, Any]) -> dt.datetime | None:
    value = _text(args, "publish_at", max_len=40)
    if value is None:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ToolError("publish_at must be a date and time like 2027-01-31T09:00:00Z.") from None
    if parsed.tzinfo is None:
        raise ToolError("publish_at needs a time zone, for example ending in Z.")
    return parsed.astimezone(dt.UTC)


def submit_post(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    from content0.posts import upload

    caption = _required_text(args, "caption", min_len=1, max_len=10_000)
    slot_id = _text(args, "slot_id", max_len=40)
    channels = _channels(args) if args.get("channels") is not None or not slot_id else []
    brand = _brand(ctx, args)
    files = _assets(args)
    try:
        post_id = upload.create_post(ctx, brand_id=brand.id, files=files, caption=caption, channels=channels or None,
                                     title=_text(args, "title", max_len=300) or "", publish_at=_publish_at(args),
                                     slot_id=slot_id)
    except AppError as exc:
        raise ToolError(exc.message + (f" {exc.hint}" if exc.hint else "")) from exc
    summary = post_service.get_post(ctx, post_id)
    return {"post_id": post_id, "brand": brand.name, "format": summary.format, "status": summary.status,
            "checks": _checks(summary), "url": _post_url(post_id),
            "message": "The post is in content0 as a draft. Submit it for review there, or with review_post after "
                       "someone submits it."}


def attach_asset(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    from content0.posts import upload

    post_id = _required_text(args, "post_id", max_len=40)
    files = _assets(args)
    try:
        upload.attach(ctx, post_id, files, replace=_flag(args, "replace"))
    except AppError as exc:
        raise ToolError(exc.message + (f" {exc.hint}" if exc.hint else "")) from exc
    summary = post_service.get_post(ctx, post_id)
    return {"post_id": post_id, "format": summary.format, "status": summary.status, "checks": _checks(summary),
            "url": _post_url(post_id)}


ASSETS_PROP = {
    "type": "array", "minItems": 1, "maxItems": MAX_ASSETS,
    "description": ("The finished files in order: images (PNG, JPEG, WebP; several make a carousel), one PDF, or one "
                    "MP4. Each item gives url (a public http or https link, at most 5 MB) or base64 (at most 20 MB)."),
    "items": {"type": "object", "properties": {
        "url": {"type": "string"}, "base64": {"type": "string"}, "filename": {"type": "string"},
        "mime": {"type": "string"}}},
}


# ---------------------------------------------------------------------- list_calendar
def list_calendar(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    limit = _limit(args)
    start = _day(args, "from") or week_start_of(local_today(ctx))
    end = _day(args, "to") or start + dt.timedelta(days=14)
    if end <= start:
        raise ToolError("to must be after from (to is not included).")
    if (end - start).days > MAX_CALENDAR_DAYS:
        raise ToolError(f"A calendar range covers at most {MAX_CALENDAR_DAYS} days.")
    last = end - dt.timedelta(days=1)
    brands = [_brand(ctx, args)] if args.get("brand") else _brands(ctx)
    slots: list[tuple[Any, Any]] = []
    timezone = "UTC"
    for brand in brands:
        listed = calendar_slots.list_slots(ctx, brand.id, start, last)
        timezone = listed.timezone
        slots.extend((brand, slot) for slot in listed.items)
    slots.sort(key=lambda pair: (pair[1].starts_at, pair[1].channel, pair[1].id))
    window = slots[:limit]
    return {
        "from": start.isoformat(), "to": end.isoformat(), "timezone": timezone,
        "slots": [{
            "date": slot.local_date.isoformat(), "time": slot.local_time, "starts_at": _iso(slot.starts_at),
            "brand": brand.name, "brand_id": brand.id, "channel": slot.channel, "format": slot.format,
            "status": slot.status, "topic": slot.topic, "pillar": slot.pillar, "post_id": slot.post_id,
            "post_status": slot.post_status,
            "url": _post_url(slot.post_id) if slot.post_id else url(f"/calendar?date={slot.local_date.isoformat()}"),
        } for brand, slot in window],
        "total": len(slots), "truncated": len(slots) > len(window),
        "url": url(f"/calendar?date={start.isoformat()}"),
    }


# ---------------------------------------------------------------------- propose_week
def propose_week(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    week = _day(args, "week_start")
    if week is not None and week.weekday() != 0:
        raise ToolError("week_start must be a Monday.")
    brand = _brand(ctx, args)
    batch_id, job_id = planning.start_weekly_batch(ctx, brand.id, week)
    batch = planning.get_batch(ctx, batch_id)
    return {
        "batch_id": batch_id, "job_id": job_id, "brand": brand.name, "week_start": batch.week_start.isoformat(),
        "week_end": batch.week_end.isoformat(), "status": batch.status,
        "message": "content0 is proposing the week's posts. Open the plan to curate it, then produce it.",
        "url": url(f"/calendar?tab=batch&date={batch.week_start.isoformat()}"),
    }


# ---------------------------------------------------------------------- list_review_queue
def list_review_queue(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    limit = _limit(args)
    brand_id = _brand(ctx, args).id if args.get("brand") else None
    statuses = ["in_review", "changes_requested"] if _flag(args, "include_changes_requested") else ["in_review"]
    found: list[Any] = []
    total = 0
    for status in statuses:
        items, count = review_queue.review_queue(ctx, brand_id=brand_id, status=status,  # type: ignore[arg-type]
                                                 limit=MAX_LIMIT)
        found.extend(items)
        total += count
    found.sort(key=lambda item: (item.submitted_at or item.created_at, item.created_at, item.id))
    window = found[:limit]
    return {
        "posts": [{
            "post_id": item.id, "title": item.title, "brand": item.brand_name, "format": item.format,
            "channels": list(item.channels), "status": item.status, "author": item.author_name,
            "submitted_at": _iso(item.submitted_at), "checks": _checks(item), "open_comments": item.open_comments,
            "url": _post_url(item.id),
        } for item in window],
        "total": total, "truncated": total > len(window),
        "url": url("/review"),
    }


# ---------------------------------------------------------------------- review_post
def review_post(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    post_id = _required_text(args, "post_id", max_len=100)
    decision = _choice(args, "decision", DECISIONS)
    if decision is None:
        raise ToolError("decision is required: approve or request_changes.")
    comment = _text(args, "comment", max_len=2000)
    if decision == "approve":
        reason = comment if comment and len(comment) >= 10 else None
        detail = post_status.change_status(ctx, post_id, StatusChange(status="approved", override_reason=reason))
        message = "Approved. The ready-to-post pack is available."
    else:
        if comment is None or len(comment) < 3:
            raise ToolError("Say what should change: comment is required (at least 3 characters).")
        detail = workflow.request_changes(ctx, post_id, RequestChanges(comment=comment))
        message = "Changes requested; the author is notified."
    return {"post_id": detail.id, "title": detail.title, "status": detail.status, "message": message,
            "url": _post_url(detail.id)}


# ---------------------------------------------------------------------- get_ready_to_post_pack
def get_ready_to_post_pack(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    post_id = _required_text(args, "post_id", max_len=100)
    built = post_pack.build_pack(ctx, post_id)
    return {
        "post_id": built.post_id, "title": built.title, "format": built.format,
        "approved_at": _iso(built.approved_at), "revision": built.revision,
        "channels": [{
            "channel": channel.channel, "label": channel.label, "caption": channel.caption,
            "hashtags": list(channel.hashtags), "chars": channel.chars, "limit": channel.limit,
            "size": f"{channel.width}x{channel.height}",
            "files": [{"name": item.name, "role": item.role, "order": item.index, "mime": item.file.mime,
                       "bytes": item.file.bytes, "url": url(f"{item.file.url}?download=1")} for item in channel.files],
            "notes": list(channel.notes), "zip_url": url(channel.zip_url),
        } for channel in built.channels],
        "zip_url": url(built.zip_url),
        "url": _post_url(built.post_id),
        "publishing": _publishing(ctx, built.post_id),
    }


def _publishing(ctx: TenantContext, post_id: str) -> dict[str, Any]:
    """A229: per channel, how it goes out (by hand or through Zernio) and where it stands."""
    from content0.publishing import service as publishing

    state = publishing.publishing_state(ctx, post_id)
    rows = {item.channel: item for item in state.publications}
    return {
        "publisher": state.publisher.state, "publisher_reason": state.publisher.reason,
        "channels_through_publisher": list(state.publisher_channels),
        "channels": [{
            "channel": channel, "status": rows[channel].status if channel in rows else "not_scheduled",
            "scheduled_at": _iso(rows[channel].scheduled_at) if channel in rows else None,
            "live_url": rows[channel].url if channel in rows else None,
            "handed_over_to": rows[channel].service if channel in rows and rows[channel].handed_over else None,
            "error": rows[channel].error.message if channel in rows and rows[channel].error else None,
        } for channel in sorted(set(rows) | set(state.publisher_channels))],
    }


# ---------------------------------------------------------------------- publish_post
def publish_post(ctx: TenantContext, args: dict[str, Any]) -> dict[str, Any]:
    """Publish an approved post now, or schedule it, on channels whose account is connected through Zernio."""
    from content0.contracts.publishing import ScheduleRequest
    from content0.publishing import service as publishing

    post_id = _required_text(args, "post_id", max_len=100)
    channels = _channels(args) if args.get("channels") else []
    when = args.get("at")
    state = publishing.publishing_state(ctx, post_id)
    through = set(state.publisher_channels)
    if not through:
        raise ToolError("No channel of this post's brand is connected through Zernio. Post it from the ready-to-post "
                        "pack (get_ready_to_post_pack), or connect the accounts in content0 › Connections.")
    targets = channels or sorted(through & set(post_service_channels(ctx, post_id)))
    missing = [channel for channel in targets if channel not in through]
    if missing:
        raise ToolError(f"These channels are not connected through Zernio: {', '.join(missing)}. Post them by hand.")
    if when:
        try:
            at = dt.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ToolError("at must be an ISO date and time with a zone, e.g. 2027-01-05T09:00:00+01:00.") from exc
        if at.tzinfo is None:
            raise ToolError("at needs a time zone (Z or an offset).")
        state = publishing.schedule(ctx, post_id, ScheduleRequest(at=at, channels=targets))  # type: ignore[arg-type]
        message = f"Scheduled with Zernio for {at.isoformat()}; it goes out even if content0 is down."
    else:
        for channel in targets:
            state = publishing.publish_now(ctx, post_id, channel)
        message = "Handed to Zernio to publish now."
    return {"post_id": post_id, "message": message, "publishing": _publishing(ctx, post_id),
            "url": _post_url(post_id)}


def post_service_channels(ctx: TenantContext, post_id: str) -> list[str]:
    with tenant_session(ctx) as session:
        post = session.get(Post, post_id)
        return list(post.channels or []) if post is not None else []


# ---------------------------------------------------------------------- the list
TOOLS: list[Tool] = [
    Tool(
        name="list_brands",
        description=("List the organisation's brands in content0: id, name, the saved brand version and whether the "
                     "brand is ready to make posts. Use a brand's name or id in the other content0 tools."),
        input_schema=_schema({"limit": LIMIT_PROP}),
        role="viewer", write=False, run=list_brands,
    ),
    Tool(
        name="create_post",
        description=("Start making a new social post in content0 from a topic: content0 writes the captions and makes "
                     "the visual in the brand's style. Returns the post's link; the post is a draft until someone "
                     "submits it for review. Needs the editor role."),
        input_schema=_schema({
            "topic": {"type": "string", "minLength": 3, "maxLength": 2000,
                      "description": "What the post is about, in a sentence or two."},
            "brand": BRAND_PROP,
            "channels": {"type": "array", "items": {"type": "string", "enum": list(CHANNELS)}, "minItems": 1,
                         "maxItems": 3, "uniqueItems": True, "default": ["linkedin"],
                         "description": "Where it will be posted (default LinkedIn)."},
            "format": {"type": "string", "enum": list(FORMATS), "default": "auto",
                       "description": "auto lets content0 pick; animation is a short custom animated video."},
            "creative_direction": {"type": "string", "maxLength": 2000,
                                   "description": "Optional notes on the angle, look or feel."},
        }, ["topic"]),
        role="editor", write=True, run=create_post,
    ),
    Tool(
        name="list_calendar",
        description=("Show the content calendar: planned post slots with date and time (in the organisation's time "
                     "zone), channel, status, topic and a link to the post when one exists. Defaults to this week and "
                     "next, for every brand."),
        input_schema=_schema({
            "brand": BRAND_PROP,
            "from": {"type": "string", "format": "date", "description": "First day (ISO date). Default: this Monday."},
            "to": {"type": "string", "format": "date",
                   "description": "Day after the last one (ISO date, not included). Default: two weeks after from."},
            "limit": LIMIT_PROP,
        }),
        role="viewer", write=False, run=list_calendar,
    ),
    Tool(
        name="propose_week",
        description=("Ask content0 to plan a week of posts for a brand: it proposes a topic for each calendar slot, "
                     "which people then curate and produce in content0. Needs the admin role."),
        input_schema=_schema({
            "brand": BRAND_PROP,
            "week_start": {"type": "string", "format": "date",
                           "description": "The Monday the week starts (ISO date). Default: next week."},
        }),
        role="admin", write=True, run=propose_week,
    ),
    Tool(
        name="list_review_queue",
        description=("List the posts waiting for review, oldest first, with title, brand, format, channels, the brand "
                     "check results and a link. Optionally include posts where changes were requested."),
        input_schema=_schema({
            "brand": {"type": "string", "description": "Only this brand (id or name). Default: every brand."},
            "include_changes_requested": {"type": "boolean", "default": False,
                                          "description": "Also list posts sent back with changes requested."},
            "limit": LIMIT_PROP,
        }),
        role="viewer", write=False, run=list_review_queue,
    ),
    Tool(
        name="review_post",
        description=("Approve a post that is in review, or send it back with changes requested. Needs the admin role. "
                     "Approving a post whose brand checks failed needs a written reason (at least 10 characters) in "
                     "comment; requesting changes needs a comment saying what to change."),
        input_schema=_schema({
            "post_id": {"type": "string", "description": "The post's id (from list_review_queue)."},
            "decision": {"type": "string", "enum": list(DECISIONS)},
            "comment": {"type": "string", "maxLength": 2000,
                        "description": "What to change, or the reason for approving despite a failed check."},
        }, ["post_id", "decision"]),
        role="admin", write=True, run=review_post,
    ),
    Tool(
        name="get_ready_to_post_pack",
        description=("Get everything needed to publish an approved post by hand: per channel the exact caption, its "
                     "hashtags, the files to upload in order (download links; signing in to content0 is needed) and "
                     "posting notes, plus each channel's publishing status (scheduled, published with its live "
                     "link, or handed to Zernio)."),
        input_schema=_schema({"post_id": {"type": "string", "description": "The approved post's id."}}, ["post_id"]),
        role="viewer", write=False, run=get_ready_to_post_pack,
    ),
    Tool(
        name="publish_post",
        description=("Publish an approved post through Zernio, now or at a time: only on channels whose account "
                     "(LinkedIn company page, X, Instagram) is connected in content0 › Connections. With 'at' the "
                     "post is scheduled with Zernio and goes out even if content0 is down; without it, it goes out "
                     "now. Never posts twice. Channels not connected are posted by hand from the ready-to-post pack. "
                     "Needs the editor role."),
        input_schema=_schema({
            "post_id": {"type": "string", "description": "The approved post's id."},
            "channels": {"type": "array", "items": {"type": "string", "enum": list(CHANNELS)}, "minItems": 1,
                         "maxItems": 3, "uniqueItems": True,
                         "description": "Where to publish (default: every channel of the post connected through "
                                        "Zernio)."},
            "at": {"type": "string", "format": "date-time",
                   "description": "When to publish (ISO date and time with zone). Omit to publish now."},
        }, ["post_id"]),
        role="editor", write=True, run=publish_post,
    ),
]
TOOLS += [
    Tool(
        name="submit_post",
        description=("Put a finished post made elsewhere (for example in Claude) into content0: its files, caption and "
                     "channels, optionally a calendar slot or a time to publish. It becomes a draft post that goes "
                     "through review, approval and the ready-to-post pack like any other; content0 does not redraw "
                     "it but checks sizes and caption limits as warnings. Needs the editor role."),
        input_schema=_schema({
            "caption": {"type": "string", "minLength": 1, "maxLength": 10000,
                        "description": "The caption, hashtags included, used for every channel."},
            "assets": ASSETS_PROP,
            "brand": BRAND_PROP,
            "channels": {"type": "array", "items": {"type": "string", "enum": list(CHANNELS)}, "minItems": 1,
                         "maxItems": 3, "uniqueItems": True,
                         "description": "Where it will be posted (default LinkedIn, or the slot's channel)."},
            "title": {"type": "string", "maxLength": 300},
            "slot_id": {"type": "string", "description": "A calendar slot (from list_calendar) to put it on."},
            "publish_at": {"type": "string", "format": "date-time",
                           "description": "When to post it once approved (ISO date and time with zone)."},
        }, ["caption", "assets"]),
        role="editor", write=True, run=submit_post,
    ),
    Tool(
        name="attach_asset",
        description=("Add files to a post uploaded with submit_post (another slide, say), or replace its files with "
                     "replace=true. An approved post goes back to draft. Needs the editor role."),
        input_schema=_schema({
            "post_id": {"type": "string"},
            "assets": ASSETS_PROP,
            "replace": {"type": "boolean", "default": False},
        }, ["post_id", "assets"]),
        role="editor", write=True, run=attach_asset,
    ),
]
BY_NAME = {tool.name: tool for tool in TOOLS}
