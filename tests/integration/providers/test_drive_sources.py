"""Google Docs and Drive files as brand sources, read with a Drive token borrowed from Zer0."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from content0.providers.base import SourceError
from content0.providers.zer0.drive import drive_file_id
from content0.tenancy.context import TenantContext
from tests.fakes import fake_google
from tests.fakes.fake_google import FakeGoogle
from tests.fakes.fake_zer0 import FakeZer0
from tests.integration.providers.conftest import add_source, ingest, new_brand

Api = Callable[[TenantContext], TestClient]


@pytest.mark.parametrize(("link", "expected"), [
    ("https://docs.google.com/document/d/1DocBrandNotes0123456789/edit?usp=sharing", "1DocBrandNotes0123456789"),
    ("https://docs.google.com/spreadsheets/u/0/d/1SheetPalette0123456789/edit#gid=0", "1SheetPalette0123456789"),
    ("https://docs.google.com/presentation/d/1Slides0123456789abcd/view", "1Slides0123456789abcd"),
    ("https://drive.google.com/file/d/1DocxGuide0123456789abc/view?usp=drive_link", "1DocxGuide0123456789abc"),
    ("https://drive.google.com/open?id=1DocxGuide0123456789abc", "1DocxGuide0123456789abc"),
])
def test_docs_and_drive_links_name_a_file(link: str, expected: str) -> None:
    assert drive_file_id(link) == expected


def test_a_link_that_is_not_a_drive_file_is_refused_in_plain_words() -> None:
    with pytest.raises(SourceError) as raised:
        drive_file_id("https://example.com/document/d/1DocBrandNotes0123456789")
    assert raised.value.message == "This is not a Google Docs, Sheets, Slides or Drive file link."


def test_docs_sheets_and_word_files_are_read_and_private_or_unreadable_ones_fail_in_plain_words(
        zer0: FakeZer0, google: FakeGoogle, person: Callable[..., TenantContext], api: Api) -> None:
    ctx = person()
    zer0.connect("google", {"google:drive.read"})
    client = api(ctx)
    brand = new_brand(client)
    doc = add_source(client, brand, "google_doc", f"https://docs.google.com/document/d/{fake_google.DOC_ID}/edit")
    sheet = add_source(client, brand, "google_doc",
                       f"https://docs.google.com/spreadsheets/d/{fake_google.SHEET_ID}/edit")
    docx = add_source(client, brand, "google_doc", f"https://drive.google.com/file/d/{fake_google.DOCX_ID}/view")
    image = add_source(client, brand, "google_doc", f"https://drive.google.com/file/d/{fake_google.IMAGE_ID}/view")
    private = add_source(client, brand, "google_doc",
                         f"https://docs.google.com/document/d/{fake_google.PRIVATE_ID}/edit")
    assert doc["status"] == "pending"

    views = ingest(ctx, brand)

    assert views[doc["id"]].status == "ready" and views[doc["id"]].title == "Brand notes"
    assert "Gold Master #C9903C is the accent." in views[doc["id"]].preview
    assert views[sheet["id"]].status == "ready" and "Gold Master,#C9903C" in views[sheet["id"]].preview
    assert views[docx["id"]].status == "ready"
    assert "Headlines are set in Montserrat Bold." in views[docx["id"]].preview
    assert views[image["id"]].status == "failed" and views[image["id"]].error.startswith(
        "This kind of Drive file cannot be read.")
    assert views[private["id"]].status == "failed"
    assert views[private["id"]].error == "This file is not shared with priya@smalltech.in, or it no longer exists."

    exports = [request for request in google.requests if request.url.path.endswith("/export")]
    assert {request.url.params["mimeType"] for request in exports} == {"text/plain", "text/csv"}
    assert all(request.headers["authorization"] == f"Bearer google-token-for-{ctx.actor.sub}"
               for request in google.requests)


def test_a_google_doc_without_the_connection_waits_with_zer0s_reason(
        zer0: FakeZer0, google: FakeGoogle, person: Callable[..., TenantContext], api: Api) -> None:
    ctx = person()
    client = api(ctx)
    brand = new_brand(client)
    doc = add_source(client, brand, "google_doc", f"https://docs.google.com/document/d/{fake_google.DOC_ID}/edit")

    view = ingest(ctx, brand)[doc["id"]]

    assert view.status == "needs_connection"
    assert view.connection is not None and view.connection.target == "google"
    assert view.connection.state.state == "not_connected"
    assert view.connection.state.action_url == "https://zer0.test/admin/t/smalltech/connections"
    assert view.connection.alternatives == "Download the document as PDF and upload it, or paste its text."
    assert google.requests == []

    zer0.connect("google", {"google:drive.read"})                             # an admin connects it in Zer0
    refreshed = client.post(f"/api/brands/{brand}/sources/{doc['id']}/refresh").json()["data"]
    assert refreshed["status"] == "pending"
    assert ingest(ctx, brand)[doc["id"]].status == "ready"


def test_zer0_unavailable_leaves_the_source_waiting_to_be_read_again(
        zer0: FakeZer0, google: FakeGoogle, person: Callable[..., TenantContext], api: Api) -> None:
    ctx = person()
    zer0.connect("google", {"google:drive.read"})
    zer0.exchange_down = True
    client = api(ctx)
    brand = new_brand(client)
    doc = add_source(client, brand, "google_doc", f"https://docs.google.com/document/d/{fake_google.DOC_ID}/edit")

    view = ingest(ctx, brand)[doc["id"]]
    assert (view.status, view.error) == ("pending", "Zer0 could not reach the provider. Try again shortly.")

    zer0.exchange_down = False
    assert ingest(ctx, brand)[doc["id"]].status == "ready"
