"""phase 4: publishing and performance

Channel accounts (posting mode per brand and channel), publications (one post on one channel: time, status, live
link) and metric snapshots (numbers with their origin), plus the live link on a calendar slot, and
`post.upload` for content made elsewhere (P4-U). Post status gains
"scheduled" and "published" (a 20-character string already); the downgrade returns such posts to "approved".

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22 16:51:08.282772
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table('channel_account',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('handle', sa.String(length=200), nullable=False),
    sa.Column('page_url', sa.Text(), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_channel_account_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_channel_account')),
    sa.UniqueConstraint('tenant', 'brand_id', 'channel', name=op.f('uq_channel_account_tenant'))
    )
    with op.batch_alter_table('channel_account', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_channel_account_tenant'), ['tenant'], unique=False)

    op.create_table('publication',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('post_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('slot_id', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('url', sa.Text(), nullable=True),
    sa.Column('external_id', sa.String(length=200), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('published_by', sa.String(length=200), nullable=True),
    sa.Column('idempotency_key', sa.String(length=80), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error', sa.JSON(), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['post.id'], name=op.f('fk_publication_post_id_post'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_publication')),
    sa.UniqueConstraint('tenant', 'post_id', 'channel', name=op.f('uq_publication_tenant'))
    )
    with op.batch_alter_table('publication', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_publication_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_publication_tenant_status_at', ['tenant', 'status', 'scheduled_at'], unique=False)

    op.create_table('metric_snapshot',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('publication_id', sa.String(length=40), nullable=False),
    sa.Column('post_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('origin', sa.String(length=10), nullable=False),
    sa.Column('impressions', sa.Integer(), nullable=True),
    sa.Column('reactions', sa.Integer(), nullable=True),
    sa.Column('comments', sa.Integer(), nullable=True),
    sa.Column('shares', sa.Integer(), nullable=True),
    sa.Column('clicks', sa.Integer(), nullable=True),
    sa.Column('saves', sa.Integer(), nullable=True),
    sa.Column('entered_by', sa.String(length=200), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['publication_id'], ['publication.id'], name=op.f('fk_metric_snapshot_publication_id_publication'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_metric_snapshot'))
    )
    with op.batch_alter_table('metric_snapshot', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_metric_snapshot_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_metric_snapshot_tenant_post', ['tenant', 'post_id'], unique=False)
        batch_op.create_index('ix_metric_snapshot_tenant_publication', ['tenant', 'publication_id', 'captured_at'], unique=False)

    with op.batch_alter_table('calendar_slot', schema=None) as batch_op:
        batch_op.add_column(sa.Column('published_url', sa.Text(), nullable=True))

    with op.batch_alter_table('post', schema=None) as batch_op:
        batch_op.add_column(sa.Column('upload', sa.JSON(), nullable=True))



def downgrade() -> None:
    op.execute("UPDATE post SET status = 'approved' WHERE status IN ('scheduled', 'published')")
    op.execute("UPDATE calendar_slot SET status = 'produced' WHERE status = 'published'")
    with op.batch_alter_table('post', schema=None) as batch_op:
        batch_op.drop_column('upload')

    with op.batch_alter_table('calendar_slot', schema=None) as batch_op:
        batch_op.drop_column('published_url')

    with op.batch_alter_table('metric_snapshot', schema=None) as batch_op:
        batch_op.drop_index('ix_metric_snapshot_tenant_publication')
        batch_op.drop_index('ix_metric_snapshot_tenant_post')
        batch_op.drop_index(batch_op.f('ix_metric_snapshot_tenant'))

    op.drop_table('metric_snapshot')
    with op.batch_alter_table('publication', schema=None) as batch_op:
        batch_op.drop_index('ix_publication_tenant_status_at')
        batch_op.drop_index(batch_op.f('ix_publication_tenant'))

    op.drop_table('publication')
    with op.batch_alter_table('channel_account', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_channel_account_tenant'))

    op.drop_table('channel_account')
