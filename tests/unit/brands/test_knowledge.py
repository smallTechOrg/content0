from __future__ import annotations

from content0.brands import knowledge, service, sources
from content0.contracts.api import PasteSourceCreate
from content0.tenancy.context import TenantContext


def paste(ctx: TenantContext, brand_id: str, title: str, text: str) -> str:
    return sources.add_source(ctx, brand_id, PasteSourceCreate(kind="paste", title=title, text=text)).id


def test_chunks_keep_paragraphs_together_and_split_long_ones_with_overlap() -> None:
    assert knowledge.chunk_text("") == []
    assert knowledge.chunk_text("One.\n\nTwo.") == ["One.\n\nTwo."]
    paragraphs = "\n\n".join(f"Paragraph {index} " + "word " * 80 for index in range(6))
    chunks = knowledge.chunk_text(paragraphs)
    assert len(chunks) > 1 and all(len(chunk) <= knowledge.CHUNK_SIZE for chunk in chunks)
    long = "".join(chr(97 + index % 26) for index in range(2000))
    pieces = knowledge.chunk_text(long)
    assert [len(piece) for piece in pieces] == [900, 900, 500]
    assert pieces[0][-150:] == pieces[1][:150]                       # 150 characters of overlap


def test_terms_are_lower_case_without_stop_words_or_short_words() -> None:
    assert knowledge.terms_of("The Pricing of our API is 42 EUR, via Stripe!") == ["pricing", "api", "eur", "stripe"]


def test_search_ranks_the_most_relevant_chunk_first_and_matches_prefixes(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    pricing = paste(alpha, brand, "Pricing", "Our pricing starts at forty euros per seat. Pricing is monthly.")
    paste(alpha, brand, "Voice", "We write in a calm, practical voice. Never shout. Seats are for people.")
    hits = knowledge.search(alpha, brand, "what is the pricing per seat?")
    assert [hit.title for hit in hits] == ["Pricing", "Voice"]         # "seat" matches "seats" as a prefix
    assert hits[0].source_id == pricing and hits[0].score > hits[1].score > 0
    assert "forty euros" in hits[0].text
    assert [hit.title for hit in knowledge.search(alpha, brand, "pricing", k=1)] == ["Pricing"]


def test_search_with_nothing_to_find_is_empty(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    assert knowledge.search(alpha, brand, "pricing") == []             # no sources at all
    paste(alpha, brand, "Voice", "We write in a calm, practical voice.")
    assert knowledge.search(alpha, brand, "zebra") == []
    assert knowledge.search(alpha, brand, "the of and") == []          # only stop words
    assert knowledge.search(alpha, brand, "") == []


def test_search_treats_markup_shaped_text_as_data(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    payload = "<script>alert('pwned')</script> launch plan \"onerror=x"
    paste(alpha, brand, "<img src=x onerror=1>", payload)
    hit = knowledge.search(alpha, brand, "launch")[0]
    assert hit.text == payload and hit.title == "<img src=x onerror=1>"


def test_overview_gives_the_first_chunk_of_the_newest_sources(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    assert knowledge.overview(alpha, brand) == []
    for index in range(4):
        paste(alpha, brand, f"Doc {index}", f"Opening of document {index}.\n\n" + "filler words here " * 120)
    hits = knowledge.overview(alpha, brand, k=3)
    assert [hit.title for hit in hits] == ["Doc 3", "Doc 2", "Doc 1"]
    assert all(hit.text.startswith("Opening of document") for hit in hits)


def test_deleting_or_replacing_a_source_updates_what_search_finds(alpha: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    source_id = paste(alpha, brand, "Pricing", "Pricing starts at forty euros.")
    assert len(knowledge.search(alpha, brand, "pricing")) == 1
    sources.refresh_source(alpha, brand, source_id)                    # re-ingest must not duplicate chunks
    assert len(knowledge.search(alpha, brand, "pricing")) == 1
    sources.delete_source(alpha, brand, source_id)
    assert knowledge.search(alpha, brand, "pricing") == []


def test_one_tenant_cannot_search_another_tenants_knowledge(alpha: TenantContext, beta: TenantContext) -> None:
    brand = service.create_brand(alpha, "Acme").id
    paste(alpha, brand, "Pricing", "Pricing starts at forty euros.")
    assert knowledge.search(beta, brand, "pricing") == []
    assert knowledge.overview(beta, brand) == []
    other = service.create_brand(beta, "Acme").id
    assert knowledge.search(beta, other, "pricing") == []
