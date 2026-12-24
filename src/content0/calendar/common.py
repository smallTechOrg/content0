"""What the calendar modules share: the brand a request names, "now", and the theme in effect on a date."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import TYPE_CHECKING

from content0.clock import utc_now
from content0.db.models import Brand, CalendarTheme
from content0.errors import NotFound, ValidationFailed

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def current_time() -> dt.datetime:
    """The calendar's "now" (one place, so tests can fix it)."""
    return utc_now()


def brand_for_read(session: Session, brand_id: str) -> Brand:
    """A brand of this tenant (archived ones too: their calendar can still be read), or ``NotFound``."""
    brand = session.get(Brand, brand_id)
    if brand is None:
        raise NotFound("This brand does not exist.")
    return brand


def brand_for_write(session: Session, brand_id: str) -> Brand:
    """A brand of this tenant that is not archived, or ``NotFound`` (api.md › Phase 2)."""
    brand = brand_for_read(session, brand_id)
    if brand.archived_at is not None:
        raise NotFound("This brand does not exist.")
    return brand


def check_range(start: dt.date, end: dt.date, *, max_days: int | None = None) -> None:
    if end < start:
        raise ValidationFailed("to: the range ends before it starts.")
    if max_days is not None and (end - start).days + 1 > max_days:
        raise ValidationFailed(f"to: a range covers at most {max_days} days.")


def theme_on(themes: Iterable[CalendarTheme], day: dt.date) -> str | None:
    """The theme in effect on ``day``. Overlapping themes: the one that started last, then the shorter one
    (the more specific theme wins; A72)."""
    covering = [theme for theme in themes if theme.starts_on <= day <= theme.ends_on]
    if not covering:
        return None
    return max(covering, key=lambda theme: (theme.starts_on, -theme.ends_on.toordinal(), theme.id)).id
