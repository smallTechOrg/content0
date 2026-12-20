from __future__ import annotations

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext

from content0.db import models  # noqa: F401
from content0.db.base import Base
from content0.db.engine import get_engine
from content0.db.revision import current_revision, head_revision, is_at_head

PHASE_1_TABLES = {
    "tenant", "app_user", "brand", "brand_version", "brand_source", "knowledge_chunk", "brand_proposal",
    "asset_file", "brand_font", "brand_logo", "post", "post_caption", "asset", "asset_rendition", "asset_export",
    "post_revision", "reference", "job", "llm_call", "audit_event",
}


def test_the_database_is_at_revision_0001() -> None:
    assert head_revision() == "0001"
    assert current_revision() == "0001"
    assert is_at_head() is True


def test_the_models_declare_every_phase_1_table() -> None:
    assert set(Base.metadata.tables) == PHASE_1_TABLES


def test_the_baseline_migration_creates_exactly_what_the_models_declare() -> None:
    with get_engine().connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = compare_metadata(context, Base.metadata)
    assert differences == []
