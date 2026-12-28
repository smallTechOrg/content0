"""The demo: the guidelines fixture imported through the HTTP API with the fake LLM replaying the recorded
extraction, the real renderer (recorded, so the oracle sees the measured page of every file) and the real
preflight."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from content0.deps import reset_deps
from tests.fakes import replies_brand, replies_production
from tests.fakes.fake_llm import FakeLLM
from tests.fixtures.smalltech import demo
from tests.support.oracle import Oracle
from tests.unit.posts.helpers import install_deps


@dataclass
class Demo:
    client: TestClient
    llm: FakeLLM
    engine: demo.RecordingEngine
    oracle: Oracle

    def import_brand(self, name: str = demo.BRAND_NAME) -> demo.Imported:
        return demo.import_brand(self.client, name, script=lambda source_id: replies_brand.install(self.llm, source_id))

    def script_design(self, sample: demo.Sample) -> None:
        """The designer "writes" the sample spec; everything else answers the scripted happy path."""
        replies_production.install(self.llm)
        self.llm.replies["design_fix"] = AssertionError("the sample spec needed a design fix")
        self.llm.replies["plan"] = replies_production.plan_reply(
            title=sample.name, series_label=sample.series_label,
            attribution={"source": sample.source, "basis": sample.basis})
        if sample.kind == "image":
            self.llm.replies["design_image"] = replies_production.design_image_reply([sample.spec])
        elif sample.kind == "carousel":
            self.llm.replies["design_carousel"] = {"slides": sample.spec["slides"], "note": "As given."}
        else:
            self.llm.replies["design_video"] = {"scenes": sample.spec["scenes"], "note": "As given."}

    def produce(self, brand_id: str, sample: demo.Sample, *, channels: list[str], mode: str,
                **direction: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        self.script_design(sample)
        return demo.produce(self.client, {
            "brand_id": brand_id, "topic": sample.topic, "channels": channels, "format": sample.kind,
            "direction": sample.direction(mode=mode, **direction)})


@pytest.fixture
def studio(client: TestClient) -> Demo:
    wiring = install_deps()
    engine = demo.RecordingEngine(wiring.engine)
    wiring.engine = engine  # type: ignore[assignment]
    reset_deps(wiring)
    return Demo(client=client, llm=wiring.llm, engine=engine, oracle=Oracle.from_guidelines(demo.GUIDELINES))  # type: ignore[arg-type]
