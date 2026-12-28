"""Quote verification and the merge with manual edits (A19, A20).

Two jobs:

* ``build_provenance``: one ``ProvenanceEntry`` per editable group of a proposed document. A claim "from
  source" needs its quote to occur in a source text; otherwise the group is marked ``inferred``.
* ``merge_with_base``: on a refresh, compare the proposal with the current version group by group, list the
  differences and keep the values a person set by hand.
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from content0.brands.service import TAKEN_PREFIX, group_pointers, resolve_pointer
from content0.contracts.api import ProposalChange
from content0.contracts.brand import ProvenanceEntry

NOTE_NOT_FOUND = "the quoted text was not found in the source"
NOTE_JUDGEMENT = "a judgement based on this passage"
NOTE_NO_EVIDENCE = "no supporting passage was given"
MIN_QUOTE_CHARS = 3
MIN_PART_CHARS = 3

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"', ord("×"): "x"}
_MARKUP = re.compile(r"[|*`_>]+")
_SPACE = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"\.{3,}|…|\[\s*\.{3}\s*\]")
_EDGE = " \t\r\n\"'.,;:"

# Lists whose items are one group each, with the field that identifies an item across two documents.
_LIST_IDENTITY: dict[str, str] = {
    "/design_system/palette": "token",
    "/design_system/sizes": "key",
    "/design_system/preflight": "rule",
    "/design_system/color_rules": "kind",
    "/design_system/anatomy/regions": "part",
    "/design_system/visuals/allowed": "type",
}
ABSENT = object()


# --- quote verification -----------------------------------------------------------------------------------

def normalise(text: str) -> str:
    """Case, whitespace, typographic variants and light markup (table bars, emphasis marks) removed."""
    text = unicodedata.normalize("NFKC", text or "").translate(_DASHES).translate(_QUOTES)
    text = _MARKUP.sub(" ", text)
    return _SPACE.sub(" ", text).strip().casefold()


def quote_in_source(quote: str, source_text: str) -> bool:
    """True when the quote occurs in the source text (whitespace and case normalised).

    A quote with an ellipsis is accepted when every part occurs, in order."""
    return _occurs(quote, normalise(source_text))


def _occurs(quote: str, haystack: str) -> bool:
    parts = [normalise(part).strip(_EDGE) for part in _ELLIPSIS.split(quote or "")]
    parts = [part for part in parts if part]
    if not parts or sum(len(part) for part in parts) < MIN_QUOTE_CHARS:
        return False
    position = 0
    for part in parts:
        if len(part) < MIN_PART_CHARS and len(parts) > 1:
            continue
        found = haystack.find(part, position)
        if found == -1:
            return False
        position = found + len(part)
    return True


class SourceTexts:
    """The usable source texts of one run, normalised once."""

    def __init__(self, texts: dict[str, str]) -> None:
        self._normalised = {source_id: normalise(text) for source_id, text in texts.items()}

    def locate(self, quote: str, source_id: str | None) -> str | None:
        """The id of the source the quote occurs in: the named one first, then any other; else None."""
        named = self._normalised.get(source_id or "")
        if named is not None and _occurs(quote, named):
            return source_id
        for other, text in self._normalised.items():
            if other != source_id and _occurs(quote, text):
                return other
        return None


@dataclass
class Evidence:
    """What the model said a group is based on."""

    quote: str = ""
    source_id: str | None = None
    inferred: bool = False

    @classmethod
    def parse(cls, value: Any) -> Evidence | None:
        """Tolerant: a mapping with ``quote`` (and ``source_id``, ``inferred``), or a bare quote."""
        if isinstance(value, str) and value.strip():
            return cls(quote=value.strip())
        if not isinstance(value, dict):
            return None
        quote = value.get("quote")
        source_id = value.get("source_id")
        inferred = value.get("inferred") is True
        quote = quote.strip() if isinstance(quote, str) else ""
        if not quote and not inferred:
            return None
        return cls(quote=quote[:600], source_id=source_id if isinstance(source_id, str) else None,
                   inferred=inferred)


def verify(evidence: Evidence | None, sources: SourceTexts, now: datetime) -> ProvenanceEntry:
    """The entry for a group the model filled in."""
    if evidence is None or not evidence.quote:
        return ProvenanceEntry(status="inferred", note=NOTE_NO_EVIDENCE, updated_at=now)
    found_in = sources.locate(evidence.quote, evidence.source_id)
    if found_in is None:
        return ProvenanceEntry(status="inferred", quote=evidence.quote, note=NOTE_NOT_FOUND, updated_at=now)
    if evidence.inferred:
        return ProvenanceEntry(status="inferred", source_id=found_in, quote=evidence.quote,
                               note=NOTE_JUDGEMENT, updated_at=now)
    return ProvenanceEntry(status="source", source_id=found_in, quote=evidence.quote, updated_at=now)


def build_provenance(document: dict[str, Any], defaults: dict[str, Any], evidence: dict[str, Evidence],
                     filled: set[str], sources: SourceTexts, now: datetime) -> dict[str, ProvenanceEntry]:
    """One entry per group of ``document`` (``{"profile": …, "design_system": …}``).

    ``evidence`` holds what the model cited, by group pointer; ``filled`` the pointers of the groups the model
    supplied. A group with evidence is verified. A supplied group without evidence is ``inferred``, unless
    its value is exactly the neutral default. Everything else is ``default``."""
    entries: dict[str, ProvenanceEntry] = {}
    for pointer in group_pointers(document):
        cited = evidence.get(pointer)
        if cited is not None:
            entries[pointer] = verify(cited, sources, now)
        elif pointer in filled and resolve_pointer(document, pointer) != resolve_pointer(defaults, pointer):
            entries[pointer] = verify(None, sources, now)
        else:
            entries[pointer] = ProvenanceEntry(status="default", updated_at=now)
    return entries


# --- refresh: the diff that keeps hand-edited values ------------------------------------------------------

@dataclass
class Merged:
    document: dict[str, Any]
    provenance: dict[str, dict[str, Any]]
    changes: list[ProposalChange] = field(default_factory=list)
    # the provenance of ``after`` for every hand-edited group the sources now say something else about, so
    # that taking the new value on save is recorded as what the sources say, not as another hand edit
    taken: dict[str, dict[str, Any]] = field(default_factory=dict)


def stored_entries(merged: Merged) -> dict[str, Any]:
    """What a proposal row keeps: the provenance of the proposed document plus the ``taken`` entries."""
    return {**merged.provenance, **{f"{TAKEN_PREFIX}{pointer}": entry for pointer, entry in merged.taken.items()}}


def split_stored(stored: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(provenance by pointer, ``taken`` entries by pointer) of a proposal row."""
    entries, taken = {}, {}
    for key, value in (stored or {}).items():
        if key.startswith(TAKEN_PREFIX):
            taken[key[len(TAKEN_PREFIX):]] = value
        else:
            entries[key] = value
    return entries, taken


