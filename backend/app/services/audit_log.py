from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification_log import NotificationLog


async def log_activity(
    db: AsyncSession,
    *,
    title: str,
    message: str,
    type: str = "info",       # info | success | warning | error
    category: str = "system", # auth | user | device | sync | analysis | schedule | system
    device_id: Optional[int] = None,
    device_name: Optional[str] = None,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
) -> None:
    """활동 감사 로그를 notification_logs 테이블에 기록합니다."""
    if device_id is not None and device_name is None:
        # 호출부가 ID만 넘겨도 알림 화면에 장비 이름이 보이도록 채운다
        from app.models.device import Device
        device = await db.get(Device, device_id)
        device_name = device.name if device else None
    log = NotificationLog(
        timestamp=datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None),
        title=title,
        message=message,
        type=type,
        category=category,
        device_id=device_id,
        device_name=device_name,
        user_id=user_id,
        username=username,
    )
    db.add(log)
    await db.commit()
