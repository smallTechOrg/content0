"""Step ``save``: de-duplicated against the brand's notes; what a person set is never overwritten (A55, A101)."""

from __future__ import annotations

from content0.agent.learning.distil import LearnedNote
from content0.agent.learning.service import MIN_EVIDENCE, save_learned
from content0.tenancy.context import TenantContext
from tests.unit.learning import helpers


def test_new_notes_get_evidence_counted_by_code_and_need_two_posts(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    written, kept = save_learned(alpha, brand_id, [
        LearnedNote("Headlines are cut to one clause", ["po_1", "po_2", "po_2", "po_3"]),
        LearnedNote("Seen once only", ["po_4"]),
    ], total=9, job_id="job_1")
    rows = helpers.notes(alpha, brand_id)
    assert MIN_EVIDENCE == 2 and kept == 0 and written == [rows[0].id] and len(rows) == 1
    assert rows[0].evidence == {"summary": "3 of 9 posts", "count": 3, "total": 9,
                                "post_ids": ["po_1", "po_2", "po_3"]}
    assert rows[0].enabled and rows[0].origin == "learned" and rows[0].job_id == "job_1"


def test_a_note_learned_again_gains_evidence_and_keeps_its_text_and_switch(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    same = helpers.note(alpha, brand_id, "Headlines are cut to one clause.", count=2, total=4,
                        post_ids=["po_1", "po_2"])
    written, _ = save_learned(alpha, brand_id, [LearnedNote("headlines are cut to one clause", ["po_2", "po_5"])],
                              total=3, job_id="job_2")
    row = helpers.notes(alpha, brand_id)[0]
    assert written == [same] and len(helpers.notes(alpha, brand_id)) == 1
    assert row.text == "Headlines are cut to one clause." and row.enabled
    assert row.evidence == {"summary": "3 of 7 posts", "count": 3, "total": 7, "post_ids": ["po_1", "po_2", "po_5"]}


def test_an_edited_or_switched_off_note_is_never_overwritten_re_enabled_or_restated(alpha: TenantContext) -> None:
    brand_id = helpers.brand(alpha)
    edited = helpers.note(alpha, brand_id, "Our headlines stay under six words", origin="edited")
    off = helpers.note(alpha, brand_id, "Every caption ends with a question", enabled=False)
    before = {row.id: (row.text, row.enabled, row.origin, row.evidence) for row in helpers.notes(alpha, brand_id)}
    written, kept = save_learned(alpha, brand_id, [
        LearnedNote("Headlines are kept short", ["po_1", "po_2"], same_as=edited),
        LearnedNote("Every caption ends with a question.", ["po_1", "po_2", "po_3"]),
        LearnedNote("every caption ends with a question", ["po_4", "po_5"]),
    ], total=5, job_id="job_3")
    after = {row.id: (row.text, row.enabled, row.origin, row.evidence) for row in helpers.notes(alpha, brand_id)}
    assert written == [] and kept == 3 and after == before
    assert after[off][1] is False


def test_saving_is_bounded_per_run(alpha: TenantContext) -> None:
    from content0.agent.learning import service

    brand_id = helpers.brand(alpha)
    many = [LearnedNote(f"Distinct preference {word}", ["po_1", "po_2"])
            for word in ("alpha bravo", "charlie delta", "echo foxtrot", "golf hotel", "india juliet", "kilo lima",
                         "mike november", "oscar papa", "quebec romeo", "sierra tango", "uniform victor", "whiskey x")]
    written, _ = save_learned(alpha, brand_id, many, total=2, job_id=None)
    assert len(written) == service.MAX_NEW_PER_RUN
