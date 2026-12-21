"""Coverage of a brand: pillar x channel x format over 30 and 90 days against targets (A67). Counted by code.

Owner: slice P2-D. Consumers: the properties screen (``GET /api/properties/coverage``), the ``gap_ideas`` job
(P2-D) and the ``coverage`` step of ``weekly_batch`` (P2-B). The placeholder returns an empty matrix, so a
consumer works (with no gaps) before P2-D lands.
"""

from __future__ import annotations

import datetime as dt

from content0.contracts.planning import CoverageMatrix
from content0.tenancy.context import TenantContext


def compute_coverage(ctx: TenantContext, brand_id: str, as_of: dt.date | None = None) -> CoverageMatrix:
    """The matrix up to and including ``as_of`` (today in the tenant's time zone when None); gaps largest
    first."""
    from content0.tenancy.settings import local_today

    return CoverageMatrix(brand_id=brand_id, as_of=as_of or local_today(ctx), pillars=[], cells=[], gaps=[])
