"""Quote verification and the merge with manual edits (A19, A20). (Slice P1-B fills this in.)"""

from __future__ import annotations

_OWNER = "P1-B: brands/provenance.py"


def quote_in_source(quote: str, source_text: str) -> bool:
    """True when the quote occurs in the source text (whitespace and case normalised)."""
    raise NotImplementedError(_OWNER)
