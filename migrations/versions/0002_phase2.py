"""phase 2: calendar, backlog, weekly batch, review, notifications, properties, brand memory

Every table of data.md › Phase 2 tables, and the post columns that link a post to its slot, idea and property
item. Post status gains "changes_requested" and "archived": the column is already a 20-character string, so
the upgrade changes no type; the downgrade returns posts in either status to "draft" so Phase 1 code can read
them. Batch mode keeps the same file working on SQLite and Postgres (as 0001).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21 12:38:09.577485
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table('notification',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('recipient_sub', sa.String(length=200), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('subject_type', sa.String(length=20), nullable=False),
    sa.Column('subject_id', sa.String(length=40), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('actor_sub', sa.String(length=200), nullable=False),
    sa.Column('actor_name', sa.String(length=200), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notification'))
    )
    with op.batch_alter_table('notification', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_notification_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_notification_tenant_recipient', ['tenant', 'recipient_sub', 'read_at'], unique=False)

    op.create_table('brand_memory',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('origin', sa.String(length=20), nullable=False),
    sa.Column('job_id', sa.String(length=40), nullable=True),
    sa.Column('edited_by', sa.String(length=200), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_brand_memory_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_brand_memory'))
    )
    with op.batch_alter_table('brand_memory', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_brand_memory_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_brand_memory_tenant_brand', ['tenant', 'brand_id', 'enabled'], unique=False)

    op.create_table('cadence_rule',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('time', sa.String(length=5), nullable=False),
    sa.Column('format', sa.String(length=20), nullable=False),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_cadence_rule_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cadence_rule'))
    )
    with op.batch_alter_table('cadence_rule', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_cadence_rule_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_cadence_rule_tenant_brand', ['tenant', 'brand_id'], unique=False)

    op.create_table('calendar_slot',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('format', sa.String(length=20), nullable=False),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('origin', sa.String(length=10), nullable=False),
    sa.Column('cadence_rule_id', sa.String(length=40), nullable=True),
    sa.Column('theme_id', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('topic', sa.Text(), nullable=True),
    sa.Column('direction', sa.JSON(), nullable=False),
    sa.Column('idea_id', sa.String(length=40), nullable=True),
    sa.Column('post_id', sa.String(length=40), nullable=True),
    sa.Column('batch_id', sa.String(length=40), nullable=True),
    sa.Column('error', sa.JSON(), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_calendar_slot_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calendar_slot')),
    sa.UniqueConstraint('tenant', 'brand_id', 'cadence_rule_id', 'starts_at', name=op.f('uq_calendar_slot_tenant'))
    )
    with op.batch_alter_table('calendar_slot', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_calendar_slot_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_calendar_slot_tenant_brand_starts', ['tenant', 'brand_id', 'starts_at'], unique=False)

    op.create_table('calendar_theme',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_calendar_theme_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calendar_theme'))
    )
    with op.batch_alter_table('calendar_theme', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_calendar_theme_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_calendar_theme_tenant_brand', ['tenant', 'brand_id', 'starts_on'], unique=False)

    op.create_table('idea',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('link', sa.Text(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('source_ref', sa.String(length=40), nullable=True),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('priority', sa.String(length=10), nullable=False),
    sa.Column('pinned', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('format', sa.String(length=20), nullable=True),
    sa.Column('created_by', sa.String(length=200), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_idea_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_idea'))
    )
    with op.batch_alter_table('idea', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_idea_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_idea_tenant_brand_status', ['tenant', 'brand_id', 'status'], unique=False)

    op.create_table('property',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('url', sa.String(length=2000), nullable=False),
    sa.Column('feed_url', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('last_read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_good_read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_property_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_property')),
    sa.UniqueConstraint('tenant', 'brand_id', 'url', name=op.f('uq_property_tenant'))
    )
    with op.batch_alter_table('property', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_property_tenant'), ['tenant'], unique=False)

    op.create_table('weekly_batch',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('week_start', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('job_id', sa.String(length=40), nullable=True),
    sa.Column('produce_job_id', sa.String(length=40), nullable=True),
    sa.Column('summary', sa.JSON(), nullable=True),
    sa.Column('coverage', sa.JSON(), nullable=True),
    sa.Column('created_by', sa.String(length=200), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_weekly_batch_brand_id_brand'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_weekly_batch')),
    sa.UniqueConstraint('tenant', 'brand_id', 'week_start', name=op.f('uq_weekly_batch_tenant'))
    )
    with op.batch_alter_table('weekly_batch', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_weekly_batch_tenant'), ['tenant'], unique=False)

    op.create_table('property_item',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('property_id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('url', sa.Text(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('origin', sa.String(length=20), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('topics', sa.JSON(), nullable=False),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('format', sa.String(length=20), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_property_item_brand_id_brand'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['property_id'], ['property.id'], name=op.f('fk_property_item_property_id_property'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_property_item'))
    )
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_property_item_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_property_item_tenant_brand', ['tenant', 'brand_id'], unique=False)
        batch_op.create_index('ix_property_item_tenant_hash', ['tenant', 'property_id', 'content_hash'], unique=False)
        batch_op.create_index('ix_property_item_tenant_property', ['tenant', 'property_id', 'published_at'], unique=False)

    op.create_table('review_comment',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('post_id', sa.String(length=40), nullable=False),
    sa.Column('parent_id', sa.String(length=40), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('anchor', sa.JSON(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('author_sub', sa.String(length=200), nullable=False),
    sa.Column('author_name', sa.String(length=200), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolved_by', sa.String(length=200), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['post.id'], name=op.f('fk_review_comment_post_id_post'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_review_comment'))
    )
    with op.batch_alter_table('review_comment', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_review_comment_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_review_comment_tenant_post', ['tenant', 'post_id', 'created_at'], unique=False)

    op.create_table('weekly_batch_item',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('batch_id', sa.String(length=40), nullable=False),
    sa.Column('slot_id', sa.String(length=40), nullable=False),
    sa.Column('candidate', sa.JSON(), nullable=True),
    sa.Column('alternative', sa.JSON(), nullable=True),
    sa.Column('decision', sa.String(length=20), nullable=False),
    sa.Column('choice', sa.String(length=20), nullable=True),
    sa.Column('topic', sa.Text(), nullable=True),
    sa.Column('pillar', sa.String(length=120), nullable=True),
    sa.Column('format', sa.String(length=20), nullable=False),
    sa.Column('idea_id', sa.String(length=40), nullable=True),
    sa.Column('direction', sa.JSON(), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('post_id', sa.String(length=40), nullable=True),
    sa.Column('error', sa.JSON(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['weekly_batch.id'], name=op.f('fk_weekly_batch_item_batch_id_weekly_batch'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['slot_id'], ['calendar_slot.id'], name=op.f('fk_weekly_batch_item_slot_id_calendar_slot'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_weekly_batch_item')),
    sa.UniqueConstraint('tenant', 'batch_id', 'slot_id', name=op.f('uq_weekly_batch_item_tenant'))
    )
    with op.batch_alter_table('weekly_batch_item', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_weekly_batch_item_tenant'), ['tenant'], unique=False)

    op.create_table('property_item_chunk',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=False),
    sa.Column('brand_id', sa.String(length=40), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('terms', sa.Text(), nullable=False),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['brand_id'], ['brand.id'], name=op.f('fk_property_item_chunk_brand_id_brand'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['item_id'], ['property_item.id'], name=op.f('fk_property_item_chunk_item_id_property_item'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_property_item_chunk'))
    )
    with op.batch_alter_table('property_item_chunk', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_property_item_chunk_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_property_item_chunk_tenant_brand', ['tenant', 'brand_id'], unique=False)
        batch_op.create_index('ix_property_item_chunk_tenant_item', ['tenant', 'item_id', 'ordinal'], unique=False)

    op.create_table('repurpose_candidate',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=False),
    sa.Column('job_id', sa.String(length=40), nullable=True),
    sa.Column('point', sa.Text(), nullable=False),
    sa.Column('passage', sa.Text(), nullable=False),
    sa.Column('format', sa.String(length=20), nullable=False),
    sa.Column('slide_points', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('idea_id', sa.String(length=40), nullable=True),
    sa.Column('post_id', sa.String(length=40), nullable=True),
    sa.Column('tenant', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['item_id'], ['property_item.id'], name=op.f('fk_repurpose_candidate_item_id_property_item'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_repurpose_candidate'))
    )
    with op.batch_alter_table('repurpose_candidate', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_repurpose_candidate_tenant'), ['tenant'], unique=False)
        batch_op.create_index('ix_repurpose_candidate_tenant_item', ['tenant', 'item_id', 'status'], unique=False)

    with op.batch_alter_table('post', schema=None) as batch_op:
        batch_op.add_column(sa.Column('slot_id', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('idea_id', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('property_item_id', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('pillar', sa.String(length=120), nullable=True))
        batch_op.create_index('ix_post_tenant_idea', ['tenant', 'idea_id'], unique=False)
        batch_op.create_index('ix_post_tenant_property_item', ['tenant', 'property_item_id'], unique=False)
        batch_op.create_index('ix_post_tenant_slot', ['tenant', 'slot_id'], unique=False)



def downgrade() -> None:
    op.execute(sa.text("UPDATE post SET status = 'draft' WHERE status IN ('changes_requested', 'archived')"))
    with op.batch_alter_table('post', schema=None) as batch_op:
        batch_op.drop_index('ix_post_tenant_slot')
        batch_op.drop_index('ix_post_tenant_property_item')
        batch_op.drop_index('ix_post_tenant_idea')
        batch_op.drop_column('pillar')
        batch_op.drop_column('property_item_id')
        batch_op.drop_column('idea_id')
        batch_op.drop_column('slot_id')

    with op.batch_alter_table('repurpose_candidate', schema=None) as batch_op:
        batch_op.drop_index('ix_repurpose_candidate_tenant_item')
        batch_op.drop_index(batch_op.f('ix_repurpose_candidate_tenant'))

    op.drop_table('repurpose_candidate')
    with op.batch_alter_table('property_item_chunk', schema=None) as batch_op:
        batch_op.drop_index('ix_property_item_chunk_tenant_item')
        batch_op.drop_index('ix_property_item_chunk_tenant_brand')
        batch_op.drop_index(batch_op.f('ix_property_item_chunk_tenant'))

    op.drop_table('property_item_chunk')
    with op.batch_alter_table('weekly_batch_item', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_weekly_batch_item_tenant'))

    op.drop_table('weekly_batch_item')
    with op.batch_alter_table('review_comment', schema=None) as batch_op:
        batch_op.drop_index('ix_review_comment_tenant_post')
        batch_op.drop_index(batch_op.f('ix_review_comment_tenant'))

    op.drop_table('review_comment')
    with op.batch_alter_table('property_item', schema=None) as batch_op:
        batch_op.drop_index('ix_property_item_tenant_property')
        batch_op.drop_index('ix_property_item_tenant_hash')
        batch_op.drop_index('ix_property_item_tenant_brand')
        batch_op.drop_index(batch_op.f('ix_property_item_tenant'))

    op.drop_table('property_item')
    with op.batch_alter_table('weekly_batch', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_weekly_batch_tenant'))

    op.drop_table('weekly_batch')
    with op.batch_alter_table('property', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_property_tenant'))

    op.drop_table('property')
    with op.batch_alter_table('idea', schema=None) as batch_op:
        batch_op.drop_index('ix_idea_tenant_brand_status')
        batch_op.drop_index(batch_op.f('ix_idea_tenant'))

    op.drop_table('idea')
    with op.batch_alter_table('calendar_theme', schema=None) as batch_op:
        batch_op.drop_index('ix_calendar_theme_tenant_brand')
        batch_op.drop_index(batch_op.f('ix_calendar_theme_tenant'))

    op.drop_table('calendar_theme')
    with op.batch_alter_table('calendar_slot', schema=None) as batch_op:
        batch_op.drop_index('ix_calendar_slot_tenant_brand_starts')
        batch_op.drop_index(batch_op.f('ix_calendar_slot_tenant'))

    op.drop_table('calendar_slot')
    with op.batch_alter_table('cadence_rule', schema=None) as batch_op:
        batch_op.drop_index('ix_cadence_rule_tenant_brand')
        batch_op.drop_index(batch_op.f('ix_cadence_rule_tenant'))

    op.drop_table('cadence_rule')
    with op.batch_alter_table('brand_memory', schema=None) as batch_op:
        batch_op.drop_index('ix_brand_memory_tenant_brand')
        batch_op.drop_index(batch_op.f('ix_brand_memory_tenant'))

    op.drop_table('brand_memory')
    with op.batch_alter_table('notification', schema=None) as batch_op:
        batch_op.drop_index('ix_notification_tenant_recipient')
        batch_op.drop_index(batch_op.f('ix_notification_tenant'))

    op.drop_table('notification')
