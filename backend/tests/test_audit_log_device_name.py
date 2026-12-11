"""알림 기록에 장비 ID만 넘겨도 장비 이름이 채워져 알림 화면 '장비' 칸에 보인다."""
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.notification_log import NotificationLog
from app.services.audit_log import log_activity


def test_device_name_is_filled_from_device_id():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="본사FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.commit()
                await log_activity(db, title="중복 정책 분석 시작", message="중복 정책 분석 시작", category="analysis", device_id=1)
                await log_activity(db, title="x", message="x", category="analysis", device_id=99)
                rows = (await db.execute(select(NotificationLog).order_by(NotificationLog.id))).scalars().all()
                return [r.device_name for r in rows]
        finally:
            await engine.dispose()

    assert asyncio.run(main()) == ["본사FW", None]
