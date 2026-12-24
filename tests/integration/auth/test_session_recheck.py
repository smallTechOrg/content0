"""A role changed in Zer0 applies within ``CONTENT0_SESSION_RECHECK_MINUTES`` (A160 revised): a session Zer0
confirmed longer ago is re-checked by a silent sign-in (``prompt=none``) at the next page load; API answers ask the
web app to reload; access lost ends the session; Zer0 out of reach keeps it until its hard expiry."""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from content0.auth import session as web_session
from content0.auth import zer0
from content0.config import get_settings
from tests.fakes.fake_zer0 import FakeZer0, sign_in

Browser = Callable[[], TestClient]
EMAIL = "priya@smalltech.in"
RECHECK = web_session.RECHECK_HEADER


def _path(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}" if parts.query else parts.path


def _cookie(client: TestClient) -> str | None:
    value = client.cookies.get(web_session.COOKIE)
    return value.strip('"') if value else value


def _age(client: TestClient, minutes: float) -> web_session.WebSession:
    """Make the browser's session one Zer0 confirmed ``minutes`` ago (same person, role and expiry span)."""
    settings = get_settings()
    found = web_session.read(settings, _cookie(client))
    assert found is not None
    then = time.time() - minutes * 60
    domain = next(cookie.domain for cookie in client.cookies.jar if cookie.name == web_session.COOKIE)
    client.cookies.clear()
    client.cookies.set(web_session.COOKIE, web_session.encode(settings, found.ctx, now=then), domain=domain, path="/")
    aged = web_session.read(settings, _cookie(client))
    assert aged is not None
    return aged


def _role(client: TestClient) -> str:
    response = client.get("/api/session")
    assert response.status_code == 200, response.text
    return response.json()["data"]["role"]


def _page_load_goes_to_silent_start(client: TestClient, page: str = "/library?brand=br_1") -> str:
    """A page load with a due session: 303 to the silent start, which sends the browser to Zer0 with prompt=none."""
    r = client.get(page, follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith("/auth/zer0/start?silent=1&next=")
    r = client.get(r.headers["location"], follow_redirects=False)
    assert r.status_code == 303, r.text
    location = r.headers["location"]
    assert parse_qs(urlsplit(location).query)["prompt"] == ["none"]
    return location


def test_a_fresh_session_is_not_rechecked_and_a_due_one_flags_api_answers(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL, role="editor")
    fresh = client.get("/api/session")
    assert fresh.status_code == 200 and RECHECK not in fresh.headers
    assert client.get("/library", follow_redirects=False).status_code != 303
    _age(client, 9)
    assert RECHECK not in client.get("/api/session").headers
    _age(client, 11)
    due = client.get("/api/session")
    assert due.status_code == 200 and due.headers[RECHECK] == "1"            # still served, until a page load


def test_a_role_lowered_in_zer0_applies_at_the_next_page_load_after_the_window(
        fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL, role="admin")
    assert _role(client) == "admin"
    before = _age(client, 11)
    fake.people[EMAIL]["roles"] = ["viewer"]                                # changed in Zer0

    location = _page_load_goes_to_silent_start(client)
    r = client.get(_path(fake.authorize_silently(location, email=EMAIL)), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/library?brand=br_1"
    assert _role(client) == "viewer"
    after = web_session.read(get_settings(), _cookie(client))
    assert after is not None and after.checked > before.checked and not after.due(get_settings())
    assert RECHECK not in client.get("/api/session").headers
    assert client.post("/api/brands", json={"name": "Nope"}).status_code == 403


def test_access_removed_in_zer0_ends_the_session(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL, role="editor")
    _age(client, 30)
    fake.people[EMAIL]["roles"] = []
    location = _page_load_goes_to_silent_start(client, "/calendar")
    r = client.get(_path(fake.authorize_silently(location, email=EMAIL)), follow_redirects=False)
    assert r.status_code == 403 and "No access to content0" in r.text
    assert client.get("/api/session").status_code == 401


def test_no_zer0_session_any_more_ends_this_one_with_an_ordinary_sign_in(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    sign_in(client, fake, EMAIL)
    _age(client, 11)
    location = _page_load_goes_to_silent_start(client, "/review")
    r = client.get(_path(fake.authorize_silently(location, error="login_required")), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/auth/zer0/start?next=/review"
    assert client.get("/api/session").status_code == 401
    r = client.get(r.headers["location"], follow_redirects=False)
    assert parse_qs(urlsplit(r.headers["location"]).query)["prompt"] == ["select_account"]


@pytest.mark.parametrize("trouble", ["server_error", "token_endpoint_down"])
def test_zer0_out_of_reach_keeps_the_session_until_its_hard_expiry(
        fake: FakeZer0, browser: Browser, trouble: str) -> None:
    client = browser()
    sign_in(client, fake, EMAIL, role="admin")
    before = _age(client, 11)
    fake.people[EMAIL]["roles"] = ["viewer"]
    location = _page_load_goes_to_silent_start(client)
    if trouble == "server_error":
        callback = fake.authorize_silently(location, error="server_error")
    else:
        callback = fake.authorize_silently(location, email=EMAIL)
        fake.token_status = 503
    r = client.get(_path(callback), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/library?brand=br_1"
    kept = web_session.read(get_settings(), _cookie(client))
    assert kept is not None and kept.ctx.role == "admin"                     # nothing learnt: unchanged
    assert (kept.issued, kept.expires) == (before.issued, before.expires)     # the hard expiry stays
    assert not kept.due(get_settings())                                       # asked again after the window
    assert client.get("/library", follow_redirects=False).status_code != 303


def test_zer0_unreachable_at_the_start_keeps_the_session(
        fake: FakeZer0, browser: Browser, monkeypatch: pytest.MonkeyPatch) -> None:
    client = browser()
    sign_in(client, fake, EMAIL, role="editor")
    before = _age(client, 11)

    def down() -> httpx.Client:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("unreachable", request=request)
        return httpx.Client(transport=httpx.MockTransport(refuse))

    monkeypatch.setattr(zer0, "HTTP_FACTORY", down)
    zer0.reset_clients()
    r = client.get("/library", follow_redirects=False)
    r = client.get(r.headers["location"], follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/library"
    kept = web_session.read(get_settings(), _cookie(client))
    assert kept is not None and kept.ctx.role == "editor" and kept.expires == before.expires
    assert _role(client) == "editor"


def test_a_silent_start_without_a_session_is_an_ordinary_sign_in(fake: FakeZer0, browser: Browser) -> None:
    client = browser()
    r = client.get("/auth/zer0/start", params={"silent": "1", "next": "/library"}, follow_redirects=False)
    assert r.status_code == 303
    assert parse_qs(urlsplit(r.headers["location"]).query)["prompt"] == ["select_account"]
