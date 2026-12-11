import io
import os

import pytest

from tests.conftest import wait_run


def make_brand(client, **kw):
    data = {"name": "Acme", "voice": "Plain-spoken and witty", "audience": "Ops leads", **kw}
    return client.post("/api/brands", json=data).json()


def test_health_and_index(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/")
    assert r.status_code == 200 and "/static/app.js" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/app.css").status_code == 200
    cfg = client.get("/api/config").json()
    assert {p["key"] for p in cfg["platforms"]} == {"linkedin", "x", "x_thread", "instagram"}


def test_brand_crud(client):
    assert client.post("/api/brands", json={"name": " "}).status_code == 400
    b = make_brand(client)
    assert client.get(f"/api/brands/{b['id']}").json()["voice"] == "Plain-spoken and witty"
    u = client.put(f"/api/brands/{b['id']}", json={"donts": "No jargon"}).json()
    assert u["donts"] == "No jargon" and u["name"] == "Acme"
    assert len(client.get("/api/brands").json()) == 1
    client.delete(f"/api/brands/{b['id']}")
    assert client.get(f"/api/brands/{b['id']}").status_code == 404


def test_knowledge_base_paste_upload_search(client):
    b = make_brand(client)
    d = client.post(f"/api/brands/{b['id']}/documents",
                    json={"title": "Product", "content": "Acme Slack integration sends alerts to channels.\n\nPricing starts at $49 per month."}).json()
    assert d["chars"] > 20
    up = client.post(f"/api/brands/{b['id']}/documents/upload",
                     files={"file": ("case.md", io.BytesIO(b"# Case study\n\nGlobex cut incident response time with Acme dashboards."), "text/markdown")})
    assert up.status_code == 200, up.text
    bad = client.post(f"/api/brands/{b['id']}/documents/upload", files={"file": ("x.exe", io.BytesIO(b"zz"), "application/octet-stream")})
    assert bad.status_code == 400
    hits = client.get(f"/api/brands/{b['id']}/search", params={"q": "what does pricing look like"}).json()
    assert hits and "$49" in hits[0]["text"]
    assert client.get(f"/api/brands/{b['id']}/search", params={"q": "Globex incidents"}).json()[0]["title"] == "case.md"
    docs = client.get(f"/api/brands/{b['id']}/documents").json()
    assert len(docs) == 2
    client.delete(f"/api/documents/{docs[0]['id']}")
    assert len(client.get(f"/api/brands/{b['id']}/documents").json()) == 1
    assert client.get("/api/brands").json()[0]["doc_count"] == 1


def test_pdf_upload(client):
    from pypdf import PdfWriter
    b = make_brand(client)
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    r = client.post(f"/api/brands/{b['id']}/documents/upload", files={"file": ("blank.pdf", buf.getvalue(), "application/pdf")})
    assert r.status_code == 400 and "No readable text" in r.json()["detail"]


def test_full_agent_run(client, fake_llm):
    b = make_brand(client, examples="Our best post ever")
    client.post(f"/api/brands/{b['id']}/documents", json={"title": "Facts", "content": "Acme widgets integrate with Slack and save ops teams time."})
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "Launch of our Slack widgets integration",
                                            "platforms": ["linkedin", "x", "nope"], "variants": 2})
    assert r.status_code == 200, r.text
    camp, run_id = r.json()["campaign"], r.json()["run_id"]
    assert camp["platforms"] == ["linkedin", "x"]
    run = wait_run(client, run_id)
    assert run["status"] == "done", run
    assert [s["status"] for s in run["steps"]] == ["done"] * 5
    assert run["plan"]["key_message"] == "Ops teams save time"
    # plan + 2 draft batches + 2 review batches (4 posts, batches of 3)
    assert run["usage"]["llm_calls"] == 5 and run["usage"]["total_tokens"] == 750
    assert sorted(sum(fake_llm.draft_batches, [])) == [0, 1, 2, 3]

    # prompts were grounded in brand voice + knowledge
    plan_prompt = fake_llm.calls[0]
    assert "Plain-spoken and witty" in plan_prompt[0]["content"] and "Our best post ever" in plan_prompt[0]["content"]
    assert "integrate with Slack" in plan_prompt[1]["content"]

    posts = client.get(f"/api/campaigns/{camp['id']}").json()["posts"]
    assert len(posts) == 4
    by_slot = {p["angle"]: p for p in posts}
    # editor revised slot 1 (the 300-char X... actually slot 1 is linkedin #2); first draft kept as a version
    assert by_slot["angle1"]["text"] == "Tighter post that fits." and by_slot["angle1"]["versions"][0]["text"] == "x" * 300
    assert any("Unverified claim: 10x faster" in f for f in by_slot["angle2"]["flags"])
    assert by_slot["angle0"]["score"] == 9