def _is_manual(entry: Any) -> bool:
    return isinstance(entry, dict) and entry.get("status") == "manual"


def get_value(document: Any, pointer: str) -> Any:
    """The value at ``pointer`` or ``ABSENT``."""
    current = document
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            return ABSENT
    return current


def _set(document: dict[str, Any], pointer: str, value: Any) -> None:
    tokens = [raw.replace("~1", "/").replace("~0", "~") for raw in pointer.split("/")[1:]]
    current: Any = document
    for token in tokens[:-1]:
        current = current[int(token)] if isinstance(current, list) else current.setdefault(token, {})
    last = tokens[-1]
    if isinstance(current, list):
        current[int(last)] = value
    else:
        current[last] = value


def _identity(item: Any, key: str, seen: dict[Any, int]) -> Any:
    """What makes a list item "the same item" in two documents; repeats are numbered."""
    value = item.get(key) if isinstance(item, dict) else None
    count = seen.get(value, 0)
    seen[value] = count + 1
    return (value, count)


def _merge_list(pointer: str, key: str, new: list[Any], base: list[Any], new_provenance: dict[str, Any],
                base_provenance: dict[str, Any], out: Merged) -> list[Any]:
    """Items in the order of the current version, new ones after them. Hand-edited items stay."""
    seen: dict[Any, int] = {}
    new_by_id = {_identity(item, key, seen): index for index, item in enumerate(new)}
    result: list[Any] = []
    used: set[int] = set()
    seen = {}
    for base_index, item in enumerate(base):
        identity = _identity(item, key, seen)
        manual = _is_manual(base_provenance.get(f"{pointer}/{base_index}"))
        new_index = new_by_id.get(identity)
        target = f"{pointer}/{len(result)}"
        if new_index is None:
            if manual:
                out.changes.append(ProposalChange(path=target, before=item, after=None, kept_manual=True))
                out.provenance[target] = base_provenance[f"{pointer}/{base_index}"]
                result.append(item)
            else:
                out.changes.append(ProposalChange(path=f"{pointer}/{base_index}", before=item, after=None,
                                                  kept_manual=False))
            continue
        used.add(new_index)
        proposed = new[new_index]
        if proposed == item:
            _carry(out, target, new_provenance.get(f"{pointer}/{new_index}"),
                   base_provenance.get(f"{pointer}/{base_index}"), manual)
            result.append(item)
        elif manual:
            out.changes.append(ProposalChange(path=target, before=item, after=proposed, kept_manual=True))
            out.provenance[target] = base_provenance[f"{pointer}/{base_index}"]
            _taken(out, target, new_provenance.get(f"{pointer}/{new_index}"))
            result.append(item)
        else:
            out.changes.append(ProposalChange(path=target, before=item, after=proposed, kept_manual=False))
            _carry(out, target, new_provenance.get(f"{pointer}/{new_index}"), None, False)
            result.append(proposed)
    for new_index, proposed in enumerate(new):
        if new_index in used:
            continue
        target = f"{pointer}/{len(result)}"
        out.changes.append(ProposalChange(path=target, before=None, after=proposed, kept_manual=False))
        _carry(out, target, new_provenance.get(f"{pointer}/{new_index}"), None, False)
        result.append(proposed)
    return result


