"""A231: the LinkedIn activity link of a page post, whose id says when the post really went live

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-28 13:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('live_url', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.drop_column('live_url')
