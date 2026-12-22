"""phase 3: Zer0 wiring

``app_user`` keeps the person's Zer0 delegation (encrypted) and when it expires, so that content0 can borrow
Google and Figma for them through Zer0's token exchange (identity.md C.1, C.6, E). Batch mode keeps the file
working on SQLite and Postgres.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table('app_user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('delegation_enc', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('delegation_expires_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('app_user', schema=None) as batch_op:
        batch_op.drop_column('delegation_expires_at')
        batch_op.drop_column('delegation_enc')
