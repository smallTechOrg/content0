import json
import os

import pytest
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT0_DB_PATH", str(tmp_path / "t.db"))
    from app.main import app
    return TestClient(app)


FAKE = {
    "posts": [
        {"platform": "linkedin", "angle": "story", "text": "We built a thing. #acme", "why": "hook"},
        {"platform": "twitter", "angle": "punchy", "text": "x" * 300, "why": "short"},
    ],
    "voice_check": {"score": 8, "notes": "on brand"},
    "unsupported_claims": [],
    "followups": ["a", "b", "c"],
}


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "content0" in r.text


def test_profile_roundtrip(client):
    assert client.get("/api/profile").json()["voice"] == ""
    client.put("/api/profile", json={"company": "Acme", "voice": "witty", "facts": "sells widgets"})
    assert client.get("/api/profile").json() == {"company": "Acme", "voice": "witty", "facts": "sells widgets"}


def test_generate_mocked(client, monkeypatch):
    from app import llm
    calls = []

    async def fake_chat(messages, client=None):
        calls.append(messages)
        if len(calls) == 1:
            return "sorry not json", {"total_tokens": 5}
        return "```json\n" + json.dumps(FAKE) + "\n```", {"total_tokens": 10}

    monkeypatch.setattr(llm, "chat", fake_chat)
    client.put("/api/profile", json={"company": "Acme", "voice": "witty", "facts": "widgets"})
    r = client.post("/api/generate", json={"brief": "launch post", "platforms": ["linkedin", "x"], "variants": 1})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(calls) == 2  # repair retry happened
    assert "witty" in calls[0][1]["content"] and "widgets" in calls[0][1]["content"]
    assert d["usage"]["total_tokens"] == 15
    x = [p for p in d["posts"] if p["platform"] == "x"][0]
    assert x["warnings"] and "280" in x["warnings"][0]
    assert client.get("/api/history").json()[0]["brief"] == "launch post"


def test_generate_unconfigured_is_502(client, monkeypatch):
    from app import llm
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    for k in ("CONTENT0_LLM_BASE_URL", "CONTENT0_LLM_API_KEY", "CONTENT0_LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    r = client.post("/api/generate", json={"brief": "hello", "platforms": ["x"]})
    assert r.status_code == 502 and "not configured" in r.json()["detail"]


def test_html_to_text():
    from app.sources import html_to_text
    t = html_to_text("<html><title>Hi</title><script>bad()</script><p>Hello &amp; welcome</p></html>")
    assert "TITLE: Hi" in t and "Hello & welcome" in t and "bad()" not in t


@pytest.mark.skipif(not os.getenv("CONTENT0_LLM_API_KEY"), reason="gateway not configured")
def test_generate_live(client):
    r = client.post("/api/generate", json={"brief": "Say hi to our followers", "platforms": ["x"], "variants": 1})
    assert r.status_code == 200, r.text
    assert r.json()["posts"]
