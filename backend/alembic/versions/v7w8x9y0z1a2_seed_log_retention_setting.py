"""seed notification_log_retention_days setting

활동 로그 자동 정리(매일 자정)의 보존 일수를 설정 화면에서 볼 수 있도록 기본값 행을 넣는다.
이전에도 값이 없으면 90일로 동작했으므로 동작은 바뀌지 않는다.

Revision ID: v7w8x9y0z1a2
Revises: u6v7w8x9y0z1
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'v7w8x9y0z1a2'
down_revision: Union[str, Sequence[str], None] = 'u6v7w8x9y0z1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO settings (key, value, description)
        SELECT 'notification_log_retention_days', '90', '활동 로그 보존 일수 (매일 자정, 이보다 오래된 활동 로그를 자동 삭제)'
        WHERE NOT EXISTS (SELECT 1 FROM settings WHERE key = 'notification_log_retention_days')
    """)


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'notification_log_retention_days'")
