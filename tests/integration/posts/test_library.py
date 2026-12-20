"""GET /api/posts: filters, search and paging."""

from __future__ import annotations

from datetime import timedelta

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from tests.unit.posts.helpers import make_brand, running_job, seed_post


def _ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["data"]["items"]]


def _library(alpha, wiring):
    """Four posts of two brands, created a minute apart (oldest first)."""
    brand = make_brand(alpha, wiring)
    other = make_brand(alpha, wiring, name="Other Co")
    posts = [
        seed_post(alpha, wiring, brand, title="Fewer meetings", topic="Why 42% ship faster",
                  channels=("linkedin", "x")),
        seed_post(alpha, wiring, brand, kind="carousel", title="Five steps to focus", status="in_review",
                  channels=("instagram",), captions={"instagram": "Deep work beats 100%_busy days. #Focus"}),
        seed_post(alpha, wiring, other, kind="video", title="Launch week", status="approved", passed=False,
                  channels=("x",), topic="Our launch in numbers"),
        seed_post(alpha, wiring, other, title="Pricing update", channels=("linkedin",),
                  captions={"linkedin": "New pricing from January."}),
    ]
    with tenant_session(alpha) as session:
        for age, seeded in enumerate(reversed(posts)):
            session.get(models.Post, seeded.id).created_at = utc_now() - timedelta(minutes=age)
    return brand, other, posts


def test_the_library_lists_posts_newest_first_with_their_summary(alpha, wiring, jobs, client_as):
    _, other, posts = _library(alpha, wiring)
    running_job(alpha, posts[3].id)

    response = client_as(alpha).get("/api/posts")

    assert _ids(response) == [p.id for p in reversed(posts)]
    data = response.json()["data"]
    assert data["total"] == 4
    newest, video = data["items"][0], data["items"][1]
    assert set(newest) == {"id", "brand_id", "brand_name", "title", "topic", "format", "channels", "status",
                           "thumbnail", "preflight", "flags_count", "working", "created_at", "updated_at"}
    assert (newest["brand_id"], newest["brand_name"], newest["working"]) == (other, "Other Co", True)
    assert newest["preflight"] == {"passed": True, "failed": 0, "warned": 0}
    assert newest["thumbnail"]["mime"] == "image/png"
    assert (video["format"], video["status"], video["working"]) == ("video", "approved", False)
    assert video["preflight"] == {"passed": False, "failed": 1, "warned": 0}


def test_filters_narrow_the_library(alpha, wiring, jobs, client_as):
    brand, other, posts = _library(alpha, wiring)
    api = client_as(alpha)

    assert _ids(api.get(f"/api/posts?brand_id={brand}")) == [posts[1].id, posts[0].id]
    assert _ids(api.get("/api/posts?status=in_review")) == [posts[1].id]
    assert _ids(api.get("/api/posts?status=draft")) == [posts[3].id, posts[0].id]
    assert _ids(api.get("/api/posts?channel=x")) == [posts[2].id, posts[0].id]
    assert _ids(api.get("/api/posts?channel=linkedin")) == [posts[3].id, posts[0].id]
    assert _ids(api.get("/api/posts?format=carousel")) == [posts[1].id]
    assert _ids(api.get(f"/api/posts?brand_id={other}&channel=x&format=video&status=approved")) == [posts[2].id]
    assert _ids(api.get(f"/api/posts?brand_id={brand}&status=approved")) == []
    assert api.get("/api/posts?brand_id=br_missing").json()["data"] == {"items": [], "total": 0}


def test_search_reads_title_topic_and_captions_and_takes_the_words_literally(alpha, wiring, jobs, client_as):
    _, _, posts = _library(alpha, wiring)
    api = client_as(alpha)

    assert _ids(api.get("/api/posts", params={"q": "LAUNCH"})) == [posts[2].id]            # title and topic
    assert _ids(api.get("/api/posts", params={"q": "42% ship"})) == [posts[0].id]          # topic
    assert _ids(api.get("/api/posts", params={"q": "january"})) == [posts[3].id]           # caption
    assert _ids(api.get("/api/posts", params={"q": "100%_busy"})) == [posts[1].id]
    assert _ids(api.get("/api/posts", params={"q": "100%xbusy"})) == []
    assert _ids(api.get("/api/posts", params={"q": "%"})) == [posts[3].id, posts[1].id, posts[0].id]   # literal
    assert _ids(api.get("/api/posts", params={"q": "_"})) == [posts[1].id]
    assert _ids(api.get("/api/posts", params={"q": "' OR 1=1 --"})) == []
    assert _ids(api.get("/api/posts", params={"q": "   "})) == [p.id for p in reversed(posts)]
    assert _ids(api.get("/api/posts", params={"q": "focus", "channel": "instagram"})) == [posts[1].id]


def test_paging_returns_the_total_and_the_requested_window(alpha, wiring, jobs, client_as):
    _, _, posts = _library(alpha, wiring)
    api = client_as(alpha)

    page = api.get("/api/posts?limit=2&offset=1")

    assert _ids(page) == [posts[2].id, posts[1].id] and page.json()["data"]["total"] == 4
    assert _ids(api.get("/api/posts?limit=2&offset=4")) == []
    for bad in ("limit=0", "limit=51", "offset=-1", "status=published", "channel=mastodon", "format=auto"):
        response = api.get(f"/api/posts?{bad}")
        assert response.status_code == 422, bad
        assert response.json()["error"]["code"] == "validation_error"


def test_an_empty_library_is_an_empty_list(alpha, wiring, client_as):
    assert client_as(alpha).get("/api/posts").json()["data"] == {"items": [], "total": 0}