def test_x_limit_flagged(client, fake_llm, monkeypatch):
    from app import agent
    b = make_brand(client)

    async def no_review(brand, campaign, ctx, drafts, usage):
        return [{**d, "score": 7, "review": "", "flags": [], "versions": [], "revised_by_editor": False} for d in drafts]

    monkeypatch.setattr(agent, "review", no_review)
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets", "platforms": ["x"], "variants": 2}).json()
    wait_run(client, r["run_id"])
    posts = client.get(f"/api/campaigns/{r['campaign']['id']}").json()["posts"]
    long = [p for p in posts if len(p["text"]) == 300][0]
    assert any("over the X post limit of 280" in f for f in long["flags"])


def test_bad_json_repaired(client, fake_llm):
    b = make_brand(client)
    fake_llm.bad_json_once = True
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets", "platforms": ["linkedin"], "variants": 1}).json()
    run = wait_run(client, r["run_id"])
    assert run["status"] == "done" and run["usage"]["llm_calls"] == 4  # plan, plan-repair, draft, review


def test_run_error_surfaces(client, fake_llm, monkeypatch):
    from app import llm

    async def boom(messages, temperature=0.7):
        raise llm.LLMError("The LLM gateway rejected the API key (401)")

    monkeypatch.setattr(llm, "chat", boom)
    b = make_brand(client)
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets", "platforms": ["x"]}).json()
    run = wait_run(client, r["run_id"])
    assert run["status"] == "error" and "401" in run["error"]
    assert next(s for s in run["steps"] if s["key"] == "plan")["status"] == "error"


def test_post_workflow_refine_edit_status_restore(client, fake_llm):
    b = make_brand(client)
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets", "platforms": ["linkedin"], "variants": 1}).json()
    wait_run(client, r["run_id"])
    p = client.get(f"/api/brands/{b['id']}/posts").json()[0]
    original = p["text"]

    ref = client.post(f"/api/posts/{p['id']}/refine", json={"instruction": "shorter"}).json()
    assert ref["post"]["text"] == "Refined shorter post" and ref["post"]["versions"][-1]["text"] == original
    assert "noticeably shorter" in fake_llm.calls[-1][1]["content"]  # quick instruction expanded

    e = client.patch(f"/api/posts/{p['id']}", json={"text": "Hand edited"}).json()
    assert e["text"] == "Hand edited" and len(e["versions"]) == 2
    assert client.patch(f"/api/posts/{p['id']}", json={"status": "bogus"}).status_code == 400
    assert client.patch(f"/api/posts/{p['id']}", json={"text": "  "}).status_code == 400

    rs = client.post(f"/api/posts/{p['id']}/restore/0").json()
    assert rs["text"] == original

    client.patch(f"/api/posts/{p['id']}", json={"status": "approved"})
    assert client.get(f"/api/brands/{b['id']}/posts", params={"status": "approved"}).json()[0]["id"] == p["id"]
    # approved posts feed the next run as style examples + hooks to avoid
    r2 = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "Another brief about widgets", "platforms": ["x"], "variants": 1}).json()
    wait_run(client, r2["run_id"])
    plan_prompt = [c for c in fake_llm.calls if "Plan a set of" in c[-1]["content"]][-1][-1]["content"]
    assert "POSTS OUR TEAM APPROVED BEFORE" in plan_prompt and original.splitlines()[0][:40] in plan_prompt


def test_ideas_and_stats(client, fake_llm):
    b = make_brand(client)
    ideas = client.post(f"/api/brands/{b['id']}/ideas").json()["ideas"]
    assert ideas[0]["brief"] == "Do a thing"
    assert client.get("/api/stats").json()["runs"] == 0


def test_campaign_validation(client, fake_llm):
    b = make_brand(client)
    assert client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "short"}).status_code == 422
    assert client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A long enough brief", "platforms": ["myspace"]}).status_code == 400
    assert client.post("/api/campaigns", json={"brand_id": 999, "brief": "A long enough brief"}).status_code == 404


def test_unconfigured_llm_is_503(client, monkeypatch):
    from app import llm
    monkeypatch.setattr(llm, "configured", lambda: False)
    b = make_brand(client)
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A long enough brief"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"]


def test_platform_validation_and_thread():
    from app.platforms import validate
    assert validate("x", "a" * 281)
    assert not validate("x", "a" * 280)
    assert any("Tweet 2" in f for f in validate("x_thread", "hook\n---\n" + "b" * 300))
    assert any("only one tweet" in f for f in validate("x_thread", "just one"))
    assert any("markdown" in f for f in validate("linkedin", "**bold** claim"))


def test_html_to_text_and_chunking():
    from app.db import chunk_text
    from app.sources import html_to_text
    title, text = html_to_text("<html><title>Hi</title><script>bad()</script><nav>menu</nav><p>Hello &amp; welcome</p></html>")
    assert title == "Hi" and "Hello & welcome" in text and "bad()" not in text and "menu" not in text
    chunks = chunk_text("para one.\n\n" + "z" * 2000)
    assert len(chunks) >= 3 and all(len(c) <= 900 for c in chunks)


