"""Weekly batches: propose, read, curate, produce (api.md › Weekly batches). Slice P2-B."""

from __future__ import annotations

import datetime as dt

from content0.errors import NotBuilt
from content0.tenancy.context import TenantContext


def start_weekly_batch(ctx: TenantContext, brand_id: str, week_start: dt.date | None = None, *,
                       scheduled: bool = False) -> tuple[str, str]:
    """(batch_id, job_id): create or reuse the brand's batch of that week (the coming week when None) and
    submit ``weekly_batch``. ``scheduled`` is True when the weekly tick calls it (actor ``system``)."""
    raise NotBuilt("The weekly batch")
