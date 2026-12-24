"""X-Zer0-Identity on every ``tools/call``: missing, invalid, wrong tenant, not configured, ``act``, roles, and two
tenants that never see each other's data."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import select

from content0.config import reset_settings
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.tenancy.context import TenantContext
from tests.fakes.fake_zer0 import rsa_key
from tests.integration.mcp.support import TOKEN, Mcp, admin_of, ok, refused
from tests.unit.posts.helpers import make_brand, seed_post


def test_identity_missing_is_refused(mcp: Mcp) -> None:
    assert "no Zer0 identity" in refused(mcp.call("list_brands", identity=None))
    assert "no Zer0 identity" in refused(mcp.call("list_brands", identity="  "))


@pytest.mark.parametrize("claims, reason", [
    ({"key": rsa_key(3)}, "signature is not valid"),
    ({"exp": int(time.time()) - 200, "iat": int(time.time()) - 400}, "has expired"),
    ({"aud": "sales0"}, "meant for another agent"),
    ({"iss": "https://evil.test"}, "not issued"),
])
def test_invalid_identity_is_refused(mcp: Mcp, claims: dict, reason: str) -> None:
    token = mcp.zer0.mint(roles=["admin"], **claims)
    message = refused(mcp.call("list_brands", identity=token))
    assert "could not be verified" in message and reason in message
    assert token not in message


def test_tenant_not_served_is_refused(mcp: Mcp) -> None:
    assert refused(mcp.call("list_brands", tenant="other-co")).startswith("content0 does not serve your organisation")


def test_issuer_not_configured_is_refused(mcp: Mcp, monkeypatch: pytest.MonkeyPatch) -> None:
    token = mcp.zer0.mint(roles=["admin"])
    monkeypatch.delenv("CONTENT0_ZER0_ISSUER")
    reset_settings()
    assert "CONTENT0_ZER0_ISSUER is not set" in refused(mcp.call("list_brands", identity=token))


def test_agent_to_agent_identity_is_refused(mcp: Mcp) -> None:
    message = refused(mcp.call("list_brands", role="admin", act={"sub": "sales0"}))
    assert "another agent" in message


def test_no_role_on_content0_is_refused(mcp: Mcp) -> None:
    token = mcp.zer0.mint(roles=[])
    assert "don't have access to content0" in refused(mcp.call("list_brands", identity=token))


def test_viewer_cannot_create_and_editor_cannot_review(mcp: Mcp, smalltech: TenantContext) -> None:
    brand_id = make_brand(smalltech, mcp.wiring)
    post = seed_post(smalltech, mcp.wiring, brand_id, status="in_review")
    message = refused(mcp.call("create_post", {"topic": "Why fewer meetings ship faster"}, role="viewer"))
    assert "needs the editor role" in message and "you are a viewer" in message
    message = refused(mcp.call("review_post", {"post_id": post.id, "decision": "approve"}, role="editor"))
    assert "needs the admin role" in message and "you are an editor" in message
    assert refused(mcp.call("propose_week", {}, role="editor")).startswith("Planning the week needs the admin role")
    assert mcp.jobs.calls == []


def test_the_person_is_remembered(mcp: Mcp) -> None:
    ok(mcp.call("list_brands", role="editor", sub="u_priya", email="Priya@Smalltech.in", name="Priya Rao"))
    with tenant_session(admin_of("smalltech")) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == "u_priya"))
        assert user is not None
        assert (user.email, user.name, user.role) == ("priya@smalltech.in", "Priya Rao", "editor")


def test_another_tenant_sees_nothing_and_acts_on_nothing(mcp: Mcp, smalltech: TenantContext,
                                                         beta_co: TenantContext) -> None:
    small_brand = make_brand(smalltech, mcp.wiring, "Smalltech Secret")
    in_review = seed_post(smalltech, mcp.wiring, small_brand, status="in_review")
    approved = seed_post(smalltech, mcp.wiring, small_brand, status="approved")
    make_brand(beta_co, mcp.wiring, "Beta Brand")

    as_beta = {"role": "admin", "tenant": "beta-co", "sub": "u_beta"}
    brands = ok(mcp.call("list_brands", **as_beta))
    assert [brand["name"] for brand in brands["brands"]] == ["Beta Brand"]
    assert ok(mcp.call("list_review_queue", {"include_changes_requested": True}, **as_beta))["posts"] == []
    calendar = ok(mcp.call("list_calendar", **as_beta))
    assert all(slot["brand"] == "Beta Brand" for slot in calendar["slots"])

    assert "does not exist" in refused(mcp.call("get_ready_to_post_pack", {"post_id": approved.id}, **as_beta))
    assert "does not exist" in refused(mcp.call("review_post", {"post_id": in_review.id, "decision": "approve"},
                                                **as_beta))
    message = refused(mcp.call("review_post", {"post_id": in_review.id, "decision": "request_changes",
                                               "comment": "Make the headline shorter."}, **as_beta))
    assert "does not exist" in message
    assert "No brand called 'Smalltech Secret'" in refused(
        mcp.call("create_post", {"topic": "A topic", "brand": "Smalltech Secret"}, **as_beta))
    assert "No brand called" in refused(mcp.call("create_post", {"topic": "A topic", "brand": small_brand}, **as_beta))

    # smalltech still sees its own
    assert ok(mcp.call("list_review_queue"))["total"] == 1


def test_tokens_are_never_logged(mcp: Mcp, capsys: pytest.CaptureFixture[str]) -> None:
    bad = mcp.zer0.mint(roles=["admin"], aud="sales0")
    good = mcp.zer0.mint(roles=["viewer"])
    refused(mcp.call("list_brands", identity=bad))
    refused(mcp.call("create_post", {"topic": "Fewer meetings"}, identity=good))
    mcp.rpc("ping", token="wrong-token")
    captured = capsys.readouterr()
    logs = captured.out + captured.err
    assert "mcp_tool_call" in logs and "refused_role_editor" in logs
    for secret in (bad, good, TOKEN, "wrong-token"):
        assert secret not in logs