def _carry(out: Merged, pointer: str, new_entry: Any, base_entry: Any, manual: bool) -> None:
    """The entry of an unchanged or accepted group: a hand edit stays marked as one."""
    entry = base_entry if manual and base_entry is not None else new_entry
    if entry is not None:
        out.provenance[pointer] = entry


def _taken(out: Merged, pointer: str, new_entry: Any) -> None:
    if isinstance(new_entry, dict):
        out.taken[pointer] = new_entry


def merge_with_base(new: dict[str, Any], new_provenance: dict[str, Any], base: dict[str, Any],
                    base_provenance: dict[str, Any]) -> Merged:
    """Compare a fresh proposal with the current version (both ``{"profile": …, "design_system": …}``).

    Returns the document to propose, its provenance and ``changes``: one entry per differing group with the
    value before (current version) and after (what the sources say now). A group the person edited by hand
    (``manual`` in the current version) keeps the person's value in the document and is listed with
    ``kept_manual: true``; accepting the change means putting ``after`` at ``path``.
    ``path`` points into the proposed document (for a group that was removed and not kept: into the current
    version)."""
    out = Merged(document=copy.deepcopy(new), provenance={})

    for pointer, key in _LIST_IDENTITY.items():
        new_list, base_list = get_value(new, pointer), get_value(base, pointer)
        if not isinstance(new_list, list) or not isinstance(base_list, list):
            continue
        _set(out.document, pointer, _merge_list(pointer, key, new_list, base_list, new_provenance,
                                                base_provenance, out))

    list_prefixes = tuple(f"{pointer}/" for pointer in _LIST_IDENTITY)
    pointers = [pointer for pointer in dict.fromkeys([*group_pointers(new), *group_pointers(base)])
                if not pointer.startswith(list_prefixes)]
    for pointer in pointers:
        after, before = get_value(new, pointer), get_value(base, pointer)
        manual = _is_manual(base_provenance.get(pointer))
        if after is ABSENT and before is ABSENT:
            continue
        if before is ABSENT:
            out.changes.append(ProposalChange(path=pointer, before=None, after=after, kept_manual=False))
            _carry(out, pointer, new_provenance.get(pointer), None, False)
        elif after is ABSENT:
            if manual:
                _set(out.document, pointer, copy.deepcopy(before))
                out.provenance[pointer] = base_provenance[pointer]
            out.changes.append(ProposalChange(path=pointer, before=before, after=None, kept_manual=manual))
        elif after == before:
            _carry(out, pointer, new_provenance.get(pointer), base_provenance.get(pointer), manual)
        elif manual:
            _set(out.document, pointer, copy.deepcopy(before))
            out.provenance[pointer] = base_provenance[pointer]
            out.changes.append(ProposalChange(path=pointer, before=before, after=after, kept_manual=True))
            _taken(out, pointer, new_provenance.get(pointer))
        else:
            out.changes.append(ProposalChange(path=pointer, before=before, after=after, kept_manual=False))
            _carry(out, pointer, new_provenance.get(pointer), None, False)
    out.changes.sort(key=lambda change: change.path)
    return out
