"""``tenant_session``: the one isolation point. Every read is filtered and every write is stamped here."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from content0.db.base import TenantOwned
from content0.db.engine import get_engine
from content0.db.system import ensure_tenant
from content0.errors import TenantViolation
from content0.tenancy.context import TenantContext, is_tenant_slug

_TENANT_KEY = "content0_tenant"
_AFTER_KEY = "content0_after_commit"


def _filter_by_tenant(state: ORMExecuteState) -> None:
    """Hook 1: every ORM SELECT, UPDATE and DELETE is limited to the session's tenant.

    Lazy loads and relationship loads included; a statement cannot opt out.
    """
    tenant = state.session.info[_TENANT_KEY]
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(TenantOwned, lambda cls: cls.tenant == tenant, include_aliases=True,
                                 track_closure_variables=True)
        )


def _stamp_tenant(session: Session, _flush_context: Any, _instances: Any) -> None:
    """Hook 2: new rows get the session's tenant; a foreign or changed tenant aborts the flush."""
    tenant = session.info[_TENANT_KEY]
    for obj in session.new:
        if not isinstance(obj, TenantOwned):
            raise TenantViolation(f"{type(obj).__name__} rows cannot be written through tenant_session")
        current = getattr(obj, "tenant", None)
        if current is None:
            obj.tenant = tenant
        elif current != tenant:
            raise TenantViolation(f"{type(obj).__name__} carries another tenant")
    for obj in session.dirty:
        if not isinstance(obj, TenantOwned):
            raise TenantViolation(f"{type(obj).__name__} rows cannot be written through tenant_session")
        history = inspect(obj).attrs.tenant.history
        if history.has_changes() or obj.tenant != tenant:
            raise TenantViolation(f"The tenant of a {type(obj).__name__} row cannot change")
    for obj in session.deleted:
        if not isinstance(obj, TenantOwned) or obj.tenant != tenant:
            raise TenantViolation(f"{type(obj).__name__} belongs to another tenant")


@contextmanager
def tenant_session(ctx: TenantContext) -> Iterator[Session]:
    """A session bound to ``ctx.tenant``. Commits on success, rolls back on any error."""
    if not is_tenant_slug(ctx.tenant):
        raise TenantViolation("Not a tenant slug")
    ensure_tenant(ctx.tenant)
    session = Session(get_engine(), expire_on_commit=False, info={_TENANT_KEY: ctx.tenant})
    event.listen(session, "do_orm_execute", _filter_by_tenant)
    event.listen(session, "before_flush", _stamp_tenant)
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
    for action in session.info.get(_AFTER_KEY, ()):
        action()


def after_commit(session: Session, action: Callable[[], None]) -> None:
    """Run ``action`` once the work is saved and the connection is back in the pool; not at all after a rollback. For
    slow calls to other services. ``action`` handles its own errors: what was saved stays saved."""
    session.info.setdefault(_AFTER_KEY, []).append(action)
