""""Already said": a plan for a topic the blog covered cites the item, and tenants never see each other's
properties, items or candidates (API, search and prompts)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from content0.deps import reset_deps
from content0.properties.context import already_said, item_facts
from content0.properties.coverage import compute_coverage
from content0.tenancy.context import TenantContext
from tests.fakes.fake_renderer import FakeRenderer, install_fake_video_export
from tests.fakes.replies_production import install
from tests.fakes.replies_properties import atomise_reply
from tests.integration.agent.conftest import add_knowledge, fake_design
from tests.integration.properties.conftest import FEED, Desk, fixture_bytes
from tests.unit.brands.helpers import FakeWeb
from tests.unit.posts.helpers import install_deps, make_brand


def test_a_plan_on_a_topic_the_blog_covered_lists_the_item_under_already_said(
        alpha: TenantContext, monkeypatch: pytest.MonkeyPatch,
        client_as: Callable[[TenantContext], TestClient]) -> None:
    wiring = install_deps()
    wiring.engine = FakeRenderer()  # type: ignore[assignment]
    reset_deps(wiring)
    install(wiring.llm)  # type: ignore[arg-type]
    install_fake_video_export(monkeypatch)
    web = FakeWeb().install(monkeypatch)
    web.pages[FEED] = (200, {"content-type": "application/rss+xml"}, fixture_bytes("feed.xml"))
    brand_id = make_brand(alpha, wiring, design=fake_design())
    add_knowledge(alpha, brand_id)
    client = client_as(alpha)

    created = client.post("/api/properties", json={"brand_id": brand_id, "kind": "blog", "url": FEED})
    assert created.status_code == 201, created.text
    items = client.get(f"/api/properties/{created.json()['data']['id']}/items").json()["data"]["items"]
    release = next(item for item in items if item["title"].startswith("How we cut our release cycle"))

    response = client.post("/api/posts", json={"brand_id": brand_id, "topic": "Why our release cycle takes 3 days now",
                                               "channels": ["linkedin"], "format": "image"})
    assert response.status_code == 202, response.text
    post_id = response.json()["data"]["post_id"]
    detail = client.get(f"/api/posts/{post_id}").json()["data"]
    said = detail["plan"]["already_said"]
    assert said[0] == {"item_id": release["id"], "title": release["title"], "url": release["url"]}
    plan_prompt = wiring.llm.calls_for("plan")[0].user  # type: ignore[attr-defined]
    assert "[S1]" in plan_prompt and "86 percent" in plan_prompt


def test_tenant_beta_never_sees_alpha_properties_items_or_candidates(
        desk_for: Callable[[TenantContext], Desk], alpha: TenantContext, beta: TenantContext) -> None:
    a = desk_for(alpha)
    a.feed()
    a.llm.replies["atomise"] = atomise_reply([{
        "point": "Queue time was most of the release cycle.",
        "passage": "Only 2 of the 14 days were spent building and testing", "format": "image", "slide_points": []}])
    prop = a.add(url=FEED)
    item = a.items(prop["id"])["items"][0]
    a.call("POST", f"/api/properties/{prop['id']}/items/{item['id']}/repurpose", json={}, expect=202)
    candidate = a.call("GET", f"/api/properties/{prop['id']}/items/{item['id']}/candidates")["data"]["items"][0]
    assert already_said(alpha, a.brand_id, "release cycle")

    b = desk_for(beta)
    pid, iid, cid = prop["id"], item["id"], candidate["id"]
    base = f"/api/properties/{pid}/items/{iid}"
    gone = [
        ("GET", f"/api/properties/{pid}", None), ("PATCH", f"/api/properties/{pid}", {"name": "Mine"}),
        ("DELETE", f"/api/properties/{pid}", None), ("POST", f"/api/properties/{pid}/read", None),
        ("POST", f"/api/properties/{pid}/links", {"urls": ["https://northwind.example/x"]}),
        ("POST", f"/api/properties/{pid}/history", {"format": "paste", "text": "Hello there"}),
        ("GET", f"/api/properties/{pid}/items", None), ("GET", base, None), ("DELETE", base, None),
        ("POST", f"{base}/repurpose", {}), ("GET", f"{base}/candidates", None),
        ("POST", f"{base}/candidates/{cid}/pick", {"to": "idea"}), ("POST", f"{base}/candidates/{cid}/dismiss", None),
        ("GET", "/api/properties", None), ("GET", "/api/properties/coverage", None),
        ("POST", "/api/properties/gaps", {"brand_id": a.brand_id}),
        ("POST", "/api/properties", {"brand_id": a.brand_id, "kind": "blog", "url": "https://b.example/feed"}),
    ]
    for method, path, body in gone:
        params = {"brand_id": a.brand_id} if path in ("/api/properties", "/api/properties/coverage") \
            and method == "GET" else None
        response = b.client.request(method, path, json=body, params=params)
        assert response.status_code == 404, f"{method} {path}: {response.status_code} {response.text[:200]}"
        assert response.json()["error"]["code"] == "not_found"
        assert "Northwind alpha" not in response.text and "release cycle" not in response.text.lower()
    assert b.call("GET", "/api/properties", params={"brand_id": b.brand_id})["data"] == {"items": [], "total": 0}

    assert already_said(beta, a.brand_id, "release cycle") == []
    assert already_said(beta, b.brand_id, "release cycle") == []
    assert item_facts(beta, iid) == []
    with pytest.raises(Exception, match="does not exist"):
        compute_coverage(beta, a.brand_id)
    assert "release cycle" not in "".join(call.text for call in b.llm.calls if call.ctx.tenant == "beta").lower()

    alpha_again = desk_for(alpha)
    assert alpha_again.prop(pid)["item_count"] == 3
    still = alpha_again.call("GET", f"{base}/candidates")["data"]["items"]
    assert [c["status"] for c in still] == ["new"]


def test_already_said_loads_only_chunks_holding_a_query_word_and_a_bounded_number(
        alpha: TenantContext, monkeypatch: pytest.MonkeyPatch) -> None:
    from content0.db import models
    from content0.db.session import tenant_session
    from content0.properties import context
    from content0.properties.index import content_hash, replace_item_chunks

    wiring = install_deps()
    brand_id = make_brand(alpha, wiring)
    with tenant_session(alpha) as session:
        prop = models.Property(brand_id=brand_id, kind="blog", name="Blog", url="https://acme.example/blog",
                               status="ready")
        session.add(prop)
        session.flush()
        texts = [f"Notes on gardening tomatoes and watering plants, part {n}." for n in range(30)]
        texts += [f"How our release cycle went from fourteen days to three, part {n}." for n in range(4)]
        for index, text in enumerate(texts):
            item = models.PropertyItem(property_id=prop.id, brand_id=brand_id, url=f"https://acme.example/{index}",
                                       title=f"Post {index}", origin="feed", text=text,
                                       content_hash=content_hash(None, text), topics=[])
            session.add(item)
            session.flush()
            replace_item_chunks(session, item)

    ranked: list[int] = []
    real_rank = context.bm25_rank

    def counting_rank(query: str, documents: list[str]) -> list[tuple[float, int]]:
        ranked.append(len(documents))
        return real_rank(query, documents)

    monkeypatch.setattr(context, "bm25_rank", counting_rank)
    found = already_said(alpha, brand_id, "Why our release cycles are faster")
    assert found and all("release cycle" in hit.passage for hit in found)
    assert ranked == [4]                                  # the 30 gardening chunks were never loaded
    assert already_said(alpha, brand_id, "a an the") == [] and ranked == [4]   # no search term: no query

    monkeypatch.setattr(context, "MAX_CANDIDATE_CHUNKS", 2)
    assert len(already_said(alpha, brand_id, "release cycle", k=5)) == 2 and ranked[-1] == 2
