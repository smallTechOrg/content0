"""A221: the LinkedIn page publisher is dormant by default, even with Zer0 configured and a page lent."""

from __future__ import annotations

from tests.unit.posts.helpers import make_brand, seed_post


def test_by_default_there_is_no_publisher_and_no_linkedin_entry(zer0, person, wiring, api) -> None:  # noqa: ANN001
    editor = person("priya@smalltech.in", role="admin")
    zer0.connect("linkedin", {"linkedin:post", "linkedin:read"}, tenant=editor.tenant)
    client = api(editor)
    session = client.get("/api/session").json()["data"]
    assert session["capabilities"]["linkedin_api"] is False
    assert session["connections"]["publisher"]["state"] == "not_connected"
    assert wiring.providers.publisher.key == "zernio"           # A223: the posting service, not connected
    brand_id = make_brand(editor, wiring)
    post_id = seed_post(editor, wiring, brand_id, status="approved", channels=("linkedin",)).id
    state = client.get(f"/api/posts/{post_id}/publishing").json()["data"]
    assert state["publisher_channels"] == []
    assert client.post(f"/api/posts/{post_id}/publications/linkedin/publish").status_code == 409
    prop = client.post("/api/properties", json={"brand_id": brand_id, "kind": "linkedin",
                                                "url": "https://www.linkedin.com/company/example"}).json()["data"]
    refused = client.post(f"/api/properties/{prop['id']}/read-linkedin")
    assert refused.status_code == 409 and "switched off" in refused.json()["error"]["message"]
