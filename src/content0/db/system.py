"""``system_session``: no tenant filter. Only for the tenant table (its row and its settings), job claiming,
stale-job recovery, the web-session lookup (Phase 3) and the health probe. A unit test pins its callers."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from content0.db.engine import get_engine

_known_tenants: set[str] = set()
_lock = threading.Lock()


@contextmanager
def system_session() -> Iterator[Session]:
    session = Session(get_engine(), expire_on_commit=False)
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def ensure_tenant(slug: str) -> None:
    """Create the ``tenant`` row on first use of a tenant."""
    if slug in _known_tenants:
        return
    from content0.db.models import Tenant

    with _lock:
        if slug in _known_tenants:
            return
        try:
            with system_session() as session:
                if session.get(Tenant, slug) is None:
                    session.add(Tenant(slug=slug, name=slug, settings={"timezone": None}))
        except IntegrityError:
            pass  # another process created it first
        _known_tenants.add(slug)


def forget_known_tenants() -> None:
    with _lock:
        _known_tenants.clear()


def list_tenants() -> list[str]:
    """Every tenant slug, for scheduled work that submits one job per tenant."""
    from content0.db.models import Tenant

    with system_session() as session:
        return list(session.scalars(select(Tenant.slug).order_by(Tenant.slug)))


def read_tenant_settings(slug: str) -> dict:
    """The raw ``tenant.settings`` JSON of one tenant (``tenancy/settings.py`` validates it)."""
    from content0.db.models import Tenant

    ensure_tenant(slug)
    with system_session() as session:
        row = session.get(Tenant, slug)
        return dict(row.settings or {}) if row is not None else {}


def write_tenant_settings(slug: str, settings: dict) -> None:
    """Replace ``tenant.settings`` of one tenant (validated by ``tenancy/settings.py``)."""
    from content0.db.models import Tenant

    ensure_tenant(slug)
    with system_session() as session:
        row = session.get(Tenant, slug)
        if row is not None:
            row.settings = dict(settings)


def ping() -> bool:
    """The health probe: ``SELECT 1``."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
