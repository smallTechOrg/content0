"""Alembic revision checks and the programmatic upgrade."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from content0.config import DEFAULT_DATABASE_FILE, REPO_ROOT, sqlite_file
from content0.db.engine import get_engine
from content0.errors import ConfigError

ALLOW_DEV_DOWNGRADE = "CONTENT0_ALLOW_DEV_DOWNGRADE"
# A downgrade drops tables. These hold a person's work and are never downgraded by accident (A62).
PROTECTED_FILES: tuple[Path, ...] = (DEFAULT_DATABASE_FILE,)
PROTECTED_DIRS: tuple[Path, ...] = (REPO_ROOT / "data",)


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


def protected_database(database_url: str) -> Path | None:
    """The file behind ``database_url`` when it is the default developer database or lies under ``data/``."""
    path = sqlite_file(database_url)
    if path is None:
        return None
    if any(path == file.resolve() for file in PROTECTED_FILES):
        return path
    if any(path.is_relative_to(directory.resolve()) for directory in PROTECTED_DIRS):
        return path
    return None


def check_downgrade_allowed(database_url: str, environ: Mapping[str, str] | None = None) -> None:
    """Refuse a downgrade of a protected database unless ``CONTENT0_ALLOW_DEV_DOWNGRADE=1`` is set (A62).

    Called by ``migrations/env.py`` before it connects. Upgrades are never refused."""
    environ = os.environ if environ is None else environ
    path = protected_database(database_url)
    if path is None or environ.get(ALLOW_DEV_DOWNGRADE) == "1":
        return
    shown = path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path.name
    raise ConfigError(
        f"Refusing to downgrade {shown}: it is the developer database (or lies under data/) and a downgrade "
        "drops tables with their rows. Point CONTENT0_DATABASE_URL at a throwaway file on the same command, "
        f"or set {ALLOW_DEV_DOWNGRADE}=1 on that command if you really mean this database."
    )
