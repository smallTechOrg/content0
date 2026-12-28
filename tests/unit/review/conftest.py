from __future__ import annotations

import pytest

from content0.deps import Deps
from tests.unit.posts.helpers import SubmittedJobs, install_deps, record_jobs


@pytest.fixture
def wiring() -> Deps:
    """The process wiring: fake LLM (never called by the review workflow), the real file store."""
    return install_deps()


@pytest.fixture
def jobs(monkeypatch: pytest.MonkeyPatch) -> SubmittedJobs:
    """The post job handlers replaced by recorders: jobs are submitted, not executed."""
    return record_jobs(monkeypatch)
