"""add nat_rules

장비에서 수집한 NAT 정책 표. 동기화 때마다 장비 단위로 통째로 바꾼다.

Revision ID: w8x9y0z1a2b3
Revises: v7w8x9y0z1a2
Create Date: 2026-12-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'w8x9y0z1a2b3'
down_revision: Union[str, Sequence[str], None] = 'v7w8x9y0z1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'nat_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('device_id', sa.Integer(), nullable=False),
        sa.Column('vsys', sa.String(), nullable=True),
        sa.Column('seq', sa.Integer(), nullable=True),
        sa.Column('rule_name', sa.String(), nullable=False),
        sa.Column('enable', sa.Boolean(), nullable=False),
        sa.Column('nat_type', sa.String(), nullable=True),
        sa.Column('from_zone', sa.String(), nullable=True),
        sa.Column('to_zone', sa.String(), nullable=True),
        sa.Column('to_interface', sa.String(), nullable=True),
        sa.Column('source', sa.Text(), nullable=True),
        sa.Column('destination', sa.Text(), nullable=True),
        sa.Column('service', sa.String(), nullable=True),
        sa.Column('src_translation_type', sa.String(), nullable=True),
        sa.Column('src_translated', sa.Text(), nullable=True),
        sa.Column('bidirectional', sa.Boolean(), nullable=False),
        sa.Column('dst_translated_address', sa.String(), nullable=True),
        sa.Column('dst_translated_port', sa.String(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('collected_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['device_id'], ['devices.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_nat_rules_device_id', 'nat_rules', ['device_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_nat_rules_device_id', table_name='nat_rules')
    op.drop_table('nat_rules')
