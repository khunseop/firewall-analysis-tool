"""서버가 동기화·분석 도중 재시작되면 진행 중 상태가 영구히 남아 재실행이 막히던 버그 회귀 테스트."""
import asyncio
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device
from app.services.startup_recovery import recover_interrupted_work


def _run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _device(name, status):
    return Device(name=name, ip_address=f"10.0.0.{len(name)}", vendor="mock", username="u", password="p",
                  last_sync_status=status, last_sync_step="Collecting policies...")


def _task(device_id, status):
    return AnalysisTask(device_id=device_id, task_type=AnalysisTaskType.REDUNDANCY, task_status=status,
                        created_at=datetime(2026, 1, 1))


def test_interrupted_syncs_and_analyses_become_failure():
    async def scenario(db):
        db.add_all([_device("A", "in_progress"), _device("BB", "pending"), _device("CCC", "success")])
        await db.flush()
        db.add_all([
            _task(1, AnalysisTaskStatus.IN_PROGRESS),
            _task(1, AnalysisTaskStatus.PENDING),
            _task(1, AnalysisTaskStatus.SUCCESS),
        ])
        await db.commit()

        counts = await recover_interrupted_work(db)

        db.expire_all()
        devices = (await db.execute(select(Device).order_by(Device.id))).scalars().all()
        tasks = (await db.execute(select(AnalysisTask).order_by(AnalysisTask.id))).scalars().all()
        return counts, devices, tasks

    counts, devices, tasks = _run(scenario)
    assert counts == {"devices": 2, "analysis_tasks": 2}
    assert [d.last_sync_status for d in devices] == ["failure", "failure", "success"]
    assert "재시작" in devices[0].last_sync_step
    assert devices[2].last_sync_step == "Collecting policies..."
    assert [t.task_status for t in tasks] == [AnalysisTaskStatus.FAILURE, AnalysisTaskStatus.FAILURE, AnalysisTaskStatus.SUCCESS]
    assert "재시작" in tasks[0].error_message
    assert tasks[0].completed_at is not None and tasks[2].completed_at is None


def test_nothing_to_recover_is_noop():
    async def scenario(db):
        db.add(_device("A", "success"))
        await db.commit()
        return await recover_interrupted_work(db)

    assert _run(scenario) == {"devices": 0, "analysis_tasks": 0}
