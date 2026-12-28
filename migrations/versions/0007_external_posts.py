"""A230: posts scheduled in the posting service outside content0, shown read-only on the Calendar

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-28 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table('external_post',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('service', sa.String(length=20), nullable=False),
    sa.Column('service_post_id', sa.String(length=100), nullable=False),
    sa.Column('account_id', sa.String(length=100), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('scheduled_for', sa.DateTime(timezone=True), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_external_post_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_external_post')),
    sa.UniqueConstraint('tenant', 'brand_id', 'service', 'service_post_id', name=op.f('uq_external_post_tenant'))
    )
    with op.batch_alter_table('external_post', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_external_post_tenant'), ['tenant'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('external_post', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_external_post_tenant'))
    op.drop_table('external_post')