def test_legacy_profile_migrated(tmp_path, monkeypatch):
    import sqlite3
    dbp = tmp_path / "legacy.db"
    c = sqlite3.connect(dbp)
    c.execute("CREATE TABLE profile (id INTEGER PRIMARY KEY, company TEXT, voice TEXT, facts TEXT)")
    c.execute("INSERT INTO profile VALUES (1, 'OldCo', 'old voice', 'We sell legacy widgets to everyone.')")
    c.commit(); c.close()
    monkeypatch.setenv("CONTENT0_DB_PATH", str(dbp))
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as cl:
        brands = cl.get("/api/brands").json()
        assert brands[0]["name"] == "OldCo" and brands[0]["doc_count"] == 1


@pytest.mark.skipif(not os.getenv("CONTENT0_LLM_API_KEY"), reason="gateway not configured")
def test_live_agent_run(client):
    b = make_brand(client, voice="Friendly, concise, no hype.")
    client.post(f"/api/brands/{b['id']}/documents", json={"title": "Facts",
                "content": "content0 is an internal tool that drafts LinkedIn and X posts in our brand voice, grounded in our docs."})
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "Tell the team content0 now drafts social posts for them",
                                            "platforms": ["linkedin", "x_thread"], "variants": 1})
    run = wait_run(client, r.json()["run_id"], timeout=240)
    assert run["status"] == "done", run.get("error")
    posts = client.get(f"/api/campaigns/{r.json()['campaign']['id']}").json()["posts"]
    assert len(posts) == 2 and all(p["text"] for p in posts)
    p = posts[0]
    ref = client.post(f"/api/posts/{p['id']}/refine", json={"instruction": "punchier"})
    assert ref.status_code == 200, ref.text


def test_auto_name():
    from app.main import auto_name
    assert auto_name("Announce our new Slack integration: alerts land in the channel") == "Announce our new Slack integration"
    long = auto_name("We are announcing a very long thing that goes on and on without any punctuation at all here")
    assert long.endswith("…") and len(long) <= 61 and not long[:-1].endswith(" ")


def test_truncated_batch_is_split_and_retried(client, fake_llm):
    """Regression: 8 posts at once made the reply hit the output limit → 'did not return valid JSON'."""
    b = make_brand(client)
    fake_llm.truncate_multi = True
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets",
                                            "platforms": ["linkedin", "x", "x_thread", "instagram"], "variants": 2}).json()
    run = wait_run(client, r["run_id"])
    assert run["status"] == "done", run["error"]
    posts = client.get(f"/api/campaigns/{r['campaign']['id']}").json()["posts"]
    assert len(posts) == 8
    assert max(len(b_) for b_ in fake_llm.draft_batches) == 3  # never asked for more than 3 at once


def test_review_failure_keeps_drafts(client, fake_llm):
    b = make_brand(client)
    fake_llm.review_broken = True
    r = client.post("/api/campaigns", json={"brand_id": b["id"], "brief": "A brief about widgets", "platforms": ["linkedin"], "variants": 2}).json()
    run = wait_run(client, r["run_id"])
    assert run["status"] == "done", run["error"]
    review_step = next(s for s in run["steps"] if s["key"] == "review")
    assert "couldn't be reviewed" in review_step["detail"]
    posts = client.get(f"/api/campaigns/{r['campaign']['id']}").json()["posts"]
    assert len(posts) == 2 and all(any("editor review didn't complete" in f for f in p["flags"]) for p in posts)


def test_parse_json_tolerant():
    from app.llm import parse_json
    # raw newline inside a string, trailing prose with braces, code fence
    assert parse_json('{"text": "line one\nline two"}') == {"text": "line one\nline two"}
    raw = '{"text": "line one' + chr(10) + 'line two"}'  # a literal newline inside the JSON string
    assert parse_json(raw)["text"] == "line one\nline two"
    assert parse_json('Here you go: {"a": 1} hope that helps {x}') == {"a": 1}
    assert parse_json('```json\n{"a": "uses ``` inside"}\n```') == {"a": "uses ``` inside"}
    with pytest.raises(ValueError):
        parse_json('{"posts": [{"text": "cut off')


def test_max_tokens_fallback(monkeypatch):
    import asyncio
    import httpx
    from app import llm
    monkeypatch.setenv("CONTENT0_LLM_BASE_URL", "http://gw.test/v1")
    monkeypatch.setenv("CONTENT0_LLM_API_KEY", "k")
    monkeypatch.setenv("CONTENT0_LLM_MODEL", "m")
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(llm, "_max_tokens_unsupported", False)
    seen = []

    def handler(req):
        body = __import__("json").loads(req.content)
        seen.append("max_tokens" in body)
        if "max_tokens" in body:
            return httpx.Response(400, text='{"error": "max_tokens: too large for this model"}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {}})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    content, usage = asyncio.run(llm.chat([{"role": "user", "content": "hi"}]))
    assert content == "{}" and seen == [True, False] and usage["finish_reason"] == "stop"
