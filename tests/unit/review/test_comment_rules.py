"""Comment anchors (A64), threads, resolving and listing through the service."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from content0.contracts.review import CommentAnchor, CommentCreate
from content0.errors import Forbidden, NotFound, ValidationFailed
from content0.review import comments
from tests.unit.posts.helpers import make_brand, seed_post


def _add(ctx, post_id, body="Looks good", **anchor):
    payload = CommentCreate(body=body, anchor=CommentAnchor(**anchor) if anchor else CommentAnchor(kind="post"))
    return comments.add_comment(ctx, post_id, payload)


def test_anchors_name_a_caption_or_slide_of_this_post(alpha, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    carousel = seed_post(alpha, wiring, brand_id, kind="carousel", slides=3, channels=("linkedin",))
    other = seed_post(alpha, wiring, brand_id)

    on_caption = _add(alpha, carousel.id, kind="caption", channel="linkedin")
    on_slide = _add(alpha, carousel.id, kind="slide", asset_id=carousel.asset_id, slide_index=2)
    assert on_caption.anchor.model_dump(exclude_none=True) == {"kind": "caption", "channel": "linkedin"}
    assert (on_slide.anchor.asset_id, on_slide.anchor.slide_index, on_slide.revision) == (carousel.asset_id, 2, 1)

    for anchor in ({"kind": "caption", "channel": "x"},
                   {"kind": "slide", "asset_id": other.asset_id, "slide_index": 0},
                   {"kind": "slide", "asset_id": "as_missing", "slide_index": 0},
                   {"kind": "slide", "asset_id": carousel.asset_id, "slide_index": 3}):
        with pytest.raises(ValidationFailed):
            _add(alpha, carousel.id, **anchor)
    with pytest.raises(ValidationError):
        CommentAnchor(kind="caption")
    with pytest.raises(ValidationFailed):
        _add(alpha, carousel.id, body="   \n ")


def test_replies_stay_one_level_deep_and_list_after_their_thread(alpha, wiring, jobs, make_ctx):
    post = seed_post(alpha, wiring, make_brand(alpha, wiring))
    first = _add(alpha, post.id, "First thread")
    second = _add(alpha, post.id, "Second thread")
    reply = comments.add_comment(alpha, post.id, CommentCreate(body="A reply", parent_id=first.id))
    deeper = comments.add_comment(alpha, post.id, CommentCreate(body="A reply to the reply", parent_id=reply.id))

    assert deeper.parent_id == first.id
    items, total = comments.list_comments(alpha, post.id)
    assert [item.body for item in items] == ["First thread", "A reply", "A reply to the reply", "Second thread"]
    assert total == 4

    with pytest.raises(Forbidden):
        comments.resolve_comment(make_ctx("alpha", "viewer"), first.id)
    resolved = comments.resolve_comment(make_ctx("alpha", "editor", "ed-1"), first.id)
    assert resolved.resolved and resolved.resolved_by == "ed-1" and resolved.resolved_at is not None
    open_items, _ = comments.list_comments(alpha, post.id, include_resolved=False)
    assert [item.id for item in open_items] == [second.id]
    reopened = comments.resolve_comment(alpha, first.id, resolved=False)
    assert not reopened.resolved and reopened.resolved_by is None


def test_a_reply_to_another_posts_comment_and_unknown_ids_are_refused(alpha, beta, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    one, two = seed_post(alpha, wiring, brand_id), seed_post(alpha, wiring, brand_id)
    on_two = _add(alpha, two.id)
    with pytest.raises(ValidationFailed):
        comments.add_comment(alpha, one.id, CommentCreate(body="Wrong thread", parent_id=on_two.id))
    with pytest.raises(NotFound):
        comments.resolve_comment(beta, on_two.id)
    with pytest.raises(NotFound):
        comments.list_comments(beta, one.id)
    with pytest.raises(NotFound):
        _add(beta, one.id)
