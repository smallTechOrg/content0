"""Alembic environment. The URL comes from content0's settings; batch mode keeps one migration set
running on SQLite and Postgres."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from content0.config import get_settings
from content0.db import models  # noqa: F401  (registers every table on Base.metadata)
from content0.db.base import Base
from content0.db.engine import build_engine
from content0.db.revision import check_downgrade_allowed

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _is_downgrade() -> bool:
    """True when this run was started by ``alembic downgrade`` (CLI or ``command.downgrade``): the step function
    alembic hands to this environment is its nested ``downgrade``."""
    environment = getattr(context, "_proxy", None)          # the EnvironmentContext alembic entered
    options = getattr(environment, "context_opts", None) or {}
    function = options.get("fn")
    if getattr(function, "__name__", "") == "downgrade":
        return True
    command_options = getattr(config, "cmd_opts", None)
    command = getattr(command_options, "cmd", None)
    return bool(command) and getattr(command[0], "__name__", "") == "downgrade"


# A62: a downgrade drops tables; the developer database is refused unless explicitly allowed.
if _is_downgrade():
    check_downgrade_allowed(get_settings().database_url)


def run_migrations_offline() -> None:
    context.configure(url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = build_engine(get_settings())
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True,
                              compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
