"""Same-site crawl with a colour and font-family harvest (A17). (Slice P1-A fills this in.)"""

from __future__ import annotations

from content0.providers.base import SourceContent

_OWNER = "P1-A: brands/website.py"


async def crawl_website(url: str, *, max_pages: int) -> SourceContent:
    """Read the start page plus same-site links up to ``max_pages``: text, and a harvest
    ``{"colors": [{hex, count, where}], "font_families": [{family, count}], "pages": [url]}``."""
    raise NotImplementedError(_OWNER)
