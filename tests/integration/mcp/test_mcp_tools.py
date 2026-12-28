"""Each tool's happy path (and its plain refusals) against seeded data; jobs are recorded, not run."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from content0.calendar import slots
from content0.contracts.calendar import SlotCreate
from content0.db.models import Job, Post
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext
from content0.tenancy.settings import local_today, week_start_of
from tests.integration.mcp.support import PUBLIC, Mcp, ok, refused
from tests.unit.posts.helpers import make_brand, seed_post


def test_list_brands(mcp: Mcp, smalltech: TenantContext) -> None:
    assert ok(mcp.call("list_brands")) == {"brands": [], "total": 0, "truncated": False}
    first = make_brand(smalltech, mcp.wiring, "Alpha Co")
    make_brand(smalltech, mcp.wiring, "Beta Draft", ready=False)
    result = ok(mcp.call("list_brands"))
    assert result["total"] == 2 and result["truncated"] is False
    alpha, draft = result["brands"]
    assert alpha == {"id": first, "name": "Alpha Co", "version": 1, "ready": True, "url": f"{PUBLIC}/brands/{first}"}
    assert draft["ready"] is False and draft["version"] is None
    limited = ok(mcp.call("list_brands", {"limit": 1}))
    assert len(limited["brands"]) == 1 and limited["truncated"] is True
    assert "limit must be" in refused(mcp.call("list_brands", {"limit": 0}))


def test_create_post(mcp: Mcp, smalltech: TenantContext) -> None:
    assert "no brand in content0 yet" in refused(mcp.call("create_post", {"topic": "Fewer meetings"}, role="editor"))
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    result = ok(mcp.call("create_post", {"topic": "Why fewer meetings ship faster", "creative_direction": "Bold, dark"},
                         role="editor", sub="u_editor"))
    post_id = result["post_id"]
    assert result["url"] == f"{PUBLIC}/posts/{post_id}"
    assert result["brand"] == "Smalltech" and result["status"] == "draft" and result["job_status"] == "succeeded"
    assert mcp.jobs.of("produce_post") == [{"post_ids": [post_id]}]
    with tenant_session(smalltech) as session:
        post = session.get(Post, post_id)
        assert (post.brand_id, post.channels, post.requested_format, post.created_by) == (
            brand_id, ["linkedin"], "auto", "u_editor")
        assert post.direction["notes"] == "Bold, dark"
        job = session.scalar(select(Job).where(Job.id == result["job_id"]))
        assert job.created_by_sub == "u_editor"

    carousel = ok(mcp.call("create_post", {"topic": "Five lessons", "channels": ["x", "instagram"],
                                           "format": "carousel", "brand": "smalltech"}, role="admin"))
    with tenant_session(smalltech) as session:
        post = session.get(Post, carousel["post_id"])
        assert (post.channels, post.format) == (["x", "instagram"], "carousel")

    assert "format must be one of" in refused(mcp.call("create_post", {"topic": "Ok topic", "format": "gif"},
                                                       role="editor"))
    assert "Unknown channel 'tiktok'" in refused(mcp.call("create_post", {"topic": "Ok topic", "channels": ["tiktok"]},
                                                          role="editor"))
    assert "topic is required" in refused(mcp.call("create_post", {"topic": "  "}, role="editor"))


def test_create_post_asks_which_brand(mcp: Mcp, smalltech: TenantContext) -> None:
    make_brand(smalltech, mcp.wiring, "First Brand")
    make_brand(smalltech, mcp.wiring, "Second Brand")
    message = refused(mcp.call("create_post", {"topic": "Fewer meetings"}, role="editor"))
    assert message == "Which brand? This organisation has several: First Brand, Second Brand."


def test_create_post_on_a_brand_that_is_not_ready(mcp: Mcp, smalltech: TenantContext) -> None:
    make_brand(smalltech, mcp.wiring, "Draft Brand", ready=False)
    message = refused(mcp.call("create_post", {"topic": "Fewer meetings"}, role="editor"))
    assert "not ready" in message.lower() or "version" in message.lower()


def test_list_calendar(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    monday = week_start_of(local_today(smalltech))
    slot_day = monday + dt.timedelta(days=2)
    post = seed_post(smalltech, mcp.wiring, brand_id, status="in_review")
    slot = slots.create_slot(smalltech, SlotCreate(brand_id=brand_id, date=slot_day, time="09:30", channel="linkedin",
                                                   topic="Fewer meetings, more shipping"))
    from content0.contracts.calendar import SlotUpdate

    slots.update_slot(smalltech, slot.id, SlotUpdate(post_id=post.id))
    slots.create_slot(smalltech, SlotCreate(brand_id=brand_id, date=monday + dt.timedelta(days=20), time="10:00",
                                            channel="x", topic="Later on"))
    result = ok(mcp.call("list_calendar"))
    assert result["from"] == monday.isoformat()
    assert result["to"] == (monday + dt.timedelta(days=14)).isoformat()
    assert result["total"] == 1 and result["truncated"] is False
    item = result["slots"][0]
    assert item["date"] == slot_day.isoformat() and item["time"] == "09:30"
    assert item["starts_at"].endswith("Z")
    assert (item["channel"], item["topic"], item["brand"]) == ("linkedin", "Fewer meetings, more shipping", "Smalltech")
    assert item["post_status"] == "in_review"
    assert item["url"] == f"{PUBLIC}/posts/{post.id}"

    later = ok(mcp.call("list_calendar", {"brand": "Smalltech", "from": monday.isoformat(),
                                          "to": (monday + dt.timedelta(days=28)).isoformat()}))
    assert later["total"] == 2
    assert later["slots"][1]["url"] == f"{PUBLIC}/calendar?date={(monday + dt.timedelta(days=20)).isoformat()}"
    assert "to must be after from" in refused(mcp.call("list_calendar", {"from": "2027-01-10", "to": "2027-01-10"}))
    assert "at most 62 days" in refused(mcp.call("list_calendar", {"from": "2027-01-01", "to": "2027-06-01"}))
    assert "must be a date" in refused(mcp.call("list_calendar", {"from": "next week"}))


def test_propose_week(mcp: Mcp, smalltech: TenantContext) -> None:
    make_brand(smalltech, mcp.wiring, "Smalltech")
    result = ok(mcp.call("propose_week", {}, role="admin"))
    week = dt.date.fromisoformat(result["week_start"])
    assert week.weekday() == 0 and week > local_today(smalltech)
    assert result["batch_id"] and result["job_id"]
    assert result["url"] == f"{PUBLIC}/calendar?tab=batch&date={week.isoformat()}"
    assert mcp.jobs.of("weekly_batch") == [{"batch_id": result["batch_id"]}]
    assert "must be a Monday" in refused(mcp.call("propose_week", {"week_start": "2027-03-17"}, role="admin"))


def test_list_review_queue(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    first = seed_post(smalltech, mcp.wiring, brand_id, status="in_review", title="First in")
    failing = seed_post(smalltech, mcp.wiring, brand_id, status="in_review", title="Second in", passed=False)
    sent_back = seed_post(smalltech, mcp.wiring, brand_id, status="changes_requested", title="Sent back")
    seed_post(smalltech, mcp.wiring, brand_id, status="draft", title="Not yet")

    result = ok(mcp.call("list_review_queue"))
    assert result["total"] == 2 and result["url"] == f"{PUBLIC}/review"
    assert [item["post_id"] for item in result["posts"]] == [first.id, failing.id]
    top = result["posts"][0]
    assert (top["title"], top["brand"], top["format"], top["channels"], top["status"]) == (
        "First in", "Smalltech", "image", ["linkedin", "x"], "in_review")
    assert top["checks"] == "all brand checks pass"
    assert result["posts"][1]["checks"].startswith("brand checks: ") and "failed" in result["posts"][1]["checks"]
    assert top["url"] == f"{PUBLIC}/posts/{first.id}"

    both = ok(mcp.call("list_review_queue", {"include_changes_requested": True, "brand": brand_id}))
    assert both["total"] == 3 and sent_back.id in [item["post_id"] for item in both["posts"]]
    assert ok(mcp.call("list_review_queue", {"limit": 1}))["truncated"] is True


def test_review_post(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    clean = seed_post(smalltech, mcp.wiring, brand_id, status="in_review")
    failing = seed_post(smalltech, mcp.wiring, brand_id, status="in_review", passed=False)
    other = seed_post(smalltech, mcp.wiring, brand_id, status="in_review")

    approved = ok(mcp.call("review_post", {"post_id": clean.id, "decision": "approve"}, role="admin", sub="u_head"))
    assert approved["status"] == "approved" and approved["url"] == f"{PUBLIC}/posts/{clean.id}"
    with tenant_session(smalltech) as session:
        assert session.get(Post, clean.id).approved_by == "u_head"

    # A14: a failed check needs a written reason
    assert "Give a reason" in refused(mcp.call("review_post", {"post_id": failing.id, "decision": "approve"},
                                               role="admin"))
    assert "Give a reason" in refused(mcp.call("review_post", {"post_id": failing.id, "decision": "approve",
                                                               "comment": "fine"}, role="admin"))
    overridden = ok(mcp.call("review_post", {"post_id": failing.id, "decision": "approve",
                                             "comment": "The word count is right for this audience."}, role="admin"))
    assert overridden["status"] == "approved"
    with tenant_session(smalltech) as session:
        assert session.get(Post, failing.id).override_reason == "The word count is right for this audience."

    assert "Say what should change" in refused(mcp.call("review_post", {"post_id": other.id,
                                                                        "decision": "request_changes"}, role="admin"))
    changed = ok(mcp.call("review_post", {"post_id": other.id, "decision": "request_changes",
                                          "comment": "Use the customer quote in the headline."}, role="admin"))
    assert changed["status"] == "changes_requested"
    assert "only on a post that is in review" in refused(mcp.call(
        "review_post", {"post_id": other.id, "decision": "request_changes", "comment": "Again please."}, role="admin"))
    assert "does not exist" in refused(mcp.call("review_post", {"post_id": "pst_missing", "decision": "approve"},
                                                role="admin"))


def test_get_ready_to_post_pack(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    approved = seed_post(smalltech, mcp.wiring, brand_id, status="approved",
                         captions={"linkedin": "Fewer meetings. #Focus #DeepWork", "x": "Ship more. #Focus"})
    draft = seed_post(smalltech, mcp.wiring, brand_id, status="draft")

    pack = ok(mcp.call("get_ready_to_post_pack", {"post_id": approved.id}))
    assert pack["url"] == f"{PUBLIC}/posts/{approved.id}"
    assert pack["zip_url"] == f"{PUBLIC}/api/posts/{approved.id}/pack.zip"
    assert pack["approved_at"].endswith("Z")
    linkedin, x = pack["channels"]
    assert linkedin["channel"] == "linkedin" and linkedin["caption"] == "Fewer meetings. #Focus #DeepWork"
    assert linkedin["hashtags"] == ["#Focus", "#DeepWork"] and x["hashtags"] == ["#Focus"]
    assert linkedin["size"] == "1080x1350"
    assert linkedin["files"] and all(
        item["url"].startswith(f"{PUBLIC}/api/files/") and item["url"].endswith("?download=1")
        for item in linkedin["files"])
    assert isinstance(linkedin["notes"], list)

    assert refused(mcp.call("get_ready_to_post_pack", {"post_id": draft.id})) == (
        "Approve this post to get its ready-to-post pack.")


# ---------------------------------------------------------------------- P4-U: submit_post, attach_asset
def _png_b64(width: int = 1080, height: int = 1080, colour: str = "#336699") -> str:
    import base64
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


def test_submit_post_and_attach_asset(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring, "Smalltech")
    args = {"caption": "Made in Claude. #AI", "assets": [{"base64": _png_b64(), "filename": "card.png"}],
            "channels": ["linkedin", "x"], "publish_at": "2030-01-02T09:00:00Z"}

    assert "needs the editor role" in refused(mcp.call("submit_post", args, role="viewer"))
    result = ok(mcp.call("submit_post", args, role="editor", sub="u_editor"))

    post_id = result["post_id"]
    assert (result["format"], result["status"], result["url"]) == ("image", "draft", f"{PUBLIC}/posts/{post_id}")
    assert mcp.jobs.of("render_post") == [] and mcp.jobs.of("produce_post") == []
    with tenant_session(smalltech) as session:
        post = session.get(Post, post_id)
        assert post.created_by == "u_editor" and post.channels == ["linkedin", "x"]
        assert post.upload["publish_at"].startswith("2030-01-02T09:00")

    grown = ok(mcp.call("attach_asset", {"post_id": post_id, "assets": [{"base64": _png_b64(colour="#000000")}]},
                        role="editor"))
    assert grown["format"] == "carousel"
    assert "base64 could not be decoded" in refused(mcp.call("submit_post", {**args, "assets": [{"base64": "@@"}]},
                                                             role="editor"))
    assert "url or base64" in refused(mcp.call("submit_post", {**args, "assets": [{}]}, role="editor"))
    blocked = refused(mcp.call("submit_post", {**args, "assets": [{"url": "http://127.0.0.1/card.png"}]},
                               role="editor"))
    assert blocked                                           # private addresses are never fetched
    assert "Only an uploaded post" in refused(mcp.call("attach_asset", {
        "post_id": seed_post(smalltech, mcp.wiring, brand_id).id, "assets": [{"base64": _png_b64()}]},
        role="editor"))
