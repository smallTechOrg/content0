from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select

from content0.brands import knowledge, service, sources
from content0.brands.sources import UploadedFile
from content0.contracts.api import GoogleDocSourceCreate, LinkSourceCreate, PasteSourceCreate
from content0.db.models import BrandSource, KnowledgeChunk
from content0.db.session import tenant_session
from content0.deps import Deps
from content0.errors import AppError, NotFound
from content0.providers.base import SourceContent, SourceError, SourceRef
from content0.providers.not_connected import ALTERNATIVES
from content0.tenancy.context import TenantContext
from tests.unit.brands.helpers import FakeWeb, long_text, make_pdf

SITE = "https://acme.example.com"


def link(kind: str, url: str, title: str | None = None) -> LinkSourceCreate:
    return LinkSourceCreate(kind=kind, url=url, title=title)  # type: ignore[arg-type]


def ingest(ctx: TenantContext, brand: str, deps: Deps, ids: list[str] | None = None) -> dict[str, object]:
    result = asyncio.run(sources.ingest_pending(ctx, brand, deps.providers, ids))
    return {source.id: source for source in result}


def test_pasted_text_is_ready_at_once_with_a_preview_and_chunks(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    text = "Our voice is calm. " * 40
    source = sources.add_source(alpha, brand, PasteSourceCreate(kind="paste", title="Voice", text=text))
    assert (source.kind, source.status, source.title, source.locator, source.error) == (
        "paste", "ready", "Voice", None, None)
    assert source.chars == len(text.strip()) and source.preview == text.strip()[:300] and source.fetched_at
    assert source.connection is None
    with tenant_session(alpha) as session:
        row = session.get(BrandSource, source.id)
        assert row.added_by_email == alpha.actor.email and len(row.content_hash) == 64
        assert session.scalar(select(func.count(KnowledgeChunk.id))) >= 1
    assert service.get_brand(alpha, brand).source_count == 1


def test_an_uploaded_document_is_parsed_and_its_original_kept(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    pdf = make_pdf("The headline font weight is 800")
    source = sources.add_upload(alpha, brand, UploadedFile("Guidelines.PDF", "application/pdf", pdf))
    assert (source.kind, source.status, source.title) == ("upload", "ready", "Guidelines.PDF")
    assert "font weight is 800" in source.preview
    with tenant_session(alpha) as session:
        file_id = session.get(BrandSource, source.id).file_id
    assert deps.files.read(alpha, file_id) == pdf and deps.files.info(alpha, file_id).kind == "source_upload"
    notes = UploadedFile("notes.md", "text/markdown", b"# Notes\n\nShort.")
    titled = sources.add_upload(alpha, brand, notes, "My notes")
    assert (titled.title, titled.status, titled.preview) == ("My notes", "ready", "# Notes\n\nShort.")
    assert knowledge.search(alpha, brand, "headline weight")[0].source_id == source.id


def test_an_upload_with_no_readable_text_comes_back_failed_with_a_reason(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    source = sources.add_upload(alpha, brand, UploadedFile("scan.pdf", "application/pdf", b"%PDF-1.4\ngarbage"))
    assert (source.status, source.chars, source.preview) == ("failed", 0, "") and "could not be read" in source.error
    blank = sources.add_upload(alpha, brand, UploadedFile("blank.txt", "text/plain", b" \n "))
    assert blank.status == "failed" and "empty" in blank.error


def test_uploads_of_other_types_or_over_the_limit_are_refused_and_leave_nothing_behind(
        alpha: TenantContext, deps: Deps, monkeypatch: pytest.MonkeyPatch) -> None:
    brand = service.create_brand(alpha, "Acme").id
    for name, data in (("deck.pptx", b"PK\x03\x04"), ("page.html", b"<p>x</p>"), ("fake.pdf", b"plain words")):
        with pytest.raises(AppError) as error:
            sources.add_upload(alpha, brand, UploadedFile(name, "application/octet-stream", data))
        assert (error.value.code, error.value.status) == ("unsupported_file", 415)
    monkeypatch.setenv("CONTENT0_MAX_UPLOAD_MB", "1")
    from content0.config import reset_settings
    reset_settings()
    with pytest.raises(AppError) as error:
        sources.add_upload(alpha, brand, UploadedFile("big.txt", "text/plain", b"a" * (1024 * 1024 + 1)))
    assert (error.value.code, error.value.status) == ("file_too_large", 413)
    assert sources.list_sources(alpha, brand) == []


def test_links_come_back_pending_and_local_addresses_are_refused(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    page = sources.add_source(alpha, brand, link("url", " https://Example.com/about#team "))
    assert (page.status, page.locator, page.title, page.chars) == (
        "pending", "https://Example.com/about", "https://Example.com/about", 0)
    site = sources.add_source(alpha, brand, link("website", "https://example.com", "Our site"))
    assert (site.kind, site.status, site.title, site.locator) == ("website", "pending", "Our site", "https://example.com/")
    for url in ("http://localhost:8010/", "http://127.0.0.1/", "http://10.0.0.8/x", "http://169.254.169.254/"):
        with pytest.raises(AppError) as error:
            sources.add_source(alpha, brand, link("url", url))
        assert (error.value.code, error.value.status) == ("source_blocked", 422)
    for url in ("ftp://example.com", "example.com/page", "javascript:alert(1)"):
        with pytest.raises(AppError) as error:
            sources.add_source(alpha, brand, link("website", url))
        assert (error.value.code, error.value.status) == ("validation_error", 422)
    assert len(sources.list_sources(alpha, brand)) == 2


@pytest.mark.parametrize("kind,target", [("google_doc", "google"), ("figma", "figma")])
def test_a_source_that_needs_a_zer0_connection_is_a_visible_state_with_a_way_forward(
        alpha: TenantContext, deps: Deps, kind: str, target: str) -> None:
    brand = service.create_brand(alpha, "Acme").id
    body = GoogleDocSourceCreate(kind="google_doc", url="https://docs.example.com/document/d/abc")
    if kind == "figma":
        from content0.contracts.api import FigmaSourceCreate
        body = FigmaSourceCreate(kind="figma", url="https://www.figma.example.com/file/abc")  # type: ignore[assignment]
    source = sources.add_source(alpha, brand, body)
    assert source.status == "needs_connection" and source.error is None
    assert source.connection.target == target and source.connection.state.state == "not_connected"
    assert source.connection.alternatives == ALTERNATIVES[kind] and "upload" in source.connection.alternatives
    after = ingest(alpha, brand, deps)[source.id]
    assert after.status == "needs_connection" and after.connection is not None      # skipped, never failed
    assert sources.refresh_source(alpha, brand, source.id).status == "needs_connection"
    assert sources.usable_source_count(alpha, brand) == 0


def test_ingestion_fetches_pending_links_and_a_bad_one_does_not_stop_the_rest(alpha: TenantContext, deps: Deps,
                                                                             web: FakeWeb) -> None:
    brand = service.create_brand(alpha, "Acme").id
    web.html(f"{SITE}/", "<title>Acme</title><style>a{color:#ff6600}</style><main><p>" + long_text("home")
             + "</p><a href='/about'>About</a></main>")
    web.html(f"{SITE}/about", "<title>About</title><main><p>" + long_text("about") + "</p></main>")
    web.html(f"{SITE}/pricing", "<title>Pricing page</title><p>" + long_text("pricing") + "</p>")
    web.pages[f"{SITE}/guide.pdf"] = (200, {"content-type": "application/pdf"}, make_pdf(long_text("pdf", 30)))
    site = sources.add_source(alpha, brand, link("website", f"{SITE}/"))
    page = sources.add_source(alpha, brand, link("url", f"{SITE}/pricing"))
    pdf = sources.add_source(alpha, brand, link("url", f"{SITE}/guide.pdf", "Guide"))
    gone = sources.add_source(alpha, brand, link("website", "https://gone.example.org/"))
    missing = sources.add_source(alpha, brand, link("url", f"{SITE}/nope"))
    doc = sources.add_source(alpha, brand, GoogleDocSourceCreate(kind="google_doc", url="https://docs.example.com/d/1"))
    paste = sources.add_source(alpha, brand, PasteSourceCreate(kind="paste", title="Note", text="Already here."))

    result = ingest(alpha, brand, deps)
    assert len(result) == 7
    assert {key: result[key].status for key in (site.id, page.id, pdf.id, paste.id)} == dict.fromkeys(
        (site.id, page.id, pdf.id, paste.id), "ready")
    assert result[gone.id].status == "failed" and "could not be found" in result[gone.id].error
    assert result[missing.id].status == "failed" and "HTTP 404" in result[missing.id].error
    assert result[doc.id].status == "needs_connection"
    assert "home0" in result[site.id].preview and result[pdf.id].title == "Guide"
    with tenant_session(alpha) as session:
        row = session.get(BrandSource, site.id)
        assert row.harvest["pages"] == [f"{SITE}/", f"{SITE}/about"]
        assert row.harvest["colors"] == [{"hex": "#FF6600", "count": 1, "where": "color"}]
        assert session.get(BrandSource, page.id).harvest == {}
    assert {hit.source_id for hit in knowledge.search(alpha, brand, "about5")} == {site.id}
    assert sources.usable_source_count(alpha, brand) == 4

    requests_before = len(web.requests)
    ingest(alpha, brand, deps)                                      # nothing is pending: nothing is fetched again
    assert len(web.requests) == requests_before


def test_ingestion_can_be_limited_to_chosen_sources_and_refresh_fetches_again(alpha: TenantContext, deps: Deps,
                                                                             web: FakeWeb) -> None:
    brand = service.create_brand(alpha, "Acme").id
    web.html(f"{SITE}/a", "<p>" + long_text("first") + "</p>")
    web.html(f"{SITE}/b", "<p>" + long_text("second") + "</p>")
    a = sources.add_source(alpha, brand, link("url", f"{SITE}/a"))
    b = sources.add_source(alpha, brand, link("url", f"{SITE}/b"))
    only = ingest(alpha, brand, deps, [a.id])
    assert list(only) == [a.id] and only[a.id].status == "ready"
    assert sources.get_source(alpha, brand, b.id).status == "pending"

    web.html(f"{SITE}/a", "<p>" + long_text("changed") + "</p>")
    assert sources.refresh_source(alpha, brand, a.id).status == "pending"
    assert "changed0" in ingest(alpha, brand, deps, [a.id])[a.id].preview
    assert knowledge.search(alpha, brand, "first1") == [] and knowledge.search(alpha, brand, "changed1")
    del web.pages[f"{SITE}/a"]
    sources.refresh_source(alpha, brand, a.id)
    failed = ingest(alpha, brand, deps, [a.id])[a.id]
    assert failed.status == "failed" and "changed0" in failed.preview     # the last good text is kept


def test_ingestion_never_raises_for_a_provider_that_blows_up(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    source = sources.add_source(alpha, brand, link("url", "https://example.com/x"))

    class Broken:
        kinds = frozenset({"url"})

        async def fetch(self, ctx: TenantContext, ref: SourceRef) -> SourceContent:
            raise RuntimeError("secret internal detail")

    deps.providers._by_kind["url"] = Broken()  # type: ignore[assignment]
    after = ingest(alpha, brand, deps)[source.id]
    assert after.status == "failed" and after.error == "This source could not be read."
    with pytest.raises(NotFound):
        asyncio.run(sources.ingest_pending(alpha, "br_missing", deps.providers))


def test_the_standalone_provider_reads_each_of_its_kinds(alpha: TenantContext, deps: Deps, web: FakeWeb) -> None:
    provider = deps.providers.source_provider("paste")
    assert provider.kinds == {"paste", "upload", "url", "website"} and provider.state(alpha).state == "connected"
    pasted = asyncio.run(provider.fetch(alpha, SourceRef(kind="paste", title="T", text=" hello ")))
    assert (pasted.title, pasted.text, pasted.harvest) == ("T", "hello", {})
    stored = deps.files.put(alpha, kind="source_upload", data=b"# Heading\n\nBody", ext="md", mime="text/markdown")
    uploaded = asyncio.run(provider.fetch(alpha, SourceRef(kind="upload", title="Doc", file_id=stored.id)))
    assert uploaded.text == "# Heading\n\nBody"
    for ref in (SourceRef(kind="paste", text="  "), SourceRef(kind="upload"), SourceRef(kind="url"),
                SourceRef(kind="upload", file_id="f_missing"), SourceRef(kind="figma", locator="https://x.example.com"),
                SourceRef(kind="url", locator="http://127.0.0.1/admin")):
        with pytest.raises(AppError):
            asyncio.run(provider.fetch(alpha, ref))
    with pytest.raises(SourceError) as error:
        asyncio.run(provider.fetch(alpha, SourceRef(kind="website", locator="http://192.168.0.1/")))
    assert error.value.code == "source_blocked"


def test_deleting_a_source_removes_its_chunks_and_its_uploaded_file(alpha: TenantContext, deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    source = sources.add_upload(alpha, brand, UploadedFile("n.txt", "text/plain", b"Pricing is forty euros."))
    with tenant_session(alpha) as session:
        file_id = session.get(BrandSource, source.id).file_id
    sources.delete_source(alpha, brand, source.id)
    assert sources.list_sources(alpha, brand) == [] and knowledge.search(alpha, brand, "pricing") == []
    with tenant_session(alpha) as session:
        assert session.scalar(select(func.count(KnowledgeChunk.id))) == 0
    with pytest.raises(NotFound):
        deps.files.info(alpha, file_id)
    with pytest.raises(NotFound):
        sources.delete_source(alpha, brand, source.id)


def test_sources_of_one_tenant_are_out_of_reach_for_another(alpha: TenantContext, beta: TenantContext,
                                                           deps: Deps) -> None:
    brand = service.create_brand(alpha, "Acme").id
    source = sources.add_source(alpha, brand, PasteSourceCreate(kind="paste", title="Secret", text="Alpha only."))
    other = service.create_brand(beta, "Beta Co").id
    for call in (lambda: sources.list_sources(beta, brand),
                 lambda: sources.add_source(beta, brand, PasteSourceCreate(kind="paste", title="x", text="y")),
                 lambda: sources.add_upload(beta, brand, UploadedFile("a.txt", "text/plain", b"x")),
                 lambda: sources.refresh_source(beta, brand, source.id),
                 lambda: sources.delete_source(beta, brand, source.id),
                 lambda: sources.get_source(beta, other, source.id),          # alpha's source under beta's brand
                 lambda: asyncio.run(sources.ingest_pending(beta, brand, deps.providers))):
        with pytest.raises(NotFound):
            call()
    assert asyncio.run(sources.ingest_pending(beta, other, deps.providers, [source.id])) == []
    assert [item.title for item in sources.list_sources(alpha, brand)] == ["Secret"]
