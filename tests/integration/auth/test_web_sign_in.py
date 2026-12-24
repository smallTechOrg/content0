"""Web sign-in through Zer0 (identity.md B and "Testing without Zer0"; P3-C): the whole browser round trip against
the fake issuer, every way it can fail, the session cookie, roles, tenants and logout."""

from __future__ import annotations

import html
import time
from collections.abc import Callable
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from content0.auth import session as web_session
from content0.auth import zer0
from content0.auth.delegations import delegation_for
from content0.config import Settings, check_startup, get_settings
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.errors import ConfigError
from content0.tenancy.context import Actor, TenantContext
from tests.fakes.fake_zer0 import TENANT, FakeZer0, rsa_key, sign_in, sub_for

Browser = Callable[[], TestClient]
EMAIL = "priya@smalltech.in"


def start(client: TestClient, next_: str = "/library") -> str:
    r = client.get("/auth/zer0/start", params={"next": next_}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def callback_path(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


def assert_refused(response, status: int, words: str) -> None:  # type: ignore[no-untyped-def]
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("text/html")
    assert words in html.unescape(response.text)
    assert "Sign in again" in response.text and "/auth/zer0/start" in response.text
    assert "Traceback" not in response.text and "eyJ" not in response.text     # no stack trace, no token
    assert web_session.COOKIE not in response.cookies


def unauthenticated(client: TestClient) -> None:
    r = client.get("/api/session")
    assert r.status_code == 401
    error = r.json()["error"]
    assert error["code"] == "unauthenticated"
    assert error["details"] == {"login_url": "/auth/zer0/start"}


# ---------------------------------------------------------------------------- happy path
def test_sign_in_starts_a_session_remembers_the_person_and_keeps_a_delegation(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    unauthenticated(client)
    location = start(client, "/library?brand=br_1")
    q = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
    assert q["client_id"] == "content0" and q["scope"] == "openid email profile"
    assert q["code_challenge_method"] == "S256" and q["prompt"] == "select_account"
    assert q["redirect_uri"] == "http://testserver/auth/zer0/callback"
    assert "tenant" not in q                                   # content0 serves several tenants

    r = client.get(callback_path(fake.authorize(location, sub=sub_for(EMAIL), email=EMAIL, name="Priya Rao",
                                                roles=["editor"])), follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/library?brand=br_1"
    cookie = r.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookie if c.startswith(f"{web_session.COOKIE}="))
    assert "HttpOnly" in session_cookie and "samesite=lax" in session_cookie.lower()
    assert "Secure" not in session_cookie                     # http public URL, CONTENT0_COOKIE_SECURE off
    assert any(c.startswith("content0_zer0_pending=") and "Max-Age=0" in c for c in cookie)   # cleared

    data = client.get("/api/session").json()["data"]
    assert data["mode"] == "zer0" and data["tenant"] == TENANT and data["role"] == "editor"
    assert data["user"] == {"sub": sub_for(EMAIL), "email": EMAIL, "name": "Priya Rao"}

    ctx = TenantContext(tenant=TENANT, actor=Actor(sub=sub_for(EMAIL), email=EMAIL, name="Priya Rao"),
                        role="editor", source="web")
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == sub_for(EMAIL)))
        assert user is not None and (user.email, user.name, user.role) == (EMAIL, "Priya Rao", "editor")
        assert user.delegation_enc and "z0d_" not in user.delegation_enc       # encrypted at rest
    delegation = delegation_for(ctx, get_settings())
    assert delegation is not None and delegation in fake.delegations
    exchange = next(request["form"] for request in fake.token_requests
                    if request["form"].get("requested_token_type", "").endswith(":delegation"))
    assert exchange["subject_token_type"] == "urn:ietf:params:oauth:token-type:jwt"
    assert exchange["requested_token_type"] == "urn:zer0:params:oauth:token-type:delegation"


def test_a_failed_delegation_never_blocks_the_sign_in(fake: FakeZer0, browser: Browser,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    original = fake._exchange
    monkeypatch.setattr(fake, "_exchange", lambda form: fake._refuse("invalid_grant", "No."))
    client = browser()
    assert sign_in(client, fake, EMAIL).status_code == 303
    assert client.get("/api/session").json()["data"]["mode"] == "zer0"
    ctx = TenantContext(tenant=TENANT, actor=Actor(sub=sub_for(EMAIL), email=EMAIL, name="Priya"),
                        role="editor", source="web")
    assert delegation_for(ctx, get_settings()) is None
    monkeypatch.setattr(fake, "_exchange", original)


# ---------------------------------------------------------------------------- the callback refuses
def test_state_mismatch_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    parts = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    r = client.get(f"{parts.path}?{urlencode({'code': q['code'], 'state': 'not-the-state'})}", follow_redirects=False)
    assert_refused(r, 400, "took too long or was started in another tab")
    unauthenticated(client)


def test_a_missing_pending_cookie_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    client.cookies.clear()
    assert_refused(client.get(callback_path(url), follow_redirects=False), 400, "Sign in again")
    other = browser()                       # the answer arriving in another browser is refused too
    assert_refused(other.get(callback_path(fake.authorize(start(client)))), 400, "Sign in again")


def test_a_tampered_pending_cookie_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    client.cookies.set("content0_zer0_pending", "gAAAAAnot-a-real-value", path="/auth/zer0")
    assert_refused(client.get(callback_path(url), follow_redirects=False), 400, "Sign in again")


def test_nonce_mismatch_is_refused(fake: FakeZer0, browser: Browser) -> None:
    fake.id_token_overrides = {"nonce": "another-sign-in"}
    client = browser()
    r = client.get(callback_path(fake.authorize(start(client))), follow_redirects=False)
    assert_refused(r, 400, "nonce mismatch")


def test_a_pkce_failure_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    for grant in fake.codes.values():
        grant["code_challenge"] = "not-the-challenge"
    r = client.get(callback_path(url), follow_redirects=False)
    assert_refused(r, 502, "did not accept the sign-in code")
    assert fake.token_requests[-1]["form"]["code_verifier"]


def test_a_code_exchange_failure_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    fake.token_status = 500
    assert_refused(client.get(callback_path(url), follow_redirects=False), 502, "Sign in again")


def test_zer0_saying_no_is_refused_plainly(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    location = start(client)
    q = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
    r = client.get(f"/auth/zer0/callback?{urlencode({'error': 'access_denied', 'state': q['state']})}")
    assert_refused(r, 403, "you may not have access to content0")


@pytest.mark.parametrize(("override", "words"), [
    ({"aud": "sales0"}, "meant for another agent"),
    ({"iss": "https://evil.test"}, "not issued by this deployment"),
    ({"iat": int(time.time()) - 1300, "exp": int(time.time()) - 700}, "expired"),
])
def test_bad_id_token_claims_are_refused(fake: FakeZer0, browser: Browser, override: dict, words: str) -> None:
    fake.id_token_overrides = override
    client = browser()
    r = client.get(callback_path(fake.authorize(start(client))), follow_redirects=False)
    assert_refused(r, 400, words)
    unauthenticated(client)


def test_a_bad_signature_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    fake.signing_key = rsa_key(3)                      # signs with a key that is not the published "k1"
    assert_refused(client.get(callback_path(url), follow_redirects=False), 400, "signature is not valid")


def test_an_unknown_kid_refetches_the_keys_once_after_rotation(fake: FakeZer0, browser: Browser) -> None:
    assert sign_in(browser(), fake, EMAIL).status_code == 303
    verifier = zer0.get_client(get_settings())
    assert verifier._last_unknown_kid_refetch is None and set(verifier._keys) == {"k1"}
    fake.rotate("k2")
    second = browser()
    assert sign_in(second, fake, "arun@smalltech.in").status_code == 303
    assert verifier._last_unknown_kid_refetch is not None and set(verifier._keys) == {"k1", "k2"}
    assert second.get("/api/session").json()["data"]["user"]["email"] == "arun@smalltech.in"


def test_a_key_zer0_does_not_publish_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client))
    fake.kid, fake.signing_key = "k9", rsa_key(3)       # never published
    assert_refused(client.get(callback_path(url), follow_redirects=False), 400, "key Zer0 does not publish")


def test_a_tenant_this_content0_does_not_serve_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    r = sign_in(client, fake, "sam@other.co", tenant="other-co")
    assert_refused(r, 403, "does not serve")
    unauthenticated(client)


def test_a_person_with_no_role_for_content0_is_refused(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    url = fake.authorize(start(client), sub=sub_for(EMAIL), email=EMAIL, roles=[])
    r = client.get(callback_path(url), follow_redirects=False)
    assert_refused(r, 403, f"You don't have access to content0 in {TENANT}. Ask a Zer0 admin.")
    unauthenticated(client)


# ---------------------------------------------------------------------------- roles and tenants
def test_a_viewer_cannot_create_a_post_and_an_editor_cannot_approve(fake: FakeZer0, browser: Browser) -> None:
    viewer = browser()
    sign_in(viewer, fake, "vera@smalltech.in", role="viewer")
    assert viewer.get("/api/brands").status_code == 200
    r = viewer.post("/api/posts", json={"brand_id": "br_x", "topic": "Our new office", "channels": ["linkedin"],
                                        "format": "image"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert viewer.post("/api/brands", json={"name": "Nope"}).status_code == 403

    editor = browser()
    sign_in(editor, fake, "eddie@smalltech.in", role="editor")
    assert editor.post("/api/brands", json={"name": "Smalltech"}).status_code == 201
    r = editor.post("/api/review/bulk-approve", json={"post_ids": ["po_x"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


def test_two_tenants_signed_in_as_two_people_cannot_see_each_others_brands(fake: FakeZer0, browser: Browser) -> None:
    priya, bea = browser(), browser()
    sign_in(priya, fake, EMAIL, role="admin")
    sign_in(bea, fake, "bea@beta.co", role="admin", tenant="beta-co")
    mine = priya.post("/api/brands", json={"name": "Smalltech"}).json()["data"]["id"]
    theirs = bea.post("/api/brands", json={"name": "Beta"}).json()["data"]["id"]
    assert [b["id"] for b in priya.get("/api/brands").json()["data"]["items"]] == [mine]
    assert [b["id"] for b in bea.get("/api/brands").json()["data"]["items"]] == [theirs]
    assert bea.get(f"/api/brands/{mine}").status_code == 404
    assert priya.get(f"/api/brands/{theirs}").status_code == 404
    assert bea.get("/api/session").json()["data"]["tenant"] == "beta-co"


# ---------------------------------------------------------------------------- the session cookie
def test_a_tampered_session_cookie_is_401_with_the_sign_in_address(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL)
    value = client.cookies.get(web_session.COOKIE)
    assert value
    client.cookies.clear()
    client.cookies.set(web_session.COOKIE, value[:-6] + ("AAAAAA" if not value.endswith("AAAAAA") else "BBBBBB"))
    unauthenticated(client)
    client.cookies.clear()
    client.cookies.set(web_session.COOKIE, "not-a-session")
    unauthenticated(client)


def test_an_expired_session_cookie_is_401(fake: FakeZer0, browser: Browser) -> None:
    settings = get_settings()
    ctx = TenantContext(tenant=TENANT, actor=Actor(sub="u_1", email=EMAIL, name="Priya"), role="admin", source="web")
    client = browser()
    client.cookies.set(web_session.COOKIE, web_session.encode(settings, ctx))
    assert client.get("/api/session").status_code == 200                       # a valid one works
    client.cookies.clear()
    stale = time.time() - settings.session_hours * 3600 - 10
    client.cookies.set(web_session.COOKIE, web_session.encode(settings, ctx, now=stale))
    unauthenticated(client)


def test_a_session_for_a_tenant_no_longer_served_or_sealed_for_another_purpose_is_401(
        fake: FakeZer0, browser: Browser) -> None:
    from content0.auth.crypto import fernet

    settings = get_settings()
    client = browser()
    ctx = TenantContext(tenant="gone-co", actor=Actor(sub="u_1", email="", name=""), role="admin", source="web")
    client.cookies.set(web_session.COOKIE, web_session.encode(settings, ctx))
    unauthenticated(client)
    client.cookies.clear()
    good = TenantContext(tenant=TENANT, actor=Actor(sub="u_1", email="", name=""), role="admin", source="web")
    plain = fernet(settings, "session").decrypt(web_session.encode(settings, good).encode())
    client.cookies.set(web_session.COOKIE, fernet(settings, "pending").encrypt(plain).decode())
    unauthenticated(client)


def test_logout_clears_the_session_and_forgets_the_delegation(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL)
    ctx = TenantContext(tenant=TENANT, actor=Actor(sub=sub_for(EMAIL), email=EMAIL, name="Priya"),
                        role="editor", source="web")
    assert delegation_for(ctx, get_settings()) is not None
    r = client.get("/auth/logout", follow_redirects=False)
    assert r.status_code == 200 and "You are signed out" in r.text and "auth-sign-in-again" in r.text
    assert any(c.startswith(f"{web_session.COOKIE}=") and "Max-Age=0" in c for c in r.headers.get_list("set-cookie"))
    unauthenticated(client)
    assert delegation_for(ctx, get_settings()) is None


@pytest.mark.parametrize("unsafe", ["https://evil.test/x", "//evil.test/x", "/\\evil.test", "javascript:alert(1)",
                                    "/auth/logout", "library"])
def test_an_unsafe_next_is_ignored(fake: FakeZer0, browser: Browser, unsafe: str) -> None:
    r = sign_in(browser(), fake, EMAIL, next_=unsafe)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_the_spa_does_not_swallow_auth_paths(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    assert client.get("/auth/zer0/start", follow_redirects=False).status_code == 303
    assert client.get("/auth/nothing-here").status_code == 404


# ---------------------------------------------------------------------------- developer mode and start-up
def test_developer_mode_still_works_without_an_issuer(client: TestClient) -> None:
    data = client.get("/api/session").json()["data"]
    assert (data["mode"], data["tenant"], data["role"]) == ("dev", "local", "admin")
    r = client.get("/auth/zer0/start", follow_redirects=False)
    assert r.status_code == 404 and "not set up" in r.text
    assert client.get("/auth/logout", follow_redirects=False).status_code == 200


def test_start_up_refuses_a_deployment_without_zer0_or_a_secret_key() -> None:
    def make(**overrides) -> Settings:  # type: ignore[no-untyped-def]
        return Settings(_env_file=None, **overrides)

    for env in ("staging", "production"):
        with pytest.raises(ConfigError) as error:
            check_startup(make(env=env, zer0_issuer="https://zer0.test", zer0_client_secret=SecretStr("s")))
        assert "CONTENT0_SECRET_KEY" in str(error.value)
        with pytest.raises(ConfigError) as error:
            check_startup(make(env=env, secret_key=SecretStr("k")))
        assert "CONTENT0_ZER0_ISSUER" in str(error.value) and "CONTENT0_ZER0_CLIENT_SECRET" in str(error.value)
    with pytest.raises(ConfigError) as error:                     # a laptop pointed at Zer0 needs a real key too
        check_startup(make(env="local", zer0_issuer="https://zer0.test", zer0_client_secret=SecretStr("s")))
    assert "CONTENT0_SECRET_KEY" in str(error.value) and "s" not in str(error.value).split(":")[-1].split()
    check_startup(make(env="staging", zer0_issuer="https://zer0.test", zer0_client_secret=SecretStr("s"),
                       secret_key=SecretStr("k")))
