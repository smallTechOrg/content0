"""Migrations: the head is ``0009``, it matches the models, it goes down and up again on a throwaway database,
and a downgrade of the developer database is refused (A62).

Every database touched here is a throwaway file in pytest's temporary directory: ``CONTENT0_DATABASE_URL`` is
set for the one call that needs it and the run's own database is restored afterwards.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect

from content0.config import DEFAULT_DATABASE_FILE, REPO_ROOT, reset_settings
from content0.db import (
    models,  # noqa: F401
    revision,
)
from content0.db.base import Base
from content0.db.engine import get_engine, reset_engine
from content0.db.revision import (
    ALLOW_DEV_DOWNGRADE,
    alembic_config,
    check_downgrade_allowed,
    current_revision,
    head_revision,
    is_at_head,
    protected_database,
)
from content0.errors import ConfigError

PHASE_1_TABLES = {
    "tenant", "app_user", "brand", "brand_version", "brand_source", "knowledge_chunk", "brand_proposal",
    "asset_file", "brand_font", "brand_logo", "post", "post_caption", "asset", "asset_rendition", "asset_export",
    "post_revision", "reference", "job", "llm_call", "audit_event",
}
PHASE_2_TABLES = {
    "calendar_theme", "cadence_rule", "idea", "weekly_batch", "calendar_slot", "weekly_batch_item",
    "review_comment", "notification", "property", "property_item", "property_item_chunk", "repurpose_candidate",
    "brand_memory",
}
PHASE_2_POST_COLUMNS = {"slot_id", "idea_id", "property_item_id", "pillar"}


@contextmanager
def database(path: Path) -> Iterator[str]:
    """Point the settings and the engine at ``path`` for the block, then back at the run's database."""
    saved = os.environ.get("CONTENT0_DATABASE_URL")
    url = f"sqlite:///{path}"
    os.environ["CONTENT0_DATABASE_URL"] = url
    reset_settings()
    reset_engine()
    try:
        yield url
    finally:
        reset_engine()
        if saved is None:
            os.environ.pop("CONTENT0_DATABASE_URL", None)
        else:
            os.environ["CONTENT0_DATABASE_URL"] = saved
        reset_settings()


def schema_differences() -> list:
    with get_engine().connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))


def test_the_database_is_at_revision_0009() -> None:
    assert head_revision() == "0009"
    assert current_revision() == "0009"
    assert is_at_head() is True


def test_the_models_declare_every_phase_1_and_phase_2_table() -> None:
    phase_4 = {"channel_account", "publication", "metric_snapshot",
               "posting_connection", "item_metric", "webhook_event", "external_post",
               "tool_connection", "figma_file"}
    assert set(Base.metadata.tables) == PHASE_1_TABLES | PHASE_2_TABLES | phase_4


def test_the_migrations_create_exactly_what_the_models_declare() -> None:
    assert schema_differences() == []


def test_every_phase_2_table_is_tenant_owned_with_the_tenant_first_in_every_index() -> None:
    for name in PHASE_2_TABLES:
        table = Base.metadata.tables[name]
        assert "tenant" in table.columns and table.columns["tenant"].nullable is False, name
        for index in table.indexes:
            assert list(index.columns)[0].name == "tenant", f"{name}: {index.name}"
        for constraint in table.constraints:
            columns = [column.name for column in getattr(constraint, "columns", [])]
            if constraint.__class__.__name__ == "UniqueConstraint":
                assert columns[0] == "tenant", f"{name}: {constraint.name}"


def test_head_goes_down_to_0001_and_up_again_on_a_throwaway_database(tmp_path: Path) -> None:
    config = alembic_config()
    with database(tmp_path / "updown.sqlite3"):
        command.upgrade(config, "head")
        assert current_revision() == "0009"
        names = set(inspect(get_engine()).get_table_names())
        assert PHASE_2_TABLES <= names
        assert PHASE_2_POST_COLUMNS <= {column["name"] for column in inspect(get_engine()).get_columns("post")}
        phase_3 = {"delegation_enc", "delegation_expires_at"}
        assert phase_3 <= {column["name"] for column in inspect(get_engine()).get_columns("app_user")}
        phase_4 = {"channel_account", "publication", "metric_snapshot",
                   "posting_connection", "item_metric", "webhook_event", "external_post",
               "tool_connection", "figma_file"}
        assert phase_4 <= names

        command.downgrade(config, "0003")
        reset_engine()
        assert not phase_4 & set(inspect(get_engine()).get_table_names())
        command.downgrade(config, "0002")
        reset_engine()
        assert current_revision() == "0002"
        assert not phase_3 & {column["name"] for column in inspect(get_engine()).get_columns("app_user")}
        command.downgrade(config, "0001")
        assert current_revision() == "0001"
        reset_engine()
        names = set(inspect(get_engine()).get_table_names())
        assert not PHASE_2_TABLES & names and PHASE_1_TABLES <= names
        assert not PHASE_2_POST_COLUMNS & {column["name"] for column in inspect(get_engine()).get_columns("post")}

        command.upgrade(config, "head")
        reset_engine()
        assert current_revision() == "0009"
        assert schema_differences() == []
    assert current_revision() == "0009"                 # the run's own database is untouched


# --- the downgrade guard (A62) -----------------------------------------------------------------------------------

def test_the_developer_database_and_anything_under_data_are_protected() -> None:
    # Only the URL is inspected: no file is opened.
    assert protected_database(f"sqlite:///{DEFAULT_DATABASE_FILE}") == DEFAULT_DATABASE_FILE.resolve()
    assert protected_database(f"sqlite:///{REPO_ROOT / 'data' / 'elsewhere' / 'x.sqlite3'}") is not None
    assert protected_database("sqlite:////tmp/throwaway.sqlite3") is None
    assert protected_database("sqlite:///:memory:") is None
    assert protected_database("postgresql+psycopg://u@localhost/content0") is None


def test_a_downgrade_of_a_protected_database_is_refused_unless_explicitly_allowed() -> None:
    url = f"sqlite:///{DEFAULT_DATABASE_FILE}"
    with pytest.raises(ConfigError) as refused:
        check_downgrade_allowed(url, environ={})
    message = str(refused.value)
    assert "Refusing to downgrade data/local/content0.sqlite3" in message and ALLOW_DEV_DOWNGRADE in message
    with pytest.raises(ConfigError):
        check_downgrade_allowed(url, environ={ALLOW_DEV_DOWNGRADE: "yes"})   # only "1" counts
    check_downgrade_allowed(url, environ={ALLOW_DEV_DOWNGRADE: "1"})
    check_downgrade_allowed("sqlite:////tmp/throwaway.sqlite3", environ={})


def test_alembic_refuses_the_downgrade_before_touching_a_protected_database(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``migrations/env.py`` runs the guard. A throwaway directory stands in for ``data/``."""
    config = alembic_config()
    stand_in = tmp_path / "data"
    with database(stand_in / "dev.sqlite3"):
        command.upgrade(config, "head")                       # upgrades are never refused
        monkeypatch.setattr(revision, "PROTECTED_DIRS", (stand_in,))
        monkeypatch.delenv(ALLOW_DEV_DOWNGRADE, raising=False)
        with pytest.raises(ConfigError, match="Refusing to downgrade"):
            command.downgrade(config, "0001")
        assert current_revision() == "0009"                   # nothing was dropped

        monkeypatch.setenv(ALLOW_DEV_DOWNGRADE, "1")
        command.downgrade(config, "0001")
        reset_engine()
        assert current_revision() == "0001"
