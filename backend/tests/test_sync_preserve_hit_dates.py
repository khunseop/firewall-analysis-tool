"""사용이력 수집이 실패한 동기화가 기존 최근 사용일을 NULL로 지우던 버그 회귀 테스트."""
import asyncio
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import schemas
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.services.sync import tasks

HIT = datetime(2026, 11, 1, 9, 0, 0)


def _incoming(**overrides):
    data = dict(device_id=1, rule_name="r1", source="any", destination="any", service="any", action="allow",
                vsys="vsys1", seq=1, enable=True)
    data.update(overrides)
    return schemas.PolicyCreate(**data)


def _run(preserve: bool, incoming):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        original = tasks.SessionLocal
        tasks.SessionLocal = maker
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add(Policy(device_id=1, rule_name="r1", source="any", destination="any", service="any",
                              action="allow", vsys="vsys1", seq=1, enable=True,
                              last_hit_date=HIT, hit_count=42, unused_days=7))
                await db.commit()
            await tasks.sync_data_task(1, "policies", incoming, preserve_hit_fields=preserve)
            async with maker() as db:
                return (await db.execute(select(Policy))).scalars().one()
        finally:
            tasks.SessionLocal = original
            await engine.dispose()
    return asyncio.run(main())


def test_failed_hit_collection_keeps_existing_hit_fields():
    policy = _run(True, [_incoming(description="changed")])
    assert policy.last_hit_date == HIT
    assert policy.hit_count == 42
    assert policy.unused_days == 7
    assert policy.description == "changed"  # 다른 필드는 정상 반영


def test_successful_collection_still_clears_missing_hit_date():
    policy = _run(False, [_incoming()])
    assert policy.last_hit_date is None
