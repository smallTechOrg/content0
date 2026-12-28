"""Borrowing Google and Figma from Zer0: subjects, states, the state cache, and developer mode."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from content0.auth.delegations import save_delegation
from content0.config import get_settings
from content0.deps import Deps
from content0.figma.connection import NOT_CONNECTED as FIGMA_NOT_CONNECTED
from content0.figma.connection import FigmaConnections
from content0.providers.base import SourceError
from content0.providers.not_connected import NoConnections, NotConnectedSources
from content0.providers.registry import build_providers
from content0.providers.zer0.connections import STATE_TTL_S, UNAVAILABLE_TTL_S, Zer0Connections
from content0.providers.zer0.drive import DriveSources
from content0.providers.zer0.figma import FigmaSources
from content0.tenancy.context import TenantContext, system_context
from tests.fakes.fake_zer0 import ISSUER, TENANT, FakeZer0

Person = Callable[..., TenantContext]
CONNECTIONS_URL = f"{ISSUER}/admin/t/{TENANT}/connections"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def exchanges(fake: FakeZer0) -> list[dict[str, str]]:
    return [request["form"] for request in fake.token_requests
            if request["form"].get("requested_token_type", "").endswith(":access_token")]


def test_zer0_wiring_serves_google_docs_and_figma(wiring: Deps) -> None:
    providers = wiring.providers
    assert isinstance(providers.connections, FigmaConnections)          # a tenant's own Figma token first (A232)
    assert isinstance(providers.connections.inner, Zer0Connections)
    assert isinstance(providers.source_provider("google_doc"), DriveSources)
    assert isinstance(providers.source_provider("figma"), FigmaSources)
    assert not providers.needs_connection("figma") and not providers.needs_connection("google_doc")


def test_the_signed_in_persons_delegation_is_the_subject(zer0: FakeZer0, wiring: Deps, person: Person) -> None:
    ctx = person()
    zer0.delegations["z0d_priya"] = {"sub": ctx.actor.sub, "email": ctx.actor.email, "tenant": TENANT,
                                     "roles": ["editor"], "exp": time.time() + 3600}
    save_delegation(ctx, wiring.settings, "z0d_priya", 3600)
    zer0.connect("google", {"google:drive.read"})

    token = asyncio.run(wiring.providers.connections.access_token(ctx, "google", ["google:drive.read"]))

    form = exchanges(zer0)[-1]
    assert form["subject_token"] == "z0d_priya"
    assert form["subject_token_type"] == "urn:zer0:params:oauth:token-type:delegation"
    assert (form["audience"], form["scope"]) == ("google", "google:drive.read")
    assert token.access_token == f"google-token-for-{ctx.actor.sub}" and token.account == ctx.actor.email
    assert token.headers() == {"Authorization": f"Bearer google-token-for-{ctx.actor.sub}"}
    assert "google-token-for" not in repr(token)                              # never printed or logged


def test_without_a_delegation_a_mailbox_subject_is_used_also_for_a_job_with_no_person(
        zer0: FakeZer0, wiring: Deps, person: Person) -> None:
    ctx = person("ravi@smalltech.in")
    zer0.connect("figma", {"figma:read"})
    connections = wiring.providers.connections

    token = asyncio.run(connections.access_token(ctx, "figma", ["figma:read"]))
    assert exchanges(zer0)[-1]["subject_token"] == "ravi@smalltech.in"
    assert exchanges(zer0)[-1]["subject_token_type"] == "urn:zer0:params:oauth:token-type:mailbox"
    assert token.header_name == "X-Figma-Token" and token.account == "design@smalltech.in"
    assert token.headers() == {"X-Figma-Token": f"figma-token-for-{ctx.actor.sub}"}

    # a scheduled job acts for whoever added the source
    job = system_context(TENANT)
    asyncio.run(connections.access_token(job, "figma", ["figma:read"], on_behalf_of="ravi@smalltech.in"))
    assert exchanges(zer0)[-1]["subject_token"] == "ravi@smalltech.in"

    # the lease is reused until shortly before it ends: no second exchange for the same person
    count = len(exchanges(zer0))
    asyncio.run(connections.access_token(ctx, "figma", ["figma:read"]))
    assert len(exchanges(zer0)) == count


def test_not_connected_is_a_state_with_zer0s_reason_and_where_to_fix_it(
        zer0: FakeZer0, wiring: Deps, person: Person) -> None:
    ctx = person()
    state = wiring.providers.connections.state(ctx, "figma")
    assert state.state == "not_connected"
    assert state.reason == FIGMA_NOT_CONNECTED                          # a token can also be pasted here (A232)
    assert state.action_url == CONNECTIONS_URL

    with pytest.raises(SourceError) as raised:
        asyncio.run(wiring.providers.connections.access_token(ctx, "figma", ["figma:read"]))
    assert (raised.value.code, raised.value.status) == ("needs_connection", 409)


def test_a_scope_the_link_does_not_allow_is_not_connected(zer0: FakeZer0, wiring: Deps, person: Person) -> None:
    zer0.connect("google", {"google:gmail.read"})
    state = wiring.providers.connections.state(person(), "google")
    assert state.state == "not_connected" and "google:drive.read is not allowed" in state.reason
    assert state.action_url == CONNECTIONS_URL


def test_zer0_unavailable_is_unavailable_and_clears_soon(zer0: FakeZer0, person: Person) -> None:
    clock = Clock()
    connections = Zer0Connections(get_settings(), clock=clock)
    ctx = person()
    zer0.connect("google", {"google:drive.read"})
    zer0.exchange_down = True

    state = connections.state(ctx, "google")
    assert state.state == "unavailable" and "try again" in state.reason.lower()
    with pytest.raises(SourceError) as raised:
        asyncio.run(connections.access_token(ctx, "google", []))
    assert (raised.value.code, raised.value.status) == ("connection_unavailable", 503)

    zer0.exchange_down = False
    clock.now += UNAVAILABLE_TTL_S + 1
    assert connections.state(ctx, "google").state == "connected"


def test_the_state_is_probed_at_most_once_per_ten_minutes_per_person(zer0: FakeZer0, person: Person) -> None:
    clock = Clock()
    connections = Zer0Connections(get_settings(), clock=clock)
    priya, ravi = person(), person("ravi@smalltech.in")
    zer0.connect("google", {"google:drive.read"})

    assert connections.state(priya, "google").reason == "Google Drive is connected through Zer0 as priya@smalltech.in."
    for _ in range(5):
        connections.state(priya, "google")
    assert len(exchanges(zer0)) == 1
    connections.state(ravi, "google")                                         # another person: their own probe
    assert len(exchanges(zer0)) == 2

    zer0.connected.discard((TENANT, "google"))
    clock.now += STATE_TTL_S - 5
    assert connections.state(priya, "google").state == "connected"            # still the kept outcome
    clock.now += 10
    assert connections.state(priya, "google").state == "not_connected"
    assert len(exchanges(zer0)) == 3


def test_session_reports_both_connections(zer0: FakeZer0, person: Person,
                                          api: Callable[[TenantContext], TestClient]) -> None:
    zer0.connect("figma", {"figma:read"})
    data = api(person()).get("/api/session").json()["data"]
    assert data["connections"]["figma"]["state"] == "connected"
    assert data["connections"]["google"] == {"state": "not_connected", "action_url": CONNECTIONS_URL,
                                             "reason": data["connections"]["google"]["reason"]}
    assert data["connections"]["google"]["reason"].startswith("Google is not connected for smalltech.")


def test_developer_mode_stays_not_connected_with_the_upload_and_paste_alternatives(client: TestClient) -> None:
    providers = build_providers(get_settings(), None)  # type: ignore[arg-type]
    assert isinstance(providers.connections.inner, NoConnections)     # behind the tenant's own Figma token (A232)
    assert isinstance(providers.source_provider("google_doc"), NotConnectedSources)
    assert isinstance(providers.source_provider("figma"), FigmaSources)       # works once a token is pasted

    session = client.get("/api/session").json()["data"]
    assert session["connections"]["figma"]["state"] == "not_connected"
    assert session["connections"]["google"]["state"] == "not_connected"
    brand = client.post("/api/brands", json={"name": "Local"}).json()["data"]["id"]
    added = client.post(f"/api/brands/{brand}/sources",
                        json={"kind": "figma", "url": "https://www.figma.com/design/FgBrandKit0123456789/Kit"})
    source = added.json()["data"]
    assert source["status"] == "needs_connection"
    assert source["connection"]["alternatives"].startswith("Export the guidelines as PDF and upload them")
