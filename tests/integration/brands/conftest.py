from __future__ import annotations

import pytest

from tests.unit.brands.helpers import FakeWeb


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    """The stand-in internet, installed for this test."""
    return FakeWeb().install(monkeypatch)
