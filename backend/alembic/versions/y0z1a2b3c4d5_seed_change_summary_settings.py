"""seed change summary settings

정책 변경 요약 알림 켜기/끄기와 보내는 시각. 기본은 켜짐, 매일 08:50.

Revision ID: y0z1a2b3c4d5
Revises: x9y0z1a2b3c4
Create Date: 2026-12-12

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'y0z1a2b3c4d5'
down_revision: Union[str, Sequence[str], None] = 'x9y0z1a2b3c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO settings (key, value, description)
        SELECT 'change_summary_enabled', 'true', '정책 변경 요약 알림 사용 여부 (true/false)'
        WHERE NOT EXISTS (SELECT 1 FROM settings WHERE key = 'change_summary_enabled')
    """)
    op.execute("""
        INSERT INTO settings (key, value, description)
        SELECT 'change_summary_time', '08:50', '정책 변경 요약 알림을 보내는 시각 (HH:MM, 한국 시간)'
        WHERE NOT EXISTS (SELECT 1 FROM settings WHERE key = 'change_summary_time')
    """)


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key IN ('change_summary_enabled', 'change_summary_time')")
