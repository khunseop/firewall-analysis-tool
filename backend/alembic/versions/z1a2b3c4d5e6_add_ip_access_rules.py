"""add ip_access_rules

접속 IP 허용 목록 표와 켜짐 여부 설정(ip_acl_enabled, 기본 꺼짐).

Revision ID: z1a2b3c4d5e6
Revises: y0z1a2b3c4d5
Create Date: 2026-12-13

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'z1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'y0z1a2b3c4d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ip_access_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('cidr', sa.String(), nullable=False),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('created_by', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('cidr'),
    )
    op.execute("""
        INSERT INTO settings (key, value, description)
        SELECT 'ip_acl_enabled', 'false', '접속 IP 제한 사용 여부 (true/false). 설정 > 접속 제한 탭에서만 바꿀 수 있음'
        WHERE NOT EXISTS (SELECT 1 FROM settings WHERE key = 'ip_acl_enabled')
    """)


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'ip_acl_enabled'")
    op.drop_table('ip_access_rules')
