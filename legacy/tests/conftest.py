import json
import re
import time

import pytest
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT0_DB_PATH", str(tmp_path / "t.db"))
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


class FakeLLM:
    """Answers each pipeline step based on what the prompt asks for."""

    def __init__(self):
        self.calls = []
        self.bad_json_once = False
        self.truncate_multi = False
        self.review_broken = False
        self.draft_batches = []

    async def chat(self, messages, temperature=0.7):
        user = messages[1]["content"]  # the original task prompt (repair turns append after it)
        self.calls.append(messages)
        if self.bad_json_once:
            self.bad_json_once = False
            return "Sure! Here are your posts.", {"prompt_tokens": 1, "completion_tokens": 1}
        usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
        if "Plan a set of" in user:
            n = len(re.findall(r"^\d+\. ", user.split("one per slot:")[1].split("Each slot")[0], re.M))
            return json.dumps({"key_message": "Ops teams save time", "audience_insight": "busy",
                               "assumptions": ["launch is live"], "gaps": ["pricing"],
                               "slots": [{"slot": i, "angle": f"angle{i}", "hook_idea": "h", "proof": "K1"} for i in range(n)]}), usage
        if "Write the final post for every slot" in user:
            slots = [int(x) for x in re.findall(r"^(\d+)\. \[", user, re.M)]
            self.draft_batches.append(slots)
            if self.truncate_multi and len(slots) > 1:
                return '{"posts": [{"slot": 0, "text": "cut off mid-', {**usage, "finish_reason": "length"}
            posts = [{"slot": i, "text": ("x" * 300) if i == 1 else f"Post number {i} about widgets #acme", "why": "w"} for i in slots]
            return "```json\n" + json.dumps({"posts": posts}) + "\n```", usage
        if "demanding editor" in user:
            slots = [int(x) for x in re.findall(r"^### Post (\d+)", user, re.M)]
            if self.review_broken:
                return "I think these posts are great overall!", usage
            reviews = [{"slot": i, "draft_score": 9 if i == 0 else 5, "final_score": 9 if i == 0 else 8, "notes": "ok",
                        "unsupported_claims": ["10x faster"] if i == 2 else [],
                        "revised": "Tighter post that fits." if i == 1 else None} for i in slots]
            return json.dumps({"reviews": reviews}), usage
        if "Design the social graphic" in user:
            slots = [int(x) for x in re.findall(r"^### Post (\d+)", user, re.M)]
            forced = re.search(r"Use the '(\w+)' template", user)
            items = []
            for i in slots:
                t = forced.group(1) if forced else ["announcement", "quote", "stat", "tips"][i % 4]
                fields = {"announcement": {"eyebrow": "New", "headline": f"Headline {i}", "subline": "Sub", "cta": "Go"},
                          "quote": {"quote": f"Quote {i}", "attribution": "Acme"},
                          "stat": {"stat": "5 min", "label": "setup", "context": "ctx"},
                          "tips": {"title": "Tips", "points": ["a", "b", "c"]}}[t]
                items.append({"slot": i, "template": t, "fields": fields})
            return json.dumps({"graphics": items}), usage
        if "REQUESTED CHANGE" in user:
            return json.dumps({"text": "Refined shorter post", "change_note": "made shorter", "score": 8}), usage
        if "Suggest 5 specific" in user:
            return json.dumps({"ideas": [{"name": "Idea", "brief": "Do a thing", "goal": "Awareness", "why": "because"}]}), usage
        return "{}", usage


@pytest.fixture
def fake_llm(monkeypatch):
    from app import llm
    f = FakeLLM()
    monkeypatch.setattr(llm, "chat", f.chat)
    monkeypatch.setattr(llm, "configured", lambda: True)
    return f


def wait_run(client, run_id, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(f"/api/runs/{run_id}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.05)
    raise AssertionError("run did not finish")
