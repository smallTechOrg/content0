"""SMA-253 (A222-A229): posting service (Zernio) connections, picked accounts, hand-off state, numbers history

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-24 20:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table('posting_connection',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('service', sa.String(length=20), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=True),
    sa.Column('key_enc', sa.Text(), nullable=False),
    sa.Column('key_hint', sa.String(length=8), nullable=False),
    sa.Column('profile_id', sa.String(length=100), nullable=True),
    sa.Column('webhook_secret_enc', sa.Text(), nullable=True),
    sa.Column('webhook_id', sa.String(length=100), nullable=True),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.String(length=200), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_posting_connection_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_posting_connection')),
    sa.UniqueConstraint('tenant', 'service', 'brand_id', name=op.f('uq_posting_connection_tenant'))
    )
    with op.batch_alter_table('posting_connection', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_posting_connection_tenant'), ['tenant'], unique=False)

    op.create_table('item_metric',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('property_item_id', sa.String(length=40), nullable=False),
    sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('origin', sa.String(length=10), nullable=False),
    sa.Column('impressions', sa.Integer(), nullable=True),
    sa.Column('reactions', sa.Integer(), nullable=True),
    sa.Column('comments', sa.Integer(), nullable=True),
    sa.Column('shares', sa.Integer(), nullable=True),
    sa.Column('clicks', sa.Integer(), nullable=True),
    sa.Column('saves', sa.Integer(), nullable=True),
    sa.Column('follows', sa.Integer(), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.ForeignKeyConstraint(['property_item_id'], ['property_item.id'], name=op.f('fk_item_metric_property_item_id_property_item'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_item_metric'))
    )
    with op.batch_alter_table('item_metric', schema=None) as batch_op:
        batch_op.create_index('ix_item_metric_tenant_item', ['tenant', 'property_item_id', 'captured_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_item_metric_tenant'), ['tenant'], unique=False)

    op.create_table('webhook_event',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('event_id', sa.String(length=100), nullable=False),
    sa.Column('connection_id', sa.String(length=40), nullable=False),
    sa.Column('event', sa.String(length=60), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_webhook_event')),
    sa.UniqueConstraint('tenant', 'event_id', name=op.f('uq_webhook_event_tenant'))
    )
    with op.batch_alter_table('webhook_event', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_webhook_event_tenant'), ['tenant'], unique=False)

    with op.batch_alter_table('channel_account', schema=None) as batch_op:
        batch_op.add_column(sa.Column('service', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('external_account_id', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('account_name', sa.String(length=200), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('account_kind', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('account_urn', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('account_state', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('account_reason', sa.Text(), nullable=True))

    with op.batch_alter_table('publication', schema=None) as batch_op:
        batch_op.add_column(sa.Column('service', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('service_post_id', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('service_state', sa.String(length=20), nullable=False, server_default='none'))
        batch_op.add_column(sa.Column('service_account_id', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('service_synced_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table('metric_snapshot', schema=None) as batch_op:
        batch_op.add_column(sa.Column('follows', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE property_item SET origin = 'paste' WHERE origin = 'service'")
    with op.batch_alter_table('metric_snapshot', schema=None) as batch_op:
        batch_op.drop_column('follows')
    with op.batch_alter_table('publication', schema=None) as batch_op:
        for name in ('submitted_at', 'service_synced_at', 'service_account_id', 'service_state', 'service_post_id',
                     'service'):
            batch_op.drop_column(name)
    with op.batch_alter_table('channel_account', schema=None) as batch_op:
        for name in ('account_reason', 'account_state', 'account_urn', 'account_kind', 'account_name',
                     'external_account_id', 'service'):
            batch_op.drop_column(name)
    with op.batch_alter_table('webhook_event', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_webhook_event_tenant'))
    op.drop_table('webhook_event')
    with op.batch_alter_table('item_metric', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_item_metric_tenant'))
        batch_op.drop_index('ix_item_metric_tenant_item')
    op.drop_table('item_metric')
    with op.batch_alter_table('posting_connection', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_posting_connection_tenant'))
    op.drop_table('posting_connection')
