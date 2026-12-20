"""Alembic revision checks and the programmatic upgrade."""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from content0.config import REPO_ROOT
from content0.db.engine import get_engine


def alembic_config() -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return config


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision() -> str | None:
    with get_engine().connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def is_at_head() -> bool:
    return current_revision() == head_revision()


def upgrade_to_head() -> None:
    """``alembic upgrade head`` on the configured database."""
    command.upgrade(alembic_config(), "head")
