"""add zone to network_objects

SECUI NGF 객체의 존(INT/EXT/DMZ/ANY). NGF 배치파일에서 같은 값·같은 존 기존 객체를 재활용하는 데 쓴다.

Revision ID: a2b3c4d5e6f7
Revises: z1a2b3c4d5e6
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = 'z1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('network_objects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('zone', sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('network_objects', schema=None) as batch_op:
        batch_op.drop_column('zone')
