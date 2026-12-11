"""알림 목록: 구분 여러 개를 함께 고르거나(쉼표), 로그인 기록처럼 특정 구분을 빼고 볼 수 있다."""
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.crud.crud_notification_log import get_notification_logs
from app.db.session import Base
from app.services.audit_log import log_activity


def _run(**filters):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                for cat in ("auth", "user", "sync", "schedule", "analysis"):
                    await log_activity(db, title=cat, message=cat, category=cat)
                logs, total = await get_notification_logs(db, **filters)
                return sorted(l.category for l in logs), total
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_multiple_categories():
    assert _run(category="sync,schedule") == (["schedule", "sync"], 2)


def test_exclude_categories():
    assert _run(exclude_category="auth,user") == (["analysis", "schedule", "sync"], 3)
