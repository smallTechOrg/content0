"""A232-A236: premade posts from Figma: a pasted Figma token, the brand's Figma files as last read, and when a
published post was last not found on its page

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-28 16:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table('tool_connection',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('tool', sa.String(length=20), nullable=False),
    sa.Column('token_enc', sa.Text(), nullable=False),
    sa.Column('token_hint', sa.String(length=8), nullable=False),
    sa.Column('account', sa.String(length=200), nullable=False),
    sa.Column('created_by', sa.String(length=200), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tool_connection')),
    sa.UniqueConstraint('tenant', 'tool', name=op.f('uq_tool_connection_tenant'))
    )
    with op.batch_alter_table('tool_connection', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tool_connection_tenant'), ['tenant'], unique=False)

    op.create_table('figma_file',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('file_key', sa.String(length=80), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('version', sa.String(length=100), nullable=False),
    sa.Column('page_id', sa.String(length=64), nullable=True),
    sa.Column('pages', sa.JSON(), nullable=False),
    sa.Column('frames', sa.JSON(), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_figma_file_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_figma_file')),
    sa.UniqueConstraint('tenant', 'brand_id', 'file_key', name=op.f('uq_figma_file_tenant'))
    )
    with op.batch_alter_table('figma_file', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_figma_file_tenant'), ['tenant'], unique=False)

    with op.batch_alter_table('publication', schema=None) as batch_op:
        batch_op.add_column(sa.Column('missing_since', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('publication', schema=None) as batch_op:
        batch_op.drop_column('missing_since')
    with op.batch_alter_table('figma_file', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_figma_file_tenant'))
    op.drop_table('figma_file')
    with op.batch_alter_table('tool_connection', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tool_connection_tenant'))
    op.drop_table('tool_connection')
