from __future__ import annotations

import pytest
from pydantic import SecretStr

from content0.deps import build_deps, reset_deps
from tests.fakes.fake_llm import FakeLLM


@pytest.fixture
def llm() -> FakeLLM:
    """The fake LLM installed, with settings that say the gateway is configured (nothing is ever called)."""
    wiring = build_deps()
    wiring.settings = wiring.settings.model_copy(update={
        "llm_base_url": "http://llm.invalid/v1", "llm_api_key": SecretStr("test-key"), "llm_model": "test-model"})
    wiring.llm = FakeLLM()
    reset_deps(wiring)
    return wiring.llm  # type: ignore[return-value]
