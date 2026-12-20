"""structlog setup: one event per line, JSON outside local, with request / tenant / job context."""

from __future__ import annotations

import logging as stdlib_logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars, unbind_contextvars

_configured_for: tuple[str, str] | None = None


def configure_logging(log_format: str = "console", log_level: str = "INFO") -> None:
    """Idempotent. ``log_format`` is ``console`` or ``json``."""
    global _configured_for
    if _configured_for == (log_format, log_level):
        return
    level = getattr(stdlib_logging, log_level.upper(), stdlib_logging.INFO)
    renderer: Any = (
        structlog.processors.JSONRenderer() if log_format == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
    _configured_for = (log_format, log_level)


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name) if name else structlog.get_logger()


def bind_request(request_id: str) -> None:
    clear_contextvars()
    bind_contextvars(request_id=request_id)


def bind_tenant(tenant: str, actor: str) -> None:
    bind_contextvars(tenant=tenant, actor=actor)


def clear_context() -> None:
    clear_contextvars()


@contextmanager
def job_context(job_id: str, tenant: str, actor: str) -> Iterator[None]:
    """Bind job_id, tenant and actor for the lines a job writes."""
    bind_contextvars(job_id=job_id, tenant=tenant, actor=actor)
    try:
        yield
    finally:
        unbind_contextvars("job_id", "tenant", "actor")
