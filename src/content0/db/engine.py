"""The engine singleton. SQLite locally (WAL, foreign keys on), Postgres in production."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine, event

from content0.config import Settings, get_settings, sqlite_file

_engine: Engine | None = None


def build_engine(settings: Settings) -> Engine:
    url = settings.database_url
    if settings.is_sqlite:
        path = sqlite_file(url)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        return engine
    return create_engine(url, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow,
                         pool_pre_ping=True)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = build_engine(get_settings())
    return _engine


def reset_engine() -> None:
    """Dispose the engine and forget it (tests; settings changes)."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None
    from content0.db import system

    system.forget_known_tenants()
