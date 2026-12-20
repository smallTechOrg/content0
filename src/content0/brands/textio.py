"""Text from HTML, PDF and files; the guarded fetch. Ported from the old app/sources.py.
(Slice P1-A fills this in.)"""

from __future__ import annotations

_OWNER = "P1-A: brands/textio.py"


def html_to_text(html: str) -> str:
    raise NotImplementedError(_OWNER)


def pdf_to_text(data: bytes) -> str:
    raise NotImplementedError(_OWNER)


def file_to_text(name: str, data: bytes) -> str:
    """PDF, TXT or MD bytes to text. Raises ``AppError(code="unsupported_file", status=415)`` otherwise."""
    raise NotImplementedError(_OWNER)


async def safe_fetch(url: str) -> tuple[str, bytes, str]:
    """(final URL, body, content type). http and https only; at most 5 redirects, each hop re-checked;
    loopback, link-local and private hosts refused with ``source_blocked``; 15 s; 5 MB."""
    raise NotImplementedError(_OWNER)
