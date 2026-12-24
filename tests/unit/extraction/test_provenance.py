"""Quote verification, provenance statuses and the refresh merge that keeps hand-edited values."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from content0.brands import provenance
from content0.brands.provenance import Evidence, SourceTexts, merge_with_base, quote_in_source, verify
from content0.clock import utc_now

SOURCE = """| Token | Hex | Role |
|---|---|---|
| Deep   Sea | #0B3954 | The  ground |
Headlines ExtraBold at about −3% tracking. Posts are 1080×1350 – “never” smaller.
<script>alert(1)</script> is just text here.
"""


@pytest.mark.parametrize("quote", [
    "| Deep Sea | #0B3954 | The ground |",          # the table row as written, spacing aside
    "deep sea #0b3954 the ground",                  # case and table bars do not matter
    "Headlines ExtraBold at about -3% tracking.",   # a plain hyphen for the typographic minus
    'Posts are 1080x1350 - "never" smaller',        # x for the multiplication sign, straight quotes
    "Headlines ExtraBold ... 1080×1350",            # an ellipsis: both parts occur, in order
    "<script>alert(1)</script> is just text here.",
])
def test_a_quote_that_occurs_in_the_source_is_found(quote: str) -> None:
    assert quote_in_source(quote, SOURCE)


@pytest.mark.parametrize("quote", [
    "Headlines are set in ExtraBold",               # reworded
    "1080×1350 ... Headlines ExtraBold",            # parts in the wrong order
    "#0B3955",                                      # one digit off
    "", "  ", "a",                                  # nothing to check
])
def test_a_quote_that_does_not_occur_is_rejected(quote: str) -> None:
    assert not quote_in_source(quote, SOURCE)


def test_verify_marks_source_inferred_and_relocated_quotes() -> None:
    texts = SourceTexts({"src_a": SOURCE, "src_b": "The safe margin is 48 px."})
    now = utc_now()
    found = verify(Evidence(quote="Deep Sea | #0B3954", source_id="src_a"), texts, now)
    assert (found.status, found.source_id, found.note) == ("source", "src_a", None)

    relocated = verify(Evidence(quote="The safe margin is 48 px.", source_id="src_a"), texts, now)
    assert (relocated.status, relocated.source_id) == ("source", "src_b")      # the id was wrong, the quote is real

    missing = verify(Evidence(quote="Margins are 64 px.", source_id="src_b"), texts, now)
    assert (missing.status, missing.source_id, missing.note) == ("inferred", None, provenance.NOTE_NOT_FOUND)
    assert missing.quote == "Margins are 64 px."

    judged = verify(Evidence(quote="about −3% tracking", source_id="src_a", inferred=True), texts, now)
    assert (judged.status, judged.source_id, judged.note) == ("inferred", "src_a", provenance.NOTE_JUDGEMENT)

    bare = verify(None, texts, now)
    assert (bare.status, bare.quote, bare.note) == ("inferred", None, provenance.NOTE_NO_EVIDENCE)


def test_evidence_parsing_is_tolerant() -> None:
    assert Evidence.parse(None) is None and Evidence.parse({}) is None and Evidence.parse({"quote": " "}) is None
    assert Evidence.parse("a bare quote") == Evidence(quote="a bare quote")
    parsed = Evidence.parse({"quote": " x y ", "source_id": 7, "inferred": "yes"})
    assert parsed == Evidence(quote="x y", source_id=None, inferred=False)
    assert len(Evidence.parse({"quote": "q" * 5000}).quote) == 600  # type: ignore[union-attr]


def test_build_provenance_gives_every_group_one_status() -> None:
    defaults = {"profile": {"name": "Acme", "summary": ""},
                "design_system": {"margins": {"safe_px": 48}, "palette": [], "default_mode": None}}
    document = {"profile": {"name": "Acme", "summary": "Makes drones."},
                "design_system": {"margins": {"safe_px": 48}, "default_mode": None,
                                  "palette": [{"token": "sea", "hex": "#0B3954"}, {"token": "sky", "hex": "#0B3955"}]}}
    evidence = {"/design_system/palette/0": Evidence(quote="Deep Sea | #0B3954", source_id="src_a"),
                "/design_system/palette/1": Evidence(quote="Sky is #0B3955", source_id="src_a")}
    filled = {"/profile/summary", "/design_system/margins", "/design_system/palette/0", "/design_system/palette/1"}
    entries = provenance.build_provenance(document, defaults, evidence, filled, SourceTexts({"src_a": SOURCE}),
                                          utc_now())
    assert {pointer: entry.status for pointer, entry in entries.items()} == {
        "/profile/name": "default",                   # not supplied by the model
        "/profile/summary": "inferred",               # supplied without evidence
        "/design_system/margins": "default",          # supplied, but exactly the neutral default
        "/design_system/default_mode": "default",
        "/design_system/palette/0": "source",
        "/design_system/palette/1": "inferred",       # the quote is not in the source
    }
    assert entries["/design_system/palette/1"].note == provenance.NOTE_NOT_FOUND


# --- refresh ----------------------------------------------------------------------------------------------

def entry(status: str) -> dict[str, Any]:
    return {"status": status, "updated_at": "2026-01-01T00:00:00Z"}


def base_document() -> dict[str, Any]:
    return {
        "profile": {"name": "Acme", "summary": "Hand-written summary.", "goals": ["reach"]},
        "design_system": {
            "margins": {"safe_px": 64, "gutter_px": 24},
            "default_mode": "dark",
            "palette": [{"token": "night", "hex": "#101820"}, {"token": "flame", "hex": "#FF0000"},
                        {"token": "mine", "hex": "#123123"}, {"token": "old", "hex": "#999999"}],
            "modes": {"dark": {"label": "Dark", "roles": {"ground": "night"}}},
        },
    }


def test_refresh_keeps_manual_values_and_lists_every_difference() -> None:
    base = base_document()
    base_provenance = {
        "/profile/summary": entry("manual"), "/profile/goals": entry("source"),
        "/design_system/margins": entry("manual"), "/design_system/default_mode": entry("source"),
        "/design_system/palette/0": entry("source"), "/design_system/palette/1": entry("manual"),
        "/design_system/palette/2": entry("manual"), "/design_system/palette/3": entry("source"),
        "/design_system/modes/dark": entry("source"),
    }
    new = copy.deepcopy(base)
    new["profile"]["summary"] = "What the sources say now."
    new["profile"]["goals"] = ["reach", "trust"]
    new["design_system"]["margins"] = {"safe_px": 48, "gutter_px": 24}
    new["design_system"]["default_mode"] = None
    # the model lists the colours in another order, changes flame, drops "mine" and "old", adds "paper"
    new["design_system"]["palette"] = [{"token": "paper", "hex": "#F2F2F2"}, {"token": "flame", "hex": "#E4572E"},
                                       {"token": "night", "hex": "#101820"}]
    new_provenance = {pointer: entry("source") for pointer in (
        "/profile/summary", "/profile/goals", "/design_system/margins", "/design_system/default_mode",
        "/design_system/palette/0", "/design_system/palette/1", "/design_system/palette/2",
        "/design_system/modes/dark")}

    merged = merge_with_base(new, new_provenance, base, base_provenance)
    changes = {change.path: change for change in merged.changes}

    # hand-edited groups keep the person's value; the source's value is offered as ``after``
    assert merged.document["profile"]["summary"] == "Hand-written summary."
    assert changes["/profile/summary"].model_dump() == {
        "path": "/profile/summary", "before": "Hand-written summary.", "after": "What the sources say now.",
        "kept_manual": True}
    assert merged.document["design_system"]["margins"]["safe_px"] == 64
    assert changes["/design_system/margins"].kept_manual and changes["/design_system/margins"].after["safe_px"] == 48
    assert merged.provenance["/design_system/margins"]["status"] == "manual"

    # groups nobody edited take the new value
    assert merged.document["profile"]["goals"] == ["reach", "trust"] and not changes["/profile/goals"].kept_manual
    assert merged.document["design_system"]["default_mode"] is None
    assert changes["/design_system/default_mode"].before == "dark"

    # the palette keeps the order of the current version; items are matched by token, not by position
    assert [colour["token"] for colour in merged.document["design_system"]["palette"]] == [
        "night", "flame", "mine", "paper"]
    assert "/design_system/palette/0" not in changes                               # night: only moved
    flame = changes["/design_system/palette/1"]
    assert flame.kept_manual and flame.before["hex"] == "#FF0000" and flame.after["hex"] == "#E4572E"
    assert merged.document["design_system"]["palette"][1]["hex"] == "#FF0000"
    mine = changes["/design_system/palette/2"]                                     # hand-made colour: kept
    assert mine.kept_manual and mine.before["token"] == "mine" and mine.after is None
    removed = [change for change in merged.changes if change.before == {"token": "old", "hex": "#999999"}]
    assert len(removed) == 1 and removed[0].after is None and not removed[0].kept_manual
    added = changes["/design_system/palette/3"]
    assert added.before is None and added.after["token"] == "paper" and not added.kept_manual
    assert merged.provenance["/design_system/palette/3"]["status"] == "source"
    assert merged.provenance["/design_system/palette/2"]["status"] == "manual"
    assert "/design_system/modes/dark" not in changes
    assert new["profile"]["summary"] == "What the sources say now."               # the input is not modified


def test_refresh_with_nothing_new_reports_no_change_and_keeps_manual_marks() -> None:
    base = base_document()
    base_provenance = {"/profile/summary": entry("manual"), "/design_system/palette/0": entry("manual")}
    merged = merge_with_base(copy.deepcopy(base), {"/profile/summary": entry("source"),
                                                   "/design_system/palette/0": entry("source"),
                                                   "/design_system/margins": entry("default")},
                             base, base_provenance)
    assert merged.changes == [] and merged.document == base
    assert merged.provenance["/profile/summary"]["status"] == "manual"            # still the person's value
    assert merged.provenance["/design_system/palette/0"]["status"] == "manual"
    assert merged.provenance["/design_system/margins"]["status"] == "default"


def test_refresh_handles_groups_that_appear_and_disappear() -> None:
    base = {"profile": {"name": "Acme"},
            "design_system": {"modes": {"dark": {"label": "Dark"}, "mine": {"label": "Mine"},
                                        "gone": {"label": "Gone"}}}}
    new = {"profile": {"name": "Acme"}, "design_system": {"modes": {"dark": {"label": "Dark"},
                                                                    "light": {"label": "Light"}}}}
    merged = merge_with_base(new, {"/design_system/modes/light": entry("source")}, base,
                             {"/design_system/modes/mine": entry("manual")})
    changes = {change.path: change for change in merged.changes}
    assert set(merged.document["design_system"]["modes"]) == {"dark", "light", "mine"}
    assert changes["/design_system/modes/mine"].kept_manual and changes["/design_system/modes/mine"].after is None
    assert changes["/design_system/modes/gone"].model_dump() == {
        "path": "/design_system/modes/gone", "before": {"label": "Gone"}, "after": None, "kept_manual": False}
    assert changes["/design_system/modes/light"].before is None
    assert merged.provenance["/design_system/modes/mine"]["status"] == "manual"
