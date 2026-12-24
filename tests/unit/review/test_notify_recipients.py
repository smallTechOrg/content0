"""``notify``: the default recipients of each kind (A71), explicit recipients, the actor never notified."""

from __future__ import annotations

from content0.contracts.review import CommentCreate
from content0.db.session import tenant_session
from content0.review import comments
from content0.review.notify import notify
from content0.tenancy.context import system_context
from tests.unit.posts.helpers import make_brand, seed_post
from tests.unit.review.helpers import all_notifications, notifications_of, seen


def _notify(ctx, kind, post_id, recipients=None) -> int:
    with tenant_session(ctx) as session:
        return notify(session, ctx, kind=kind, subject_type="post", subject_id=post_id, title="Something happened.",
                      body="A body.", recipients=recipients)


def test_submitted_goes_to_every_admin_seen_in_the_tenant_but_the_actor(alpha, wiring, jobs, make_ctx):
    head, other_admin = make_ctx("alpha", "admin", "head"), make_ctx("alpha", "admin", "head-2")
    editor, viewer = make_ctx("alpha", "editor", "ed-1"), make_ctx("alpha", "viewer", "vi-1")
    seen(head, other_admin, editor, viewer, make_ctx("beta", "admin", "beta-head"))
    post = seed_post(editor, wiring, make_brand(alpha, wiring))

    assert _notify(editor, "submitted", post.id) == 2
    assert sorted(all_notifications(alpha)) == [("head", "submitted"), ("head-2", "submitted")]
    assert _notify(head, "batch_proposed", post.id) == 1                     # the actor is left out
    assert all_notifications(make_ctx("beta")) == []                         # other tenants see nothing


def test_changes_requested_and_approved_go_to_the_author_only(alpha, wiring, jobs, make_ctx):
    editor = make_ctx("alpha", "editor", "ed-1")
    seen(alpha, editor)
    post = seed_post(editor, wiring, make_brand(alpha, wiring))

    assert _notify(alpha, "changes_requested", post.id) == 1
    assert _notify(alpha, "approved", post.id) == 1
    assert [row.kind for row in notifications_of(alpha, "ed-1")] == ["changes_requested", "approved"]
    row = notifications_of(alpha, "ed-1")[0]
    assert (row.actor_sub, row.actor_name, row.body, row.read_at) == (
        alpha.actor.sub, alpha.actor.name, "A body.", None)
    assert _notify(editor, "approved", post.id) == 0                         # an author approving their own post


def test_commented_goes_to_the_author_and_everyone_who_commented_before(alpha, wiring, jobs, make_ctx):
    author, first, second = (make_ctx("alpha", "editor", "author"), make_ctx("alpha", "viewer", "first"),
                             make_ctx("alpha", "viewer", "second"))
    post = seed_post(author, wiring, make_brand(alpha, wiring))

    comments.add_comment(first, post.id, CommentCreate(body="One"))
    comments.add_comment(first, post.id, CommentCreate(body="Two"))
    comments.add_comment(second, post.id, CommentCreate(body="Three"))
    comments.add_comment(author, post.id, CommentCreate(body="Four"))

    assert all_notifications(alpha) == [("author", "commented"), ("author", "commented"),
                                        ("author", "commented"), ("first", "commented"),
                                        ("first", "commented"), ("second", "commented")]


def test_explicit_recipients_are_deduplicated_and_never_include_the_actor_or_the_system(alpha, wiring, jobs):
    post = seed_post(alpha, wiring, make_brand(alpha, wiring))
    assert _notify(alpha, "approved", post.id, recipients=["a", "b", "a", alpha.actor.sub, "", "system"]) == 2
    assert sorted(sub for sub, _ in all_notifications(alpha)) == ["a", "b"]
    system = system_context("alpha")
    seed = seed_post(system, wiring, make_brand(alpha, wiring, "Second"))
    assert _notify(alpha, "approved", seed.id) == 0                          # made by the weekly run (A85)
