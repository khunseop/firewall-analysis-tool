"""add collect_nat_rules to devices

장비별 NAT 정책 수집 여부. 기본은 꺼짐 — 필요한 장비만 켠다.

Revision ID: x9y0z1a2b3c4
Revises: w8x9y0z1a2b3
Create Date: 2026-12-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'x9y0z1a2b3c4'
down_revision: Union[str, Sequence[str], None] = 'w8x9y0z1a2b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('collect_nat_rules', sa.Boolean(), nullable=True, server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.drop_column('collect_nat_rules')
