"""Zer0 mode against the fake issuer (identity.md "Testing without Zer0"): the real app, real settings, a
throwaway database; only Zer0's HTTP endpoints are faked (``tests/fakes/fake_zer0.py``)."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from content0.auth import zer0
from content0.config import reset_settings
from content0.deps import reset_deps
from tests.fakes.fake_zer0 import FakeZer0, set_zer0_env

SECRET_KEY = "content0-secret-key-for-tests-only"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeZer0]:
    issuer = FakeZer0()
    set_zer0_env(monkeypatch)
    monkeypatch.setenv("CONTENT0_SECRET_KEY", SECRET_KEY)
    reset_settings()
    reset_deps()
    issuer.install(monkeypatch)
    try:
        yield issuer
    finally:
        zer0.reset_clients()


@pytest.fixture
def zer0_app(fake: FakeZer0) -> FastAPI:
    from content0.api.app import create_app

    return create_app()


@pytest.fixture
def browser(zer0_app: FastAPI) -> Iterator[Callable[[], TestClient]]:
    """``browser()`` -> a new TestClient (its own cookie jar: one person's browser)."""
    opened: list[TestClient] = []

    def _open() -> TestClient:
        client = TestClient(zer0_app)
        client.__enter__()
        opened.append(client)
        return client

    try:
        yield _open
    finally:
        for client in opened:
            client.__exit__(None, None, None)
