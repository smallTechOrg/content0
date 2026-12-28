"""phase 4 (P4-X): numbers from a LinkedIn page analytics export, kept on the property item

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22 21:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('metrics', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE property_item SET origin = 'csv' WHERE origin = 'export'")
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.drop_column('metrics')
